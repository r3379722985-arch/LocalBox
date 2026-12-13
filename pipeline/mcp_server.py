"""
LocalBox v8.1 标准 MCP Server（JSON-RPC 2.0 over stdio，零外部依赖）：
可直接接入支持 MCP 的 AI Agent / IDE（如 Antigravity / Cursor / Claude Desktop），
把本地情报库、本地文档 FTS5 索引、离线网页归档库、SSRF 安全抓取消噪与离线 OCR 暴露为标准工具。

用法:
  python -X utf8 pipeline/mcp_server.py
"""
import json
import os
import re
import secrets
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
CLIPS_DIR = ROOT_DIR / "data" / "clips"
LAN_SHARE_DIR = ROOT_DIR / "data" / "lan_share"
CLIPBOARD_FILE = LAN_SHARE_DIR / "clipboard.txt"
CLIP_HISTORY_FILE = LAN_SHARE_DIR / "clip_history.json"
sys.path.insert(0, str(Path(__file__).resolve().parent))

from local_docs import rebuild_docs_index, search_local_docs
from ocr_engine import is_ocr_available, run_ocr_bytes
from search_engine import scrape_single_url, search_local

SUPPORTED_PROTOCOLS = ("2025-03-26", "2024-11-05")
PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "localbox", "version": "8.1"}


def _load_dotenv_local() -> None:
    env_file = ROOT_DIR / ".env"
    if not env_file.is_file():
        return
    try:
        for raw_line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[7:].strip()
            if "=" not in line:
                continue
            key, val = line.split("=", 1)
            key, val = key.strip(), val.strip()
            if not key:
                continue
            if len(val) >= 2 and val[0] == val[-1] and val[0] in {"'", '"'}:
                val = val[1:-1]
            elif " #" in val:
                val = val.split(" #", 1)[0].rstrip()
            os.environ.setdefault(key, val)
    except OSError:
        pass

TOOLS_SPEC = [
    {
        "name": "localbox_search_intel",
        "description": "检索 LocalBox 本地 SQLite 历史情报库（支持多关键词）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "搜索关键词"},
                "limit": {"type": "integer", "description": "返回条数上限 (1-50)", "default": 15},
            },
            "required": ["query"],
        },
    },
    {
        "name": "localbox_search_docs",
        "description": "检索 LocalBox 本地文档、代码笔记与离线网页归档库（SQLite FTS5 全文索引）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "搜索关键词"},
                "limit": {"type": "integer", "description": "返回条数上限 (1-50)", "default": 15},
            },
            "required": ["query"],
        },
    },
    {
        "name": "localbox_list_archives",
        "description": "列出 data/clips/ 中已保存的离线网页 Markdown 归档列表",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "description": "最大返回条数 (1-100)", "default": 30},
            },
        },
    },
    {
        "name": "localbox_read_archive",
        "description": "按文件名读取指定离线网页归档的完整 Markdown 正文",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "归档文件名（例如 20261213_xxx.md）"},
            },
            "required": ["name"],
        },
    },
    {
        "name": "localbox_scrape_url",
        "description": "安全抓取公网网页并去噪提取正文（内置 SSRF IP 钉选防护），可选一键归档至本地",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "公网 http/https 链接"},
                "save_archive": {"type": "boolean", "description": "是否同时保存到本地离线归档库", "default": False},
            },
            "required": ["url"],
        },
    },
    {
        "name": "localbox_ocr_image",
        "description": "对本机指定图片路径执行离线 RapidOCR 文字识别（需已安装 requirements-ocr.txt）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "image_path": {"type": "string", "description": "本机图片文件路径"},
            },
            "required": ["image_path"],
        },
    },
    {
        "name": "localbox_read_clipboard",
        "description": "读取 LocalBox 跨端共享剪贴板最新内容及历史记录（打通手机↔电脑↔AI Agent）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "include_history": {"type": "boolean", "description": "是否附带最近历史记录", "default": True},
            },
        },
    },
    {
        "name": "localbox_write_clipboard",
        "description": "向 LocalBox 跨端共享剪贴板写入文本（手机/电脑打开快传页立即可取）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "要写入共享剪贴板的文本内容"},
            },
            "required": ["text"],
        },
    },
]


def _safe_archive_path(raw_name: str) -> Path:
    name = Path(str(raw_name or "")).name.strip()
    if not name or not name.lower().endswith(".md") or ".." in name:
        raise ValueError("非法归档文件名")
    base = CLIPS_DIR.resolve()
    target = (base / name).resolve()
    if not target.is_relative_to(base) or not target.is_file():
        raise FileNotFoundError(f"归档不存在: {name}")
    return target


def _save_archive_md(title: str, src_url: str, content: str) -> str:
    CLIPS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    slug = re.sub(r'[<>:"/\\|?*\x00-\x1f%\s]+', "_", (title or "").strip()).strip("._")[:48] or "article"
    fname = f"{stamp}_{slug}_{secrets.token_hex(3)}.md"
    base = CLIPS_DIR.resolve()
    target = (base / fname).resolve()
    if not target.is_relative_to(base) or target == base:
        raise ValueError("非法归档文件名")
    saved_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    md = f"# {title or src_url}\n\n> 来源: {src_url}  \n> 归档时间: {saved_at}\n\n{content}\n"
    fd, tmp = tempfile.mkstemp(prefix=".mcp_arc_", suffix=".tmp", dir=str(CLIPS_DIR))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(md)
        os.replace(tmp, target)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    try:
        rebuild_docs_index()
    except Exception:
        pass
    return fname


def call_tool(name: str, args: dict) -> dict:
    if name == "localbox_search_intel":
        q = str(args.get("query", "")).strip()
        lim = max(1, min(50, int(args.get("limit") or 15)))
        rows = search_local(q, limit=lim)
        return {"query": q, "count": len(rows), "results": rows}

    if name == "localbox_search_docs":
        q = str(args.get("query", "")).strip()
        lim = max(1, min(50, int(args.get("limit") or 15)))
        rows = search_local_docs(q, limit=lim)
        return {"query": q, "count": len(rows), "results": rows}

    if name == "localbox_list_archives":
        lim = max(1, min(100, int(args.get("limit") or 30)))
        CLIPS_DIR.mkdir(parents=True, exist_ok=True)
        items = []
        for p in CLIPS_DIR.iterdir():
            if not p.is_file() or p.suffix.lower() != ".md" or p.name.endswith(".tmp"):
                continue
            try:
                st = p.stat()
                with p.open("r", encoding="utf-8", errors="replace") as fh:
                    title = fh.readline().strip().lstrip("# ").strip() or p.stem
            except OSError:
                continue
            items.append({"name": p.name, "title": title, "size": st.st_size, "_ts": st.st_mtime})
        items.sort(key=lambda x: x.pop("_ts"), reverse=True)
        return {"count": len(items[:lim]), "archives": items[:lim]}

    if name == "localbox_read_archive":
        target = _safe_archive_path(str(args.get("name", "")))
        return {"name": target.name, "content": target.read_text(encoding="utf-8", errors="replace")}

    if name == "localbox_scrape_url":
        url = str(args.get("url", "")).strip()
        res = scrape_single_url(url)
        if args.get("save_archive") and res.get("content"):
            res["archived_as"] = _save_archive_md(res.get("title", ""), res.get("url", url), res["content"])
        return res

    if name == "localbox_ocr_image":
        if not is_ocr_available():
            raise RuntimeError("未安装 RapidOCR，请运行 pip install -r requirements-ocr.txt")
        p = Path(str(args.get("image_path", "")).strip()).expanduser()
        if not p.is_file():
            raise FileNotFoundError(f"图片不存在: {p}")
        if p.stat().st_size > 15 * 1024 * 1024:
            raise ValueError("图片超过 15MB 上限")
        return run_ocr_bytes(p.read_bytes())

    if name == "localbox_read_clipboard":
        inc_hist = bool(args.get("include_history", True))
        text = ""
        if CLIPBOARD_FILE.is_file():
            text = CLIPBOARD_FILE.read_text(encoding="utf-8", errors="replace")
        res = {"text": text}
        if inc_hist and CLIP_HISTORY_FILE.is_file():
            try:
                hist = json.loads(CLIP_HISTORY_FILE.read_text(encoding="utf-8"))
                if isinstance(hist, list):
                    res["history"] = hist[:20]
            except Exception:
                res["history"] = []
        return res

    if name == "localbox_write_clipboard":
        text = str(args.get("text", ""))
        if len(text.encode("utf-8")) > 512 * 1024:
            raise ValueError("剪贴板文本超过 512KB 上限")
        LAN_SHARE_DIR.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".mcp_clip_", suffix=".tmp", dir=str(LAN_SHARE_DIR))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(text)
            os.replace(tmp, CLIPBOARD_FILE)
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        if text.strip():
            hist = []
            if CLIP_HISTORY_FILE.is_file():
                try:
                    raw_h = json.loads(CLIP_HISTORY_FILE.read_text(encoding="utf-8"))
                    if isinstance(raw_h, list):
                        hist = [x for x in raw_h if isinstance(x, dict) and x.get("text") != text]
                except Exception:
                    pass
            hist.insert(0, {"id": secrets.token_hex(4), "text": text[:65536], "ts": datetime.now(timezone.utc).isoformat()})
            hfd, htmp = tempfile.mkstemp(prefix=".mcp_chist_", suffix=".tmp", dir=str(LAN_SHARE_DIR))
            try:
                with os.fdopen(hfd, "w", encoding="utf-8") as fh:
                    json.dump(hist[:20], fh, ensure_ascii=False)
                os.replace(htmp, CLIP_HISTORY_FILE)
            except Exception:
                try:
                    os.unlink(htmp)
                except OSError:
                    pass
        return {"ok": True, "length": len(text)}

    raise KeyError(f"未知工具: {name}")


def handle_rpc_request(msg: dict) -> dict | None:
    req_id = msg.get("id")
    method = msg.get("method", "")
    params = msg.get("params")
    if not isinstance(params, dict):
        params = {}

    if method == "notifications/initialized":
        return None

    if method == "initialize":
        client_proto = str(params.get("protocolVersion") or "").strip()
        chosen = client_proto if client_proto in SUPPORTED_PROTOCOLS else PROTOCOL_VERSION
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": chosen,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
            },
        }

    if method == "resources/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"resources": []}}

    if method == "prompts/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"prompts": []}}

    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS_SPEC}}

    if method == "tools/call":
        tname = str(params.get("name", ""))
        targs = params.get("arguments") or {}
        if not isinstance(targs, dict):
            targs = {}
        try:
            payload = call_tool(tname, targs)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}],
                    "isError": False,
                },
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": f"调用失败: {exc}"}],
                    "isError": True,
                },
            }

    if req_id is None:
        return None
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def serve_stdio() -> None:
    _load_dotenv_local()
    for stream in (sys.stdin, sys.stdout):
        reconf = getattr(stream, "reconfigure", None)
        if callable(reconf):
            try:
                reconf(encoding="utf-8")
            except Exception:
                pass
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}}
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
            continue
        if not isinstance(msg, dict):
            continue
        resp = handle_rpc_request(msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    serve_stdio()
