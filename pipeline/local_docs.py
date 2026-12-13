"""
LocalBox v6.9.3 本地文档与笔记全文检索引擎（纯 Python 标准库 + SQLite FTS5）：
- 支持通过 .env 的 LOCAL_DOCS_DIRS 配置多个本地目录（分号 ; 分隔）
- 未配置时默认索引项目自身文档（README.md、config/、data/latest_brief.md）确保开箱可用
- 增量扫描（mtime + size 比对），自动跳过 .git / .venv / node_modules / 二进制与超大文件
- 优先使用 SQLite FTS5 高速全文索引，不支持时自动平滑降级为转义 LIKE 检索
"""
import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
DOCS_DB_PATH = ROOT_DIR / "data" / "docs_index.db"

ALLOWED_EXTS = {
    ".md", ".markdown", ".txt", ".rst", ".org",
    ".py", ".go", ".c", ".h", ".cpp", ".rs", ".js", ".ts", ".sh", ".bat", ".ps1",
    ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".csv", ".sql",
}
SKIP_DIRS = {
    ".git", ".svn", ".hg", ".venv", "venv", "node_modules", "__pycache__",
    "dist", "build", "target", ".idea", ".vscode", "lan_share", "auth",
}
MAX_FILE_BYTES = 1024 * 1024  # 单文件最大索引 1 MB
MAX_INDEX_FILES = 5000

_INDEX_LOCK = threading.Lock()
_BUILD_STATE_LOCK = threading.Lock()
_BUILD_STATE: dict = {"running": False, "initial": False, "processed": 0, "error": ""}


class DocsIndexingError(RuntimeError):
    """本地文档索引正在后台首次构建中，供上层区分“建库中(202)”与真实错误"""

    code = "indexing"

    def __init__(self, processed: int = 0, message: str | None = None):
        self.processed = max(0, int(processed))
        if message is None:
            if self.processed > 0:
                message = f"本地文档正在后台首次建库（已扫描 {self.processed} 个文件），请数秒后重试"
            else:
                message = "本地文档正在后台首次建库，请数秒后重试"
        super().__init__(message)


def get_docs_index_status() -> dict:
    with _BUILD_STATE_LOCK:
        running = bool(_BUILD_STATE["running"])
        processed = int(_BUILD_STATE["processed"])
        error = str(_BUILD_STATE["error"])
    return {
        "indexing": running,
        "processed": processed,
        "ready": DOCS_DB_PATH.exists() and not running,
        "error": error,
    }


def get_configured_doc_roots() -> list[Path]:
    """解析 LOCAL_DOCS_DIRS（分号分隔）；未配置时回退至本项目的文档目录"""
    raw = os.getenv("LOCAL_DOCS_DIRS", "").strip()
    roots: list[Path] = []
    if raw:
        for part in raw.split(";"):
            p_str = part.strip().strip('"').strip("'")
            if not p_str:
                continue
            p = Path(p_str).expanduser()
            if not p.is_absolute():
                p = (ROOT_DIR / p).resolve()
            if p.exists():
                roots.append(p.resolve())
    if not roots:
        for rel in ("README.md", "config", "data/latest_brief.md"):
            cand = (ROOT_DIR / rel).resolve()
            if cand.exists():
                roots.append(cand)
    return roots


def format_doc_root(p: Path) -> str:
    """脱敏格式化文档根目录，避免向局域网暴露本机完整绝对路径"""
    try:
        return p.relative_to(ROOT_DIR).as_posix()
    except ValueError:
        return f"[{p.name}]" if p.is_dir() else f"[{p.parent.name}]/{p.name}"


def _has_fts5(conn: sqlite3.Connection) -> bool:
    try:
        mem = sqlite3.connect(":memory:")
        try:
            mem.execute("CREATE VIRTUAL TABLE _fts_probe USING fts5(x);")
            return True
        finally:
            mem.close()
    except sqlite3.OperationalError:
        return False


def _init_docs_db() -> tuple[sqlite3.Connection, bool]:
    DOCS_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DOCS_DB_PATH, timeout=5.0)
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS docs (
            path TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            ext TEXT NOT NULL,
            mtime REAL NOT NULL,
            size INTEGER NOT NULL,
            content TEXT NOT NULL,
            indexed_at TEXT NOT NULL
        )
    """)
    fts_ok = _has_fts5(conn)
    if fts_ok:
        conn.execute("""
            CREATE VIRTUAL TABLE IF NOT EXISTS docs_fts USING fts5(
                path UNINDEXED,
                name,
                content,
                tokenize='unicode61'
            )
        """)
    conn.commit()
    return conn, fts_ok


def _iter_doc_files(roots: list[Path]):
    yielded = 0
    seen: set[str] = set()
    for root in roots:
        if yielded >= MAX_INDEX_FILES:
            return
        if root.is_file():
            key = str(root.resolve())
            if key not in seen and root.suffix.lower() in ALLOWED_EXTS:
                seen.add(key)
                yield root
                yielded += 1
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
            for fn in filenames:
                if yielded >= MAX_INDEX_FILES:
                    return
                fp = Path(dirpath) / fn
                if fp.suffix.lower() not in ALLOWED_EXTS:
                    continue
                key = str(fp.resolve())
                if key in seen:
                    continue
                seen.add(key)
                yield fp
                yielded += 1


def _read_text_safe(fp: Path) -> str | None:
    try:
        st = fp.stat()
        if st.st_size <= 0 or st.st_size > MAX_FILE_BYTES:
            return None
        raw = fp.read_bytes()
        if b"\x00" in raw[:4096]:
            return None
        for enc in ("utf-8", "utf-8-sig", "gb18030"):
            try:
                return raw.decode(enc)
            except UnicodeDecodeError:
                continue
        return raw.decode("utf-8", errors="replace")
    except OSError:
        return None


def rebuild_docs_index() -> dict:
    """增量刷新本地文档索引，仅重新读取新增或变更文件，清理已删除文件"""
    roots = get_configured_doc_roots()
    now_iso = datetime.now(timezone.utc).isoformat()
    added = 0
    updated = 0
    removed = 0
    skipped = 0

    with _INDEX_LOCK:
        is_initial_build = not DOCS_DB_PATH.exists()
        with _BUILD_STATE_LOCK:
            _BUILD_STATE["running"] = True
            _BUILD_STATE["initial"] = is_initial_build
            _BUILD_STATE["processed"] = 0
            _BUILD_STATE["error"] = ""
        conn, fts_ok = _init_docs_db()
        try:
            existing = {
                row[0]: (row[1], row[2])
                for row in conn.execute("SELECT path, mtime, size FROM docs").fetchall()
            }
            alive_paths: set[str] = set()
            processed = 0

            for fp in _iter_doc_files(roots):
                processed += 1
                if processed == 1 or processed % 8 == 0:
                    with _BUILD_STATE_LOCK:
                        _BUILD_STATE["processed"] = processed
                try:
                    st = fp.stat()
                except OSError:
                    continue
                key = str(fp.resolve())
                alive_paths.add(key)
                prev = existing.get(key)
                if prev and abs(prev[0] - st.st_mtime) < 1e-6 and prev[1] == st.st_size:
                    skipped += 1
                    continue
                text = _read_text_safe(fp)
                if text is None:
                    continue
                text = text[:120000]
                if prev is None:
                    added += 1
                else:
                    updated += 1
                conn.execute(
                    """
                    INSERT INTO docs (path, name, ext, mtime, size, content, indexed_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(path) DO UPDATE SET
                        name = excluded.name,
                        ext = excluded.ext,
                        mtime = excluded.mtime,
                        size = excluded.size,
                        content = excluded.content,
                        indexed_at = excluded.indexed_at
                    """,
                    (key, fp.name, fp.suffix.lower(), st.st_mtime, st.st_size, text, now_iso),
                )
                if fts_ok:
                    conn.execute("DELETE FROM docs_fts WHERE path = ?", (key,))
                    conn.execute(
                        "INSERT INTO docs_fts (path, name, content) VALUES (?, ?, ?)",
                        (key, fp.name, text),
                    )

            stale = [p for p in existing if p not in alive_paths]
            for sp in stale:
                conn.execute("DELETE FROM docs WHERE path = ?", (sp,))
                if fts_ok:
                    conn.execute("DELETE FROM docs_fts WHERE path = ?", (sp,))
                removed += 1

            conn.commit()
            total = conn.execute("SELECT COUNT(*) FROM docs").fetchone()[0]
            with _BUILD_STATE_LOCK:
                _BUILD_STATE["processed"] = processed
        except Exception as exc:
            with _BUILD_STATE_LOCK:
                _BUILD_STATE["error"] = str(exc)
            raise
        finally:
            conn.close()
            with _BUILD_STATE_LOCK:
                _BUILD_STATE["running"] = False
                _BUILD_STATE["initial"] = False

    return {
        "ok": True,
        "roots": [format_doc_root(r) for r in roots],
        "total": int(total),
        "added": added,
        "updated": updated,
        "removed": removed,
        "skipped": skipped,
        "fts5": fts_ok,
    }


def _make_snippet(content: str, tokens: list[str], radius: int = 120) -> str:
    low = content.lower()
    pos = -1
    for tok in tokens:
        idx = low.find(tok.lower())
        if idx >= 0:
            pos = idx
            break
    if pos < 0:
        snippet = content[: radius * 2]
    else:
        start = max(0, pos - radius // 2)
        end = min(len(content), pos + radius * 2)
        snippet = ("..." if start > 0 else "") + content[start:end] + ("..." if end < len(content) else "")
    return " ".join(snippet.split())[:300]


_BG_BUILD_EVENT: threading.Event | None = None
_BG_BUILD_LOCK = threading.Lock()


def _ensure_index_with_timeout(wait_sec: float = 3.0) -> None:
    """首次检索时按需触发后台建库：限时等待完成，超时抛出 DocsIndexingError 携带实时扫描进度"""
    global _BG_BUILD_EVENT
    evt: threading.Event | None = None
    with _BG_BUILD_LOCK:
        if _BG_BUILD_EVENT is not None and not _BG_BUILD_EVENT.is_set():
            evt = _BG_BUILD_EVENT
        elif DOCS_DB_PATH.exists():
            with _BUILD_STATE_LOCK:
                initial_building = bool(_BUILD_STATE["running"] and _BUILD_STATE["initial"])
                processed = int(_BUILD_STATE["processed"])
            if not initial_building:
                return
            raise DocsIndexingError(processed=processed)
        else:
            evt = threading.Event()
            _BG_BUILD_EVENT = evt

            def _bg():
                try:
                    rebuild_docs_index()
                except Exception:
                    pass
                finally:
                    evt.set()

            threading.Thread(target=_bg, name="localbox-docs-init", daemon=True).start()

    finished = evt.wait(timeout=wait_sec)
    if not finished:
        with _BUILD_STATE_LOCK:
            processed = int(_BUILD_STATE["processed"])
        raise DocsIndexingError(processed=processed)
    if not DOCS_DB_PATH.exists():
        with _BUILD_STATE_LOCK:
            err = str(_BUILD_STATE["error"])
        raise RuntimeError(f"本地文档索引建立失败: {err or '未知错误'}")


def search_local_docs(query: str, limit: int = 20, wait_sec: float = 3.0) -> list[dict]:
    """全文检索本地文档；首次检索若索引不存在则在后台构建（限时等待避免大目录卡死）"""
    q = (query or "").strip()
    if not q:
        return []
    _ensure_index_with_timeout(wait_sec)

    tokens = [t.strip() for t in q.split() if t.strip()][:6]
    if not tokens:
        return []

    uri = f"{DOCS_DB_PATH.resolve().as_uri()}?mode=ro"
    conn = None
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=5.0)
        conn.execute("PRAGMA busy_timeout=5000;")
        conn.execute("SELECT 1 FROM sqlite_master LIMIT 1;").fetchone()
    except sqlite3.OperationalError:
        if conn is not None:
            conn.close()
        conn = sqlite3.connect(DOCS_DB_PATH, timeout=5.0)
        conn.execute("PRAGMA busy_timeout=5000;")
        conn.execute("PRAGMA query_only=ON;")
    conn.row_factory = sqlite3.Row
    rows = []
    try:
        # 优先 FTS5（对英文/分词极快），若无命中或无 FTS5 则回退转义 LIKE（确保中文任意子串 100% 命中）
        has_fts_tbl = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='docs_fts'"
        ).fetchone() is not None
        if has_fts_tbl and all(t.isascii() and t.isalnum() for t in tokens):
            fts_q = " AND ".join(f'"{t}"*' for t in tokens)
            try:
                rows = conn.execute(
                    """
                    SELECT d.path, d.name, d.ext, d.size, d.content
                    FROM docs_fts f
                    JOIN docs d ON d.path = f.path
                    WHERE docs_fts MATCH ?
                    ORDER BY bm25(docs_fts)
                    LIMIT ?
                    """,
                    (fts_q, limit),
                ).fetchall()
            except sqlite3.OperationalError:
                rows = []

        if not rows:
            clauses = []
            params: list = []
            for tok in tokens:
                esc_t = tok.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                like = f"%{esc_t}%"
                clauses.append("(name LIKE ? ESCAPE '\\' OR content LIKE ? ESCAPE '\\')")
                params.extend([like, like])
            where_sql = " AND ".join(clauses)
            rows = conn.execute(
                f"""
                SELECT path, name, ext, size, content
                FROM docs
                WHERE {where_sql}
                ORDER BY mtime DESC
                LIMIT ?
                """,
                (*params, limit),
            ).fetchall()
    finally:
        conn.close()

    roots = get_configured_doc_roots()
    results = []
    for r in rows:
        p_obj = Path(r["path"])
        disp_path = p_obj.name
        try:
            disp_path = str(p_obj.relative_to(ROOT_DIR))
        except ValueError:
            for root in roots:
                try:
                    if root.is_dir():
                        rel = p_obj.relative_to(root)
                        disp_path = f"[{root.name}]/{rel.as_posix()}"
                        break
                    elif p_obj.resolve() == root.resolve():
                        disp_path = f"[{root.parent.name}]/{p_obj.name}"
                        break
                except ValueError:
                    continue
        results.append({
            "engine": "docs",
            "title": f"{r['name']}  ({disp_path})",
            "url": "",
            "summary": _make_snippet(r["content"], tokens),
            "meta": f"本地文档 · {r['ext']} · {r['size'] / 1024:.1f} KB",
        })
    return results
