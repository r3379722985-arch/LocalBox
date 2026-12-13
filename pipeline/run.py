import argparse
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

from collectors import fetch_source
from filters import is_ai_enabled, rule_filter_and_score, summarize_with_ai
from notifier import notify_high_value
from storage import (
    ROOT_DIR,
    export_outputs,
    get_source_cache,
    init_db,
    insert_item,
    is_duplicate,
    prune_old_items,
    set_source_cache,
    title_fingerprint,
)


def parse_env_line(raw_line: str) -> tuple[str, str] | None:
    """解析 .env 单行：支持 export 前缀、单双引号包裹与未加引号的行内注释"""
    line = raw_line.strip()
    if not line or line.startswith("#"):
        return None
    if line.startswith("export "):
        line = line[7:].strip()
    if "=" not in line:
        return None
    k, v = line.split("=", 1)
    k = k.strip()
    v = v.strip()
    if not k:
        return None
    if len(v) >= 2 and v[0] == v[-1] and v[0] in {"'", '"'}:
        v = v[1:-1]
    else:
        if " #" in v:
            v = v.split(" #", 1)[0].rstrip()
    return k, v


def load_dotenv_if_exists() -> None:
    """零依赖读取根目录 .env 文件（仅本地运行时生效）"""
    env_file = ROOT_DIR / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        parsed = parse_env_line(line)
        if parsed:
            os.environ.setdefault(parsed[0], parsed[1])


def run_pipeline(only_source: str = "", dry_run: bool = False, no_ai: bool = False) -> dict:
    load_dotenv_if_exists()
    config_path = ROOT_DIR / "config" / "sources.yaml"
    config = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    settings = config.get("settings") or {}
    filter_cfg = config.get("filters") or {}
    sources = [s for s in (config.get("sources") or []) if isinstance(s, dict) and s.get("enabled", True)]

    if only_source:
        sources = [s for s in sources if only_source.lower() in s.get("name", "").lower()]
        if not sources:
            print(f"[WARN] 未匹配到名称包含 '{only_source}' 的信息源")
            return {"new": 0, "dropped": 0, "sources": []}

    max_workers = max(1, int(settings.get("max_workers", 6)))
    retries = int(settings.get("http_retries", 2))
    ai_max = int(settings.get("ai_max_items_per_run", 20))
    ai_used = 0
    ai_budget_warned = False
    ai_active = is_ai_enabled(settings, force_disable=(no_ai or dry_run))

    # 预先读取每个源的 ETag / Last-Modified / Diff 哈希缓存
    conn = init_db(read_only=dry_run)
    source_caches: dict[str, dict] = {}
    for src in sources:
        u = src.get("url", "")
        source_caches[u] = get_source_cache(conn, u)

    fetched_results: list[tuple[dict, list[dict] | None, dict, str | None]] = []
    try:
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            future_map = {}
            for src in sources:
                cache_obj = dict(source_caches.get(src.get("url", ""), {}))
                future_map[pool.submit(fetch_source, src, retries, cache_obj)] = (src, cache_obj)
            for fut in as_completed(future_map):
                src, cache_obj = future_map[fut]
                try:
                    fetched_results.append((src, fut.result(), cache_obj, None))
                except Exception as exc:
                    fetched_results.append((src, None, cache_obj, str(exc)))

        total_new = 0
        total_dropped = 0
        all_new_items: list[dict] = []
        source_status: list[dict] = []
        seen_in_run_urls: set[str] = set()
        seen_in_run_fps: set[str] = set()

        for src, raw_items, cache_obj, err in fetched_results:
            if err is not None:
                print(f"[ERR] {src['name']} 采集失败: {err}")
                source_status.append({
                    "name": src["name"],
                    "type": src.get("type", "rss"),
                    "status": "error",
                    "message": err[:140],
                    "fetched": 0,
                    "added": 0,
                })
                continue

            if str(src.get("type", "rss")).lower() == "auth" and src.get("local_only", True) and os.getenv("CI", "").lower() == "true":
                source_status.append({
                    "name": src["name"],
                    "type": "auth",
                    "status": "skipped",
                    "message": "仅本地运行的 L3 源，云端自动跳过",
                    "fetched": 0,
                    "added": 0,
                })
                continue

            if cache_obj.get("not_modified"):
                print(f"[304] {src['name']}: 无更新，跳过解析")
                source_status.append({
                    "name": src["name"],
                    "type": src.get("type", "rss"),
                    "status": "304",
                    "message": "未变更跳过",
                    "fetched": 0,
                    "added": 0,
                })
                continue

            src_new = 0
            for item in raw_items or []:
                fp = title_fingerprint(item["title"])
                if (
                    item["url"] in seen_in_run_urls
                    or (fp and fp in seen_in_run_fps)
                    or is_duplicate(conn, item["url"], item["title"])
                ):
                    continue
                seen_in_run_urls.add(item["url"])
                if fp:
                    seen_in_run_fps.add(fp)

                keep, score, tags = rule_filter_and_score(item, filter_cfg)
                if not keep:
                    total_dropped += 1
                    continue

                item["score"] = score
                item["tags"] = tags

                if ai_active and ai_used < ai_max:
                    ai_text = summarize_with_ai(item, settings, force_disable=no_ai)
                    item["ai_summary"] = ai_text
                    if ai_text:
                        ai_used += 1
                else:
                    item["ai_summary"] = ""
                    if ai_active and ai_used >= ai_max and not ai_budget_warned:
                        print(f"[INFO] 已达到单次 AI 摘要上限 ({ai_max} 条)，剩余条目自动降级为规则摘要")
                        ai_budget_warned = True

                if not dry_run:
                    insert_item(conn, item)
                all_new_items.append(item)
                src_new += 1
                total_new += 1

            if not dry_run:
                if src.get("type", "rss").lower() in {"rss", "diff"}:
                    set_source_cache(
                        conn,
                        src.get("url", ""),
                        etag=cache_obj.get("etag", ""),
                        last_modified=cache_obj.get("last_modified", ""),
                        content_hash=cache_obj.get("content_hash", ""),
                    )
                conn.commit()

            verb = "模拟新增" if dry_run else "新增入库"
            print(f"[OK] {src['name']}: 拉取 {len(raw_items or [])} 条，{verb} {src_new} 条")
            source_status.append({
                "name": src["name"],
                "type": src.get("type", "rss"),
                "status": "ok",
                "message": "",
                "fetched": len(raw_items or []),
                "added": src_new,
            })

        if not dry_run:
            max_db = int(settings.get("max_db_items", 2000))
            pruned = prune_old_items(conn, max_keep=max_db)
            limit = int(settings.get("max_export_items", 150))
            export_outputs(conn, limit=limit, source_status=source_status)
            notify_high_value(all_new_items)
            if pruned > 0:
                print(f"[CLEAN] 已清理 {pruned} 条过期历史记录")
            try:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            except Exception:
                pass
    finally:
        conn.close()

    mode_tag = " [DRY-RUN 未写入磁盘]" if dry_run else ""
    print(f"--- 完成{mode_tag}：新增 {total_new} 条，过滤 {total_dropped} 条 ---")
    return {"new": total_new, "dropped": total_dropped, "sources": source_status}


def main():
    if sys.version_info < (3, 10):
        print(f"[错误] 需要 Python 3.10+，当前为 {sys.version.split()[0]}")
        sys.exit(1)
    parser = argparse.ArgumentParser(description="LocalBox 情报采集与提炼流水线")
    parser.add_argument("--only", default="", help="仅运行名称包含指定关键词的信息源")
    parser.add_argument("--dry-run", action="store_true", help="试跑模式：仅抓取与去重测试，绝不创建或修改磁盘数据库和 JSON")
    parser.add_argument("--no-ai", action="store_true", help="本次强制关闭 AI 摘要")
    args = parser.parse_args()
    run_pipeline(only_source=args.only, dry_run=args.dry_run, no_ai=args.no_ai)


if __name__ == "__main__":
    main()
