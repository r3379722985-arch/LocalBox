import hashlib
import json
import os
import re
import sqlite3
import tempfile
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
DB_PATH = ROOT_DIR / "data" / "intel.db"
EXPORT_JSON_PATH = ROOT_DIR / "public" / "data" / "briefs.json"
EXPORT_MD_PATH = ROOT_DIR / "data" / "latest_brief.md"


def _atomic_write_text(target: Path, text: str) -> None:
    """临时文件 + os.replace 原子落盘，避免并发读取时读到半截 JSON/Markdown"""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp_name, target)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def normalize_hash(url: str) -> str:
    clean_url = (url or "").strip().rstrip("/")
    return hashlib.sha256(clean_url.encode("utf-8")).hexdigest()


def title_fingerprint(title: str) -> str:
    """多语言标题去噪指纹：NFKC 归一化后保留所有 Unicode 字母与数字"""
    normalized = unicodedata.normalize("NFKC", (title or "").lower())
    norm = re.sub(r"[\W_]+", "", normalized, flags=re.UNICODE)
    return hashlib.sha1(norm.encode("utf-8")).hexdigest() if norm else ""


def init_db(read_only: bool = False) -> sqlite3.Connection:
    """
    初始化数据库连接。
    read_only=True（用于 --dry-run 或只读检索）：若库存在则只读打开，不存在则用内存库，绝不修改磁盘文件。
    """
    if read_only:
        if DB_PATH.exists():
            uri = f"{DB_PATH.resolve().as_uri()}?mode=ro"
            ro_conn = None
            try:
                ro_conn = sqlite3.connect(uri, uri=True, timeout=5.0)
                ro_conn.execute("PRAGMA busy_timeout=5000;")
                ro_conn.execute("SELECT 1 FROM sqlite_master LIMIT 1;").fetchone()
                return ro_conn
            except sqlite3.OperationalError:
                if ro_conn is not None:
                    ro_conn.close()
                conn = sqlite3.connect(DB_PATH, timeout=5.0)
                conn.execute("PRAGMA busy_timeout=5000;")
                conn.execute("PRAGMA query_only=ON;")
                return conn
        conn = sqlite3.connect(":memory:")
        conn.execute("""
            CREATE TABLE items (
                id TEXT PRIMARY KEY,
                title_fp TEXT DEFAULT '',
                source TEXT NOT NULL,
                category TEXT NOT NULL,
                title TEXT NOT NULL,
                url TEXT NOT NULL,
                summary TEXT,
                ai_summary TEXT DEFAULT '',
                score INTEGER DEFAULT 5,
                tags TEXT DEFAULT '[]',
                published_at TEXT,
                fetched_at TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE source_cache (
                url TEXT PRIMARY KEY,
                etag TEXT DEFAULT '',
                last_modified TEXT DEFAULT '',
                content_hash TEXT DEFAULT '',
                updated_at TEXT NOT NULL
            )
        """)
        return conn

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=5.0)
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS items (
            id TEXT PRIMARY KEY,
            title_fp TEXT DEFAULT '',
            source TEXT NOT NULL,
            category TEXT NOT NULL,
            title TEXT NOT NULL,
            url TEXT NOT NULL,
            summary TEXT,
            ai_summary TEXT DEFAULT '',
            score INTEGER DEFAULT 5,
            tags TEXT DEFAULT '[]',
            published_at TEXT,
            fetched_at TEXT NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS source_cache (
            url TEXT PRIMARY KEY,
            etag TEXT DEFAULT '',
            last_modified TEXT DEFAULT '',
            content_hash TEXT DEFAULT '',
            updated_at TEXT NOT NULL
        )
    """)

    existing_cols = {
        row[1] for row in conn.execute("PRAGMA table_info(items)").fetchall()
    }
    migrations = {
        "title_fp": "ALTER TABLE items ADD COLUMN title_fp TEXT DEFAULT ''",
        "ai_summary": "ALTER TABLE items ADD COLUMN ai_summary TEXT DEFAULT ''",
        "score": "ALTER TABLE items ADD COLUMN score INTEGER DEFAULT 5",
        "tags": "ALTER TABLE items ADD COLUMN tags TEXT DEFAULT '[]'",
    }
    for col, sql in migrations.items():
        if col not in existing_cols:
            conn.execute(sql)

    conn.execute("CREATE INDEX IF NOT EXISTS idx_fetched_score ON items(fetched_at DESC, score DESC);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_title_fp ON items(title_fp);")
    conn.commit()
    return conn


def get_source_cache(conn: sqlite3.Connection, url: str) -> dict:
    try:
        row = conn.execute(
            "SELECT etag, last_modified, content_hash FROM source_cache WHERE url = ?",
            (url,),
        ).fetchone()
        if row:
            return {"etag": row[0] or "", "last_modified": row[1] or "", "content_hash": row[2] or ""}
    except sqlite3.OperationalError:
        pass
    return {"etag": "", "last_modified": "", "content_hash": ""}


def set_source_cache(
    conn: sqlite3.Connection,
    url: str,
    etag: str = "",
    last_modified: str = "",
    content_hash: str = "",
) -> None:
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """
        INSERT INTO source_cache (url, etag, last_modified, content_hash, updated_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(url) DO UPDATE SET
            etag = excluded.etag,
            last_modified = excluded.last_modified,
            content_hash = excluded.content_hash,
            updated_at = excluded.updated_at
        """,
        (url, etag or "", last_modified or "", content_hash or "", now),
    )


def is_duplicate(conn: sqlite3.Connection, url: str, title: str) -> bool:
    """双层增量去重：先查 URL 哈希，再查标题指纹"""
    item_id = normalize_hash(url)
    if conn.execute("SELECT 1 FROM items WHERE id = ?", (item_id,)).fetchone():
        return True
    fp = title_fingerprint(title)
    if fp:
        try:
            if conn.execute("SELECT 1 FROM items WHERE title_fp = ?", (fp,)).fetchone():
                return True
        except sqlite3.OperationalError:
            pass
    return False


def insert_item(conn: sqlite3.Connection, item: dict) -> None:
    now = datetime.now(timezone.utc).isoformat()
    item_id = normalize_hash(item["url"])
    fp = title_fingerprint(item["title"])
    conn.execute(
        """
        INSERT OR IGNORE INTO items
        (id, title_fp, source, category, title, url, summary, ai_summary, score, tags, published_at, fetched_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            item_id,
            fp,
            item["source"],
            item.get("category") or "未分类",
            item["title"],
            item["url"],
            item.get("summary", ""),
            item.get("ai_summary", ""),
            int(item.get("score", 5)),
            json.dumps(item.get("tags", []), ensure_ascii=False),
            item.get("published_at", now),
            now,
        ),
    )


def search_items(conn: sqlite3.Connection, query: str, limit: int = 50) -> list[dict]:
    """在本地全量 SQLite 库中按关键词检索（支持多关键词空格分词）"""
    tokens = [t.strip() for t in (query or "").split() if t.strip()]
    if not tokens:
        return []
    clauses = []
    params: list = []
    for tok in tokens[:6]:
        escaped = tok.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        like = f"%{escaped}%"
        clauses.append(
            "(title LIKE ? ESCAPE '\\' OR summary LIKE ? ESCAPE '\\' OR ai_summary LIKE ? ESCAPE '\\' "
            "OR tags LIKE ? ESCAPE '\\' OR source LIKE ? ESCAPE '\\' OR category LIKE ? ESCAPE '\\')"
        )
        params.extend([like, like, like, like, like, like])
    where_sql = " AND ".join(clauses)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        f"""
        SELECT id, source, category, title, url, summary, ai_summary, score, tags, published_at, fetched_at
        FROM items
        WHERE {where_sql}
        ORDER BY score DESC, fetched_at DESC
        LIMIT ?
        """,
        (*params, limit),
    ).fetchall()
    results = []
    for r in rows:
        d = dict(r)
        try:
            d["tags"] = json.loads(d.get("tags") or "[]")
        except Exception:
            d["tags"] = []
        results.append(d)
    return results


def prune_old_items(conn: sqlite3.Connection, max_keep: int = 2000) -> int:
    """控制本地数据库体积，自动清理超出上限的最旧条目"""
    if max_keep <= 0:
        return 0
    cur = conn.execute(
        """
        DELETE FROM items
        WHERE id NOT IN (
            SELECT id FROM items ORDER BY fetched_at DESC LIMIT ?
        )
        """,
        (max_keep,),
    )
    conn.commit()
    if cur.rowcount > 0:
        try:
            conn.execute("VACUUM;")
        except sqlite3.OperationalError:
            pass
    return cur.rowcount


def export_outputs(
    conn: sqlite3.Connection,
    limit: int = 150,
    source_status: list[dict] | None = None,
) -> None:
    """导出静态 JSON 给前端工具箱 + 导出 Markdown 简报"""
    EXPORT_JSON_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn.row_factory = sqlite3.Row
    db_total = conn.execute("SELECT COUNT(*) FROM items").fetchone()[0]
    rows = conn.execute(
        """
        SELECT id, source, category, title, url, summary, ai_summary, score, tags, published_at, fetched_at
        FROM items
        ORDER BY fetched_at DESC, score DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()

    items = []
    for r in rows:
        d = dict(r)
        d["category"] = d.get("category") or "未分类"
        try:
            d["tags"] = json.loads(d.get("tags") or "[]")
        except Exception:
            d["tags"] = []
        items.append(d)

    now_iso = datetime.now(timezone.utc).isoformat()
    payload = {
        "updated_at": now_iso,
        "total": len(items),
        "db_total": int(db_total),
        "sources": source_status or [],
        "items": items,
    }
    _atomic_write_text(EXPORT_JSON_PATH, json.dumps(payload, ensure_ascii=False, indent=2))

    md_lines = [f"# 每日情报简报 ({now_iso[:10]})", ""]
    for i in items[:30]:
        tag_str = " ".join(f"`#{t}`" for t in i["tags"])
        md_lines.append(
            f"- **[{i['category']}]** [{i['title']}]({i['url']}) (评分 {i['score']}) {tag_str}"
        )
        brief = i["ai_summary"] or i["summary"]
        if brief:
            md_lines.append(f"  > {brief[:180]}")
    _atomic_write_text(EXPORT_MD_PATH, "\n".join(md_lines))
