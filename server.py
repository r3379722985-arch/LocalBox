"""
LocalBox v8.1 本地混合服务（零额外依赖）：
- 托管前端 PWA（禁用目录浏览）+ 提供联邦聚合搜索、本地文档 FTS5、离线 OCR、单页抓取、局域网共享剪贴板与流式文件快传 API
- 默认仅绑定 127.0.0.1；--lan 模式监听 0.0.0.0 并对非本机设备按 IP 独立启用 8 位 PIN + 读写统一指数退避防爆破
- Windows 下禁用 SO_REUSEADDR 并主动探测端口占用，确保端口冲突自动切换 100% 生效
- 共享目录采用线程锁 + 并发上传额度预留 + 同名覆盖扣除，消除配额竞态与误判
"""
import argparse
import functools
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import webbrowser
import zipfile
from collections import deque
from datetime import datetime, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT_DIR = Path(__file__).resolve().parent
PUBLIC_DIR = ROOT_DIR / "public"
LAN_SHARE_DIR = ROOT_DIR / "data" / "lan_share"
CLIPS_DIR = ROOT_DIR / "data" / "clips"
CLIPBOARD_FILE = LAN_SHARE_DIR / "clipboard.txt"
CLIP_HISTORY_FILE = LAN_SHARE_DIR / "clip_history.json"
MAX_CLIP_HISTORY = 20
MAX_CLIP_BYTES = 512 * 1024                # 512 KB
MAX_ARCHIVE_BYTES = 256 * 1024             # 单篇网页归档上限 256 KB
MAX_ARCHIVES_COUNT = 500                   # 最多保留 500 篇离线归档
MAX_UPLOAD_BYTES = 100 * 1024 * 1024       # 100 MB
MAX_SHARE_TOTAL_BYTES = 500 * 1024 * 1024  # 共享目录总上限 500 MB
STREAM_CHUNK_BYTES = 64 * 1024             # 64 KB 流式读写块
PAIR_CODE_TTL_SEC = 60.0                   # 扫码配对码 60 秒单次有效
MAX_SSE_CLIENTS = 16

WINDOWS_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}

sys.path.insert(0, str(ROOT_DIR / "pipeline"))
from local_docs import format_doc_root, get_configured_doc_roots, rebuild_docs_index
from media_engine import MediaBusyError, is_ffmpeg_available, process_media_stream
from ocr_engine import OcrBusyError, is_ocr_available, run_ocr_bytes
from search_engine import federated_search, scrape_single_url

_RUN_LOCK = threading.Lock()
_AUTH_LOCK = threading.Lock()
_SHARE_LOCK = threading.Lock()
_LOG_LOCK = threading.Lock()
_PAIR_LOCK = threading.Lock()
_PAIR_CODES: dict[str, float] = {}
_SSE_LOCK = threading.Lock()
_SSE_COND = threading.Condition(_SSE_LOCK)
_SSE_SEQ = 0
_SSE_EVENTS: deque[tuple[int, str]] = deque(maxlen=64)
_SSE_CLIENTS = 0
_SHUTDOWN_EVENT = threading.Event()
_INFLIGHT_UPLOAD_BYTES = 0
_AUTH_STATE_BY_IP: dict[str, dict] = {}


def publish_event(kind: str) -> None:
    """向所有在线 SSE 客户端广播变更事件（零轮询实时同步）"""
    global _SSE_SEQ
    with _SSE_COND:
        _SSE_SEQ += 1
        _SSE_EVENTS.append((_SSE_SEQ, str(kind)))
        _SSE_COND.notify_all()


def _trigger_docs_reindex_bg() -> None:
    def _job() -> None:
        try:
            rebuild_docs_index()
        except Exception as exc:
            print(f"[WARN] 后台文档索引刷新失败: {exc}", flush=True)
    threading.Thread(target=_job, name="localbox-docs-bg", daemon=True).start()


def resolve_clip_path(raw_name: str, unquote: bool = True) -> tuple[str, Path] | None:
    """校验离线网页归档文件名，仅允许 CLIPS_DIR 内的 .md 文件"""
    base = CLIPS_DIR.resolve()
    name = sanitize_filename(raw_name, unquote=unquote)
    if not name.lower().endswith(".md"):
        return None
    target = (base / name).resolve()
    if not target.is_relative_to(base) or target == base:
        return None
    return name, target


def load_clip_history() -> list[dict]:
    try:
        raw = json.loads(CLIP_HISTORY_FILE.read_text(encoding="utf-8"))
        if isinstance(raw, list):
            return [x for x in raw if isinstance(x, dict) and isinstance(x.get("text"), str)][:MAX_CLIP_HISTORY]
    except Exception:
        pass
    return []


def append_clip_history(text: str) -> list[dict]:
    clean = text.strip()
    if not clean:
        return load_clip_history()
    LAN_SHARE_DIR.mkdir(parents=True, exist_ok=True)
    hist = [x for x in load_clip_history() if x.get("text") != text]
    entry = {
        "id": secrets.token_hex(4),
        "text": text[:65536],
        "ts": datetime.now(timezone.utc).isoformat(),
    }
    hist.insert(0, entry)
    hist = hist[:MAX_CLIP_HISTORY]
    fd, tmp = tempfile.mkstemp(prefix=".chist_", suffix=".tmp", dir=str(LAN_SHARE_DIR))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(hist, fh, ensure_ascii=False)
        os.replace(tmp, CLIP_HISTORY_FILE)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
    return hist
_STATE = {
    "running": False,
    "last_run": None,
    "last_exit_code": None,
    "last_log": "",
}


def _fmt_bytes(num_bytes: int) -> str:
    if num_bytes >= 1024 * 1024 and num_bytes % (1024 * 1024) == 0:
        return f"{num_bytes // (1024 * 1024)}MB"
    if num_bytes >= 1024 * 1024:
        return f"{num_bytes / (1024 * 1024):.1f}MB"
    if num_bytes >= 1024:
        return f"{num_bytes // 1024}KB"
    return f"{num_bytes}B"


def _valid_port(value: str) -> int:
    try:
        p = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("端口必须是整数") from exc
    if p < 0 or p > 65535:
        raise argparse.ArgumentTypeError("端口必须在 0 到 65535 之间")
    return p


def _is_port_listening(port: int, host: str = "127.0.0.1") -> bool:
    """主动连接探测目标端口是否已有服务监听（避免 Windows 下 SO_REUSEADDR 双重监听）"""
    if port <= 0:
        return False
    probe_host = "127.0.0.1" if host in {"", "0.0.0.0", "localhost"} else ("::1" if host == "::" else host)
    family = socket.AF_INET6 if ":" in probe_host else socket.AF_INET
    try:
        with socket.socket(family, socket.SOCK_STREAM) as s:
            s.settimeout(0.15)
            return s.connect_ex((probe_host, port)) == 0
    except OSError:
        return False


def load_dotenv_local() -> None:
    env_file = ROOT_DIR / ".env"
    if not env_file.exists():
        return
    for raw in env_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip()
        if not k:
            continue
        if len(v) >= 2 and v[0] == v[-1] and v[0] in {"'", '"'}:
            v = v[1:-1]
        elif " #" in v:
            v = v.split(" #", 1)[0].rstrip()
        os.environ.setdefault(k, v)


_RESERVED_SHARE_FILES = {"clipboard.txt", "clip_history.json"}


def sanitize_filename(raw_name: str, unquote: bool = True) -> str:
    """清洗上传文件名，阻断路径穿越、非法字符、内部保留文件与 Windows 保留设备名（含多后缀）"""
    name = (urllib.parse.unquote(raw_name or "") if unquote else (raw_name or "")).strip()
    name = Path(name.replace("\\", "/")).name
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(". ")
    if not name or name in {".", ".."} or name.lower() in _RESERVED_SHARE_FILES or name.lower().endswith(".tmp"):
        name = f"file_{int(time.time())}.bin"
    stem = name.split(".", 1)[0].upper().rstrip(". ")
    if stem in WINDOWS_RESERVED_NAMES:
        name = f"file_{name}"
    if len(name) > 120:
        suffix = Path(name).suffix
        if suffix and len(suffix) <= 16 and len(suffix) < len(name):
            base = name[:-len(suffix)][: 120 - len(suffix)].rstrip(". ")
            name = (base or "file") + suffix
        else:
            name = name[:120].rstrip(". ") or f"file_{int(time.time())}.bin"
    return name


def resolve_share_path(raw_name: str) -> tuple[str, Path] | None:
    """严格边界校验，防止目录穿越与前缀绕过"""
    base = LAN_SHARE_DIR.resolve()
    name = sanitize_filename(raw_name)
    target = (base / name).resolve()
    if not target.is_relative_to(base) or target == base:
        return None
    return name, target


def get_lan_ips() -> list[str]:
    """收集本机私有 IPv4：默认出网路由 IP 排第 1，其次 192.168.x，过滤 TUN/CGNAT/链路本地网段"""
    candidates: list[str] = []
    default_route_ip = ""
    excluded_nets = (
        ipaddress.ip_network("198.18.0.0/15"),   # 常见代理 TUN
        ipaddress.ip_network("169.254.0.0/16"),  # 链路本地
        ipaddress.ip_network("100.64.0.0/10"),   # CGNAT / Tailscale
    )
    virtual_nets = (
        ipaddress.ip_network("172.17.0.0/16"),   # Docker 默认网桥
        ipaddress.ip_network("192.168.56.0/24"), # VirtualBox Host-Only
    )

    def _is_valid_lan(ip_str: str, allow_virtual: bool = False) -> bool:
        try:
            ip_obj = ipaddress.ip_address(ip_str)
            if (
                ip_obj.version != 4
                or not ip_obj.is_private
                or ip_obj.is_loopback
                or any(ip_obj in net for net in excluded_nets)
            ):
                return False
            if not allow_virtual and any(ip_obj in net for net in virtual_nets):
                return False
            return True
        except ValueError:
            return False

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            cand = s.getsockname()[0]
            if _is_valid_lan(cand, allow_virtual=True):
                default_route_ip = cand
                candidates.append(cand)
    except Exception:
        pass

    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip_str = info[4][0]
            if _is_valid_lan(ip_str, allow_virtual=False) and ip_str not in candidates:
                candidates.append(ip_str)
    except Exception:
        pass

    candidates.sort(
        key=lambda ip: (
            0 if ip == default_route_ip else 1,
            0 if ip.startswith("192.168.") else 1,
            ip,
        )
    )
    return candidates


def _run_pipeline_bg() -> None:
    try:
        child_env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
        proc = subprocess.run(
            [sys.executable, "-X", "utf8", str(ROOT_DIR / "pipeline" / "run.py")],
            cwd=str(ROOT_DIR),
            env=child_env,
            timeout=300,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        output = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
        _STATE["last_exit_code"] = proc.returncode
        _STATE["last_log"] = output.strip()[-2000:]
    except subprocess.TimeoutExpired:
        _STATE["last_exit_code"] = 124
        _STATE["last_log"] = "采集任务超过 300 秒已强制终止。"
    except Exception as exc:
        _STATE["last_exit_code"] = -1
        _STATE["last_log"] = str(exc)
    finally:
        _STATE["last_run"] = datetime.now(timezone.utc).isoformat()
        _STATE["running"] = False
        _RUN_LOCK.release()
        publish_event("intel")


class LocalBoxHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = (os.name != "nt")
    daemon_threads = True

    def server_bind(self):
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            try:
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            except OSError:
                pass
        super().server_bind()


class LocalBoxHandler(SimpleHTTPRequestHandler):
    auth_token: str = ""
    lan_mode: bool = False
    lan_urls: list[str] = []
    allowed_hosts: set[str] = {"127.0.0.1", "localhost", "::1"}

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        super().end_headers()

    def list_directory(self, path):
        """禁止暴露静态目录文件清单"""
        self.send_error(403, "Directory listing disabled")
        return None

    def _send_json(self, code: int, payload: dict, close_conn: bool = False) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        if close_conn or code >= 400:
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        try:
            self.wfile.write(raw)
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def _is_loopback_client(self) -> bool:
        try:
            ip = ipaddress.ip_address(self.client_address[0])
            mapped = getattr(ip, "ipv4_mapped", None)
            return (mapped if mapped is not None else ip).is_loopback
        except ValueError:
            return False

    def _is_allowed_host(self) -> bool:
        raw_host = (self.headers.get("Host") or "").strip().lower()
        if not raw_host:
            return False
        if raw_host.startswith("["):
            host_only = raw_host.split("]", 1)[0].lstrip("[")
        else:
            host_only = raw_host.split(":", 1)[0]
        if host_only in self.allowed_hosts:
            return True
        if self.lan_mode:
            try:
                ip_obj = ipaddress.ip_address(host_only)
                return ip_obj.is_private or ip_obj.is_loopback
            except ValueError:
                return False
        return False

    def _is_same_origin(self) -> bool:
        host = (self.headers.get("Host") or "").lower()
        origin = self.headers.get("Origin")
        if origin:
            return urlsplit(origin).netloc.lower() == host
        referer = self.headers.get("Referer")
        if referer:
            return urlsplit(referer).netloc.lower() == host
        return True

    def _needs_pin(self) -> bool:
        return self.lan_mode and not self._is_loopback_client()

    def _verify_token_with_backoff(self) -> tuple[bool, str]:
        """读写统一的按 IP 独立退避 PIN 校验（2/4/8/16/30 秒封顶）；空 token 不触发退避计数"""
        if not self._needs_pin():
            return True, ""
        provided = (self.headers.get("X-LocalBox-Token") or "").strip()
        if not provided:
            return False, "局域网访问需要提供 8 位 PIN 口令"

        client_ip = str(self.client_address[0])
        with _AUTH_LOCK:
            now = time.monotonic()
            if len(_AUTH_STATE_BY_IP) > 256:
                expired = [ip for ip, st in _AUTH_STATE_BY_IP.items() if st["locked_until"] < now - 300]
                for ip in expired:
                    _AUTH_STATE_BY_IP.pop(ip, None)

            rec = _AUTH_STATE_BY_IP.setdefault(client_ip, {"failed": 0, "locked_until": 0.0})
            if now < rec["locked_until"]:
                wait_s = int(rec["locked_until"] - now) + 1
                return False, f"输错次数过多，请等待 {wait_s} 秒后再试"
            if secrets.compare_digest(provided, self.auth_token):
                rec["failed"] = 0
                rec["locked_until"] = 0.0
                return True, ""
            rec["failed"] += 1
            delay = min(30.0, 2.0 * (2 ** min(rec["failed"] - 1, 4)))
            rec["locked_until"] = now + delay
            return False, f"局域网访问口令 (PIN) 错误，请 {int(delay) + 1} 秒后重试"

    def _check_ip_lockout(self) -> tuple[bool, str]:
        client_ip = str(self.client_address[0])
        with _AUTH_LOCK:
            now = time.monotonic()
            rec = _AUTH_STATE_BY_IP.get(client_ip)
            if rec and now < rec["locked_until"]:
                wait_s = int(rec["locked_until"] - now) + 1
                return False, f"尝试次数过多，请等待 {wait_s} 秒后再试"
        return True, ""

    def _record_ip_failure(self) -> str:
        client_ip = str(self.client_address[0])
        with _AUTH_LOCK:
            now = time.monotonic()
            if len(_AUTH_STATE_BY_IP) > 256:
                expired = [ip for ip, st in _AUTH_STATE_BY_IP.items() if st["locked_until"] < now - 300]
                for ip in expired:
                    _AUTH_STATE_BY_IP.pop(ip, None)
            rec = _AUTH_STATE_BY_IP.setdefault(client_ip, {"failed": 0, "locked_until": 0.0})
            rec["failed"] += 1
            delay = min(30.0, 2.0 * (2 ** min(rec["failed"] - 1, 4)))
            rec["locked_until"] = now + delay
            return f"配对码无效或已过期，请 {int(delay) + 1} 秒后重试或重新扫码"

    def _clear_ip_failure(self) -> None:
        client_ip = str(self.client_address[0])
        with _AUTH_LOCK:
            rec = _AUTH_STATE_BY_IP.get(client_ip)
            if rec:
                rec["failed"] = 0
                rec["locked_until"] = 0.0

    def _drain_bytes(self, count: int, max_drain: int = 10 * 1024 * 1024) -> None:
        """限时排空适量未读请求体，既防止内核发 TCP RST，又防慢速连接挂死线程"""
        if not (0 < count <= max_drain):
            return
        old_to = None
        try:
            old_to = self.connection.gettimeout()
            self.connection.settimeout(3.0)
        except OSError:
            pass
        rem = count
        try:
            while rem > 0:
                chunk = self.rfile.read(min(STREAM_CHUNK_BYTES, rem))
                if not chunk:
                    break
                rem -= len(chunk)
        except OSError:
            pass
        finally:
            try:
                self.connection.settimeout(old_to)
            except OSError:
                pass

    def _drain_unread(self, max_drain: int = 10 * 1024 * 1024) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return
        self._drain_bytes(length, max_drain=max_drain)

    def _guard_mutating(self, expected_action: str) -> bool:
        if not self._is_allowed_host():
            self._drain_unread()
            self._send_json(403, {"ok": False, "message": "拒绝非法 Host 请求"}, close_conn=True)
            return False
        if not self._is_same_origin():
            self._drain_unread()
            self._send_json(403, {"ok": False, "message": "拒绝跨站请求 (Origin 不匹配)"}, close_conn=True)
            return False
        if self.headers.get("X-LocalBox-Action") != expected_action:
            self._drain_unread()
            self._send_json(403, {"ok": False, "message": "缺少合法操作请求头"}, close_conn=True)
            return False
        tok_ok, tok_msg = self._verify_token_with_backoff()
        if not tok_ok:
            self._drain_unread()
            self._send_json(401, {"ok": False, "message": tok_msg}, close_conn=True)
            return False
        return True

    def _guard_private_get(self) -> bool:
        """所有私密只读接口统一接入退避限速，封堵只读口爆破 PIN 通道"""
        if not self._is_allowed_host():
            self._send_json(403, {"error": "非法 Host 请求"})
            return False
        tok_ok, tok_msg = self._verify_token_with_backoff()
        if not tok_ok:
            self._send_json(401, {"error": tok_msg})
            return False
        return True

    def _parse_content_length(self, max_bytes: int) -> int | None:
        te = (self.headers.get("Transfer-Encoding") or "").lower()
        if "chunked" in te and "Content-Length" not in self.headers:
            self._send_json(411, {"ok": False, "message": "不支持分块上传，请提供 Content-Length"}, close_conn=True)
            return None
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_json(400, {"ok": False, "message": "无效的 Content-Length"}, close_conn=True)
            return None
        if length < 0 or length > max_bytes:
            self._drain_bytes(length)
            self._send_json(413, {"ok": False, "message": f"请求体超出大小上限 ({_fmt_bytes(max_bytes)})"}, close_conn=True)
            return None
        return length

    def _read_body(self, max_bytes: int) -> bytes | None:
        length = self._parse_content_length(max_bytes)
        if length is None:
            return None
        return self.rfile.read(length) if length > 0 else b""

    def do_GET(self):
        parsed = urlsplit(self.path)
        path = parsed.path

        if path == "/api/status":
            if not self._is_allowed_host():
                self._send_json(403, {"error": "非法 Host 请求"})
                return
            needs_pin = self._needs_pin()
            has_token_hdr = bool((self.headers.get("X-LocalBox-Token") or "").strip())
            authed = False
            if not needs_pin:
                authed = True
            elif has_token_hdr:
                # 携带了 token 才进入退避校验；错误时返回 401 让前端立即清理过期 PIN，避免静默累计锁定
                authed, tok_msg = self._verify_token_with_backoff()
                if not authed:
                    self._send_json(401, {"error": tok_msg})
                    return

            payload = {
                "local_server": True,
                "version": "8.1",
                "lan_mode": self.lan_mode,
                "auth_required": needs_pin,
                "searxng_configured": bool(os.getenv("SEARXNG_URL", "").strip()),
                "ocr_available": is_ocr_available(),
                "ffmpeg_available": is_ffmpeg_available(),
                "vendor_ready": all((PUBLIC_DIR / "vendor" / f).is_file() for f in ("pdf-lib.min.js", "jsQR.js", "pdf.min.js", "pdf.worker.min.js")),
            }
            if authed:
                payload.update({
                    "running": _STATE["running"],
                    "last_run": _STATE["last_run"],
                    "last_exit_code": _STATE["last_exit_code"],
                    "last_log": _STATE["last_log"],
                    "lan_urls": list(self.lan_urls),
                    "docs_roots": [format_doc_root(p) for p in get_configured_doc_roots()],
                })
            self._send_json(200, payload)
            return

        if path == "/api/search":
            if not self._guard_private_get():
                return
            qs = parse_qs(parsed.query)
            q = (qs.get("q", [""])[0]).strip()[:200]
            eng_raw = (qs.get("engines", ["local,github,fdroid,hn"])[0]).strip()
            engines = [e.strip() for e in eng_raw.split(",") if e.strip()]
            self._send_json(200, federated_search(q, engines))
            return

        if path == "/api/clip":
            if not self._guard_private_get():
                return
            try:
                st = CLIPBOARD_FILE.stat()
                text = CLIPBOARD_FILE.read_text(encoding="utf-8", errors="replace")
                mtime = datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat()
            except FileNotFoundError:
                text, mtime = "", ""
            with _SHARE_LOCK:
                history = load_clip_history()
            self._send_json(200, {"text": text, "updated_at": mtime, "history": history})
            return

        if path == "/api/files":
            if not self._guard_private_get():
                return
            LAN_SHARE_DIR.mkdir(parents=True, exist_ok=True)
            items = []
            for p in LAN_SHARE_DIR.iterdir():
                if not p.is_file() or p.name.lower() in _RESERVED_SHARE_FILES or p.name.startswith(".") or p.name.endswith(".tmp"):
                    continue
                try:
                    st = p.stat()
                except OSError:
                    continue
                items.append({
                    "name": p.name,
                    "size": st.st_size,
                    "mtime": datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(),
                    "_ts": st.st_mtime,
                })
            items.sort(key=lambda x: x.pop("_ts"), reverse=True)
            self._send_json(200, {"files": items})
            return

        if path == "/api/files-zip":
            if not self._guard_private_get():
                return
            LAN_SHARE_DIR.mkdir(parents=True, exist_ok=True)
            files_to_pack = [
                p for p in sorted(LAN_SHARE_DIR.iterdir(), key=lambda x: x.name.lower())
                if p.is_file() and p.name.lower() not in _RESERVED_SHARE_FILES and not p.name.startswith(".") and not p.name.endswith(".tmp")
            ]
            if not files_to_pack:
                self._send_json(404, {"error": "暂无可打包下载的共享文件"})
                return
            total_sz = sum(p.stat().st_size for p in files_to_pack if p.exists())
            if total_sz > 200 * 1024 * 1024:
                self._send_json(413, {"error": "打包文件总大小超过 200MB 上限，请单独下载大文件"})
                return
            zfd, ztmp = tempfile.mkstemp(prefix="localbox_bundle_", suffix=".zip.tmp")
            os.close(zfd)
            try:
                with zipfile.ZipFile(ztmp, "w", zipfile.ZIP_DEFLATED) as zf:
                    for fp in files_to_pack:
                        try:
                            zf.write(fp, arcname=fp.name)
                        except OSError:
                            continue
                zsize = os.path.getsize(ztmp)
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Disposition", 'attachment; filename="localbox-share-bundle.zip"')
                self.send_header("Content-Length", str(zsize))
                self.end_headers()
                try:
                    with open(ztmp, "rb") as fh:
                        shutil.copyfileobj(fh, self.wfile, length=STREAM_CHUNK_BYTES)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass
            finally:
                try:
                    os.unlink(ztmp)
                except OSError:
                    pass
            return

        if path.startswith("/api/files/"):
            if not self._guard_private_get():
                return
            resolved = resolve_share_path(path[len("/api/files/"):])
            if not resolved or not resolved[1].is_file():
                self._send_json(404, {"error": "文件不存在"})
                return
            name, target = resolved
            fh = None
            try:
                fh = target.open("rb")
                file_size = os.fstat(fh.fileno()).st_size
            except FileNotFoundError:
                self._send_json(404, {"error": "文件不存在"})
                return
            except OSError:
                if fh is not None:
                    fh.close()
                self._send_json(500, {"error": "文件无法读取"})
                return
            ascii_name = re.sub(r'[^0-9A-Za-z._-]', '_', name) or "download.bin"
            encoded_name = urllib.parse.quote(name)
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Disposition", f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{encoded_name}")
            self.send_header("Content-Length", str(file_size))
            self.end_headers()
            try:
                with fh:
                    shutil.copyfileobj(fh, self.wfile, length=STREAM_CHUNK_BYTES)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass
            return

        if path == "/api/events":
            if not self._guard_private_get():
                return
            global _SSE_CLIENTS
            with _SSE_LOCK:
                if _SSE_CLIENTS >= MAX_SSE_CLIENTS:
                    self._send_json(503, {"error": "实时连接数已达上限"})
                    return
                _SSE_CLIENTS += 1
                last_seq = _SSE_SEQ
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Accel-Buffering", "no")
            self.send_header("Connection", "close")
            self.close_connection = True
            self.end_headers()
            try:
                self.wfile.write(b": connected\n\n")
                self.wfile.flush()
                while not _SHUTDOWN_EVENT.is_set():
                    with _SSE_COND:
                        _SSE_COND.wait_for(
                            lambda: _SHUTDOWN_EVENT.is_set() or _SSE_SEQ != last_seq,
                            timeout=15.0,
                        )
                        if _SHUTDOWN_EVENT.is_set():
                            break
                        pending = [(seq, kind) for seq, kind in _SSE_EVENTS if seq > last_seq]
                        cur_seq = _SSE_SEQ
                    if pending:
                        for seq, kind in pending:
                            payload = json.dumps({"kind": kind, "seq": seq}, ensure_ascii=False)
                            self.wfile.write(f"event: update\ndata: {payload}\n\n".encode("utf-8"))
                        self.wfile.flush()
                        last_seq = cur_seq
                    else:
                        last_seq = cur_seq
                        self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                pass
            finally:
                with _SSE_LOCK:
                    _SSE_CLIENTS = max(0, _SSE_CLIENTS - 1)
            return

        if path == "/api/clips":
            if not self._guard_private_get():
                return
            CLIPS_DIR.mkdir(parents=True, exist_ok=True)
            items = []
            for p in CLIPS_DIR.iterdir():
                if not p.is_file() or p.suffix.lower() != ".md" or p.name.endswith(".tmp"):
                    continue
                try:
                    st = p.stat()
                    first_line = ""
                    with p.open("r", encoding="utf-8", errors="replace") as fh:
                        first_line = fh.readline().strip().lstrip("# ").strip()
                except OSError:
                    continue
                items.append({
                    "name": p.name,
                    "title": first_line or p.stem,
                    "size": st.st_size,
                    "mtime": datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(),
                    "_ts": st.st_mtime,
                })
            items.sort(key=lambda x: x.pop("_ts"), reverse=True)
            self._send_json(200, {"clips": items})
            return

        if path.startswith("/api/clips/"):
            if not self._guard_private_get():
                return
            resolved = resolve_clip_path(path[len("/api/clips/"):])
            if not resolved or not resolved[1].is_file():
                self._send_json(404, {"error": "归档不存在"})
                return
            name, target = resolved
            try:
                content = target.read_text(encoding="utf-8", errors="replace")
            except OSError:
                self._send_json(500, {"error": "归档读取失败"})
                return
            self._send_json(200, {"ok": True, "name": name, "content": content})
            return

        if path.startswith("/api/"):
            self._send_json(404, {"error": "Not found"})
            return

        super().do_GET()

    def do_POST(self):
        global _INFLIGHT_UPLOAD_BYTES
        path = urlsplit(self.path).path

        if path == "/api/trigger":
            if not self._guard_mutating("trigger"):
                return
            if not _RUN_LOCK.acquire(blocking=False):
                self._send_json(409, {"ok": False, "message": "采集任务正在运行中，请稍候"})
                return
            _STATE["running"] = True
            try:
                threading.Thread(target=_run_pipeline_bg, daemon=True).start()
            except Exception as exc:
                _STATE["running"] = False
                _RUN_LOCK.release()
                print(f"[ERR] 启动后台任务失败: {exc}", flush=True)
                self._send_json(500, {"ok": False, "message": "启动后台任务失败，请查看控制台日志"})
                return
            self._send_json(202, {"ok": True, "message": "已启动本地情报采集"})
            return

        if path == "/api/scrape":
            if not self._guard_mutating("scrape"):
                return
            raw = self._read_body(16 * 1024)
            if raw is None:
                return
            try:
                body = json.loads(raw.decode("utf-8"))
                result = scrape_single_url(body.get("url", ""))
                self._send_json(200, {"ok": True, **result})
            except Exception as exc:
                self._send_json(400, {"ok": False, "message": str(exc)})
            return

        if path == "/api/clip":
            if not self._guard_mutating("clip"):
                return
            raw = self._read_body(MAX_CLIP_BYTES)
            if raw is None:
                return
            try:
                body = json.loads(raw.decode("utf-8"))
                text = str(body.get("text", ""))
                with _SHARE_LOCK:
                    LAN_SHARE_DIR.mkdir(parents=True, exist_ok=True)
                    cfd, ctmp = tempfile.mkstemp(prefix=".clip_", suffix=".tmp", dir=str(LAN_SHARE_DIR))
                    try:
                        with os.fdopen(cfd, "w", encoding="utf-8") as cfh:
                            cfh.write(text)
                        os.replace(ctmp, CLIPBOARD_FILE)
                    except Exception:
                        try:
                            os.unlink(ctmp)
                        except OSError:
                            pass
                        raise
                    history = append_clip_history(text)
                publish_event("clip")
                self._send_json(200, {"ok": True, "length": len(text), "history": history})
            except Exception as exc:
                print(f"[ERR] 剪贴板写入失败: {exc}", flush=True)
                self._send_json(400, {"ok": False, "message": "剪贴板同步失败，请检查请求格式"})
            return

        if path == "/api/files":
            if not self._guard_mutating("upload"):
                return
            length = self._parse_content_length(MAX_UPLOAD_BYTES)
            if length is None:
                return
            LAN_SHARE_DIR.mkdir(parents=True, exist_ok=True)
            resolved = resolve_share_path(self.headers.get("X-Filename", ""))
            if not resolved:
                self._drain_unread()
                self._send_json(400, {"ok": False, "message": "非法文件名"}, close_conn=True)
                return
            fname, target = resolved

            # 线程安全配额核算：排除将被替换的同名旧文件体积，并计入并发在途上传预留额度
            reserved = False
            quota_exceeded = False
            with _SHARE_LOCK:
                used_bytes = 0
                for p in LAN_SHARE_DIR.iterdir():
                    if not p.is_file() or p.name.lower() in _RESERVED_SHARE_FILES or p.name.startswith(".") or p.name.endswith(".tmp"):
                        continue
                    try:
                        if p.resolve() == target:
                            continue
                        used_bytes += p.stat().st_size
                    except OSError:
                        pass
                if used_bytes + _INFLIGHT_UPLOAD_BYTES + length > MAX_SHARE_TOTAL_BYTES:
                    quota_exceeded = True
                else:
                    _INFLIGHT_UPLOAD_BYTES += length
                    reserved = True
            if quota_exceeded:
                self._drain_unread()
                self._send_json(507, {"ok": False, "message": f"共享目录已达 {_fmt_bytes(MAX_SHARE_TOTAL_BYTES)} 总配额，请先删除旧文件"}, close_conn=True)
                return

            tmp_name = None
            written = 0
            try:
                tmp_fd, tmp_name = tempfile.mkstemp(prefix=".up_", suffix=".tmp", dir=str(LAN_SHARE_DIR))
                with os.fdopen(tmp_fd, "wb") as fh:
                    remaining = length
                    while remaining > 0:
                        chunk = self.rfile.read(min(STREAM_CHUNK_BYTES, remaining))
                        if not chunk:
                            break
                        fh.write(chunk)
                        written += len(chunk)
                        remaining -= len(chunk)
                if written != length:
                    raise ValueError("连接中断，文件传输不完整")
                os.replace(tmp_name, target)
                tmp_name = None
            except ValueError as exc:
                self._send_json(400, {"ok": False, "message": f"上传失败: {exc}"})
                return
            except Exception as exc:
                self._drain_bytes(length - written)
                print(f"[ERR] 文件上传落盘失败 ({fname}): {exc}", flush=True)
                self._send_json(400, {"ok": False, "message": "上传失败：文件无法保存，请更换文件名或重试"}, close_conn=True)
                return
            finally:
                if tmp_name:
                    try:
                        os.unlink(tmp_name)
                    except OSError:
                        pass
                if reserved:
                    with _SHARE_LOCK:
                        _INFLIGHT_UPLOAD_BYTES = max(0, _INFLIGHT_UPLOAD_BYTES - length)

            publish_event("files")
            self._send_json(201, {"ok": True, "name": fname, "size": written})
            return

        if path == "/api/docs/reindex":
            if not self._guard_mutating("reindex"):
                return
            try:
                stats = rebuild_docs_index()
                self._send_json(200, stats)
            except Exception as exc:
                print(f"[ERR] 文档索引重建失败: {exc}", flush=True)
                self._send_json(500, {"ok": False, "message": "文档索引重建失败，请查看控制台日志"})
            return

        if path == "/api/ocr":
            if not self._guard_mutating("ocr"):
                return
            raw = self._read_body(15 * 1024 * 1024)
            if raw is None:
                return
            try:
                res = run_ocr_bytes(raw)
                self._send_json(200, res)
            except OcrBusyError as exc:
                self._send_json(429, {"ok": False, "message": str(exc)})
            except RuntimeError as exc:
                self._send_json(501, {"ok": False, "message": str(exc)})
            except TimeoutError as exc:
                self._send_json(504, {"ok": False, "message": str(exc)})
            except Exception as exc:
                print(f"[ERR] OCR 识别失败: {exc}", flush=True)
                self._send_json(400, {"ok": False, "message": "OCR 识别失败，请确认图片格式有效"})
            return

        if path == "/api/media":
            if not self._guard_mutating("media"):
                return
            if not is_ffmpeg_available():
                self._drain_unread()
                self._send_json(501, {"ok": False, "message": "未检测到本机 ffmpeg。请安装 FFmpeg 并加入系统 PATH"}, close_conn=True)
                return
            length = self._parse_content_length(MAX_UPLOAD_BYTES)
            if length is None:
                return
            if length <= 0:
                self._send_json(400, {"ok": False, "message": "媒体文件为空"})
                return
            qs = parse_qs(urlsplit(self.path).query)
            op = (qs.get("op", [""])[0]).strip().lower()
            params = {k: (v[0] if v else "") for k, v in qs.items() if k != "op"}
            orig_name = sanitize_filename(self.headers.get("X-Filename", "media.mp4"))
            ext = Path(orig_name).suffix.lower()
            if not re.match(r"^\.[a-z0-9]{2,5}$", ext):
                ext = ".mp4"
            with tempfile.TemporaryDirectory(prefix="localbox_media_in_") as td:
                in_path = Path(td) / f"input{ext}"
                written = 0
                try:
                    with in_path.open("wb") as fh:
                        remaining = length
                        while remaining > 0:
                            chunk = self.rfile.read(min(STREAM_CHUNK_BYTES, remaining))
                            if not chunk:
                                break
                            fh.write(chunk)
                            written += len(chunk)
                            remaining -= len(chunk)
                    if written != length:
                        self._send_json(400, {"ok": False, "message": "上传中断，媒体文件不完整"})
                        return
                    with process_media_stream(in_path, orig_name, op, params) as (out_path, out_name, mime, out_size):
                        ascii_name = re.sub(r"[^0-9A-Za-z._-]", "_", out_name) or "output.bin"
                        encoded_name = urllib.parse.quote(out_name)
                        self.send_response(200)
                        self.send_header("Content-Type", mime)
                        self.send_header("Content-Disposition", f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{encoded_name}")
                        self.send_header("X-Output-Filename", encoded_name)
                        self.send_header("Content-Length", str(out_size))
                        self.end_headers()
                        try:
                            with out_path.open("rb") as out_fh:
                                shutil.copyfileobj(out_fh, self.wfile, length=STREAM_CHUNK_BYTES)
                        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                            pass
                except MediaBusyError as exc:
                    self._send_json(429, {"ok": False, "message": str(exc)})
                    return
                except RuntimeError as exc:
                    self._send_json(501, {"ok": False, "message": str(exc)})
                    return
                except TimeoutError as exc:
                    self._send_json(504, {"ok": False, "message": str(exc)})
                    return
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "message": str(exc)})
                    return
                except Exception as exc:
                    print(f"[ERR] FFmpeg 媒体处理失败: {exc}", flush=True)
                    self._send_json(500, {"ok": False, "message": "媒体处理失败，请查看终端日志"})
                    return
            return

        if path == "/api/pair/issue":
            if not self._guard_mutating("pair_issue"):
                return
            now = time.monotonic()
            code = secrets.token_urlsafe(12)
            with _PAIR_LOCK:
                expired = [k for k, exp in _PAIR_CODES.items() if exp <= now]
                for k in expired:
                    _PAIR_CODES.pop(k, None)
                while len(_PAIR_CODES) >= 16:
                    oldest = min(_PAIR_CODES, key=_PAIR_CODES.get)
                    _PAIR_CODES.pop(oldest, None)
                _PAIR_CODES[code] = now + PAIR_CODE_TTL_SEC
            self._send_json(200, {"ok": True, "code": code, "expires_in": int(PAIR_CODE_TTL_SEC)})
            return

        if path == "/api/pair/exchange":
            if not self._is_allowed_host():
                self._drain_unread()
                self._send_json(403, {"ok": False, "message": "拒绝非法 Host 请求"}, close_conn=True)
                return
            if not self._is_same_origin():
                self._drain_unread()
                self._send_json(403, {"ok": False, "message": "拒绝跨站请求 (Origin 不匹配)"}, close_conn=True)
                return
            if self.headers.get("X-LocalBox-Action") != "pair_exchange":
                self._drain_unread()
                self._send_json(403, {"ok": False, "message": "缺少合法操作请求头"}, close_conn=True)
                return
            ok_lock, lock_msg = self._check_ip_lockout()
            if not ok_lock:
                self._drain_unread()
                self._send_json(401, {"ok": False, "message": lock_msg}, close_conn=True)
                return
            raw = self._read_body(2048)
            if raw is None:
                return
            try:
                body = json.loads(raw.decode("utf-8"))
                code = str(body.get("code", "")).strip()
            except Exception:
                self._send_json(400, {"ok": False, "message": "配对请求格式错误"})
                return
            if not code:
                self._send_json(400, {"ok": False, "message": "缺少配对码"})
                return
            now = time.monotonic()
            valid = False
            with _PAIR_LOCK:
                exp = _PAIR_CODES.pop(code, None)
                if exp is not None and exp > now:
                    valid = True
            if not valid:
                msg = self._record_ip_failure()
                self._send_json(401, {"ok": False, "message": msg}, close_conn=True)
                return
            self._clear_ip_failure()
            self._send_json(200, {"ok": True, "pin": self.auth_token if self.lan_mode else ""})
            return

        if path == "/api/clips":
            if not self._guard_mutating("clip_archive"):
                return
            raw = self._read_body(MAX_ARCHIVE_BYTES)
            if raw is None:
                return
            try:
                body = json.loads(raw.decode("utf-8"))
                title = str(body.get("title", "")).strip()[:160] or "未命名网页归档"
                src_url = str(body.get("url", "")).strip()[:500]
                content = str(body.get("content", "")).strip()
                if not content:
                    self._send_json(400, {"ok": False, "message": "归档正文不能为空"})
                    return
                CLIPS_DIR.mkdir(parents=True, exist_ok=True)
                existing_cnt = sum(1 for p in CLIPS_DIR.iterdir() if p.is_file() and p.suffix.lower() == ".md")
                if existing_cnt >= MAX_ARCHIVES_COUNT:
                    self._send_json(507, {"ok": False, "message": f"离线归档已达 {MAX_ARCHIVES_COUNT} 篇上限，请先清理旧归档"})
                    return
                stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
                slug = re.sub(r'[<>:"/\\|?*\x00-\x1f%\s]+', "_", title).strip("._")[:48] or "article"
                suffix = secrets.token_hex(3)
                fname = sanitize_filename(f"{stamp}_{slug}_{suffix}.md", unquote=False)
                if not fname.lower().endswith(".md"):
                    fname = f"{stamp}_{suffix}.md"
                resolved = resolve_clip_path(fname, unquote=False)
                if not resolved:
                    self._send_json(400, {"ok": False, "message": "非法归档文件名"})
                    return
                fname, target = resolved
                saved_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
                md = f"# {title}\n\n> 来源: {src_url or '手动归档'}  \n> 归档时间: {saved_at}\n\n{content}\n"
                afd, atmp = tempfile.mkstemp(prefix=".arc_", suffix=".tmp", dir=str(CLIPS_DIR))
                try:
                    with os.fdopen(afd, "w", encoding="utf-8") as fh:
                        fh.write(md)
                    os.replace(atmp, target)
                except Exception:
                    try:
                        os.unlink(atmp)
                    except OSError:
                        pass
                    raise
                _trigger_docs_reindex_bg()
                publish_event("clips")
                self._send_json(201, {"ok": True, "name": fname, "title": title})
            except Exception as exc:
                print(f"[ERR] 网页归档失败: {exc}", flush=True)
                self._send_json(400, {"ok": False, "message": "归档失败，请重试"})
            return

        self._send_json(404, {"error": "Not found"})

    def do_DELETE(self):
        path = urlsplit(self.path).path
        if path.startswith("/api/files/"):
            if not self._guard_mutating("delete"):
                return
            resolved = resolve_share_path(path[len("/api/files/"):])
            if not resolved or not resolved[1].is_file():
                self._send_json(404, {"ok": False, "message": "文件不存在"})
                return
            name, target = resolved
            try:
                target.unlink()
            except FileNotFoundError:
                self._send_json(404, {"ok": False, "message": "文件不存在"})
                return
            except OSError:
                self._send_json(500, {"ok": False, "message": "删除失败，文件可能正被占用"})
                return
            publish_event("files")
            self._send_json(200, {"ok": True, "deleted": name})
            return
        if path == "/api/clip/history":
            if not self._guard_mutating("clip_clear"):
                return
            with _SHARE_LOCK:
                try:
                    CLIP_HISTORY_FILE.unlink()
                except FileNotFoundError:
                    pass
                except OSError:
                    self._send_json(500, {"ok": False, "message": "清空失败"})
                    return
            publish_event("clip")
            self._send_json(200, {"ok": True, "history": []})
            return
        if path.startswith("/api/clips/"):
            if not self._guard_mutating("clip_delete"):
                return
            resolved = resolve_clip_path(path[len("/api/clips/"):])
            if not resolved or not resolved[1].is_file():
                self._send_json(404, {"ok": False, "message": "归档不存在"})
                return
            name, target = resolved
            try:
                target.unlink()
            except FileNotFoundError:
                self._send_json(404, {"ok": False, "message": "归档不存在"})
                return
            except OSError:
                self._send_json(500, {"ok": False, "message": "删除失败"})
                return
            _trigger_docs_reindex_bg()
            publish_event("clips")
            self._send_json(200, {"ok": True, "deleted": name})
            return
        self._send_json(404, {"error": "Not found"})

    _last_auth_log_ts: float = 0.0
    _suppressed_auth_logs: int = 0

    def log_message(self, fmt, *args):
        msg = fmt % args
        if " 401 " in msg or " 403 " in msg:
            with _LOG_LOCK:
                now = time.monotonic()
                if now - LocalBoxHandler._last_auth_log_ts < 2.0:
                    LocalBoxHandler._suppressed_auth_logs += 1
                    return
                extra = f" (已折叠 {LocalBoxHandler._suppressed_auth_logs} 条)" if LocalBoxHandler._suppressed_auth_logs else ""
                LocalBoxHandler._suppressed_auth_logs = 0
                LocalBoxHandler._last_auth_log_ts = now
            print(f"[HTTP] {self.address_string()} - {msg}{extra}", flush=True)
            return
        if "/api/" in msg or not (" 200 " in msg or " 304 " in msg):
            print(f"[HTTP] {self.address_string()} - {msg}", flush=True)


def main():
    if sys.version_info < (3, 10):
        print(f"[错误] 需要 Python 3.10+，当前为 {sys.version.split()[0]}", flush=True)
        sys.exit(1)

    load_dotenv_local()
    parser = argparse.ArgumentParser(description="LocalBox v8.1 本地工具箱与搜索服务")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（默认仅本机 127.0.0.1）")
    parser.add_argument("--lan", action="store_true", help="开启局域网模式（监听 0.0.0.0 并对非本机设备启用 8 位随机 PIN）")
    parser.add_argument("--port", type=_valid_port, default=8080, help="监听端口 0-65535（默认 8080）")
    parser.add_argument("--open", dest="open_browser", action="store_true", help="端口就绪后自动打开本机浏览器")
    args = parser.parse_args()

    is_lan_mode = args.lan or (args.host not in {"127.0.0.1", "localhost", "::1"})
    bind_host = "0.0.0.0" if (args.lan and args.host in {"127.0.0.1", "localhost"}) else args.host
    pin = f"{secrets.randbelow(90000000) + 10000000}" if is_lan_mode else ""
    lan_ips = get_lan_ips() if is_lan_mode else []
    host_whitelist = {"127.0.0.1", "localhost", "::1", *lan_ips}
    if args.host not in {"0.0.0.0", "::"}:
        host_whitelist.add(args.host.lower())

    server = None
    last_err = None
    port_candidates = [0] if args.port == 0 else list(range(args.port, min(65536, args.port + 11)))

    for try_port in port_candidates:
        if try_port > 0 and _is_port_listening(try_port, bind_host):
            last_err = OSError(f"port {try_port} already listening")
            continue

        class ConfiguredHandler(LocalBoxHandler):
            auth_token = pin
            lan_mode = is_lan_mode
            lan_urls = []
            allowed_hosts = host_whitelist

        handler = functools.partial(ConfiguredHandler, directory=str(PUBLIC_DIR))
        try:
            server_cls = LocalBoxHTTPServer
            if ":" in bind_host:
                class LocalBoxHTTPServerV6(LocalBoxHTTPServer):
                    address_family = socket.AF_INET6
                server_cls = LocalBoxHTTPServerV6
            server = server_cls((bind_host, try_port), handler)
            bound_port = server.server_address[1]
            ConfiguredHandler.lan_urls = [f"http://{ip}:{bound_port}" for ip in lan_ips]
            break
        except OSError as exc:
            last_err = exc

    if server is None:
        print(f"[错误] 端口 {args.port} 及顺延端口均被占用，请用 --port 指定其他端口: {last_err}", flush=True)
        sys.exit(1)

    bound_port = server.server_address[1]
    computed_lan_urls = [f"http://{ip}:{bound_port}" for ip in lan_ips]
    if args.port > 0 and bound_port != args.port:
        print(f"[提示] 默认端口 {args.port} 已被占用，已自动切换至空闲端口 {bound_port}", flush=True)

    print("========================================", flush=True)
    print(" LocalBox v8.1 本地服务已启动", flush=True)
    print(f" 电脑本机访问: http://127.0.0.1:{bound_port} (本机免 PIN)", flush=True)
    if is_lan_mode:
        if computed_lan_urls:
            for u in computed_lan_urls:
                print(f" 手机同Wi-Fi:  {u}", flush=True)
        else:
            print(f" 手机同Wi-Fi:  未检测到常规局域网 IP，请用 ipconfig 查看 Wi-Fi IPv4 后访问 :{bound_port}", flush=True)
        print(f" 局域网访问口令(PIN): {pin}", flush=True)
        print(" 提示: 第 1 个地址为默认路由网卡；若连不上请在下拉列表切换 Wi-Fi 网段或放行防火墙", flush=True)
    else:
        print(" 当前为安全本机模式（仅 127.0.0.1）。如需手机同 Wi-Fi 互传/访问请运行 start-lan.bat", flush=True)
    print(" 按 Ctrl+C 停止服务", flush=True)
    print("========================================", flush=True)

    if args.open_browser:
        threading.Timer(0.4, lambda: webbrowser.open(f"http://127.0.0.1:{bound_port}")).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        _SHUTDOWN_EVENT.set()
        with _SSE_COND:
            _SSE_COND.notify_all()
        print("\n服务已停止。", flush=True)
        server.server_close()


if __name__ == "__main__":
    main()
