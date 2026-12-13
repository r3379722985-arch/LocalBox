"""
LocalBox v6.9.3 本地混合服务（零额外依赖）：
- 托管前端 PWA（禁用目录浏览）+ 提供联邦聚合搜索、本地文档 FTS5、离线 OCR、单页抓取、局域网共享剪贴板与流式文件快传 API
- 默认仅绑定 127.0.0.1；--lan 模式监听 0.0.0.0 并对非本机设备按 IP 独立启用 8 位 PIN + 读写统一指数退避防爆破，并支持可选 --tls-cert/--tls-key 启用 HTTPS
- Windows 下禁用 SO_REUSEADDR 并主动探测端口占用，确保端口冲突自动切换 100% 生效
- 共享目录采用线程锁 + 并发上传额度预留 + 同名覆盖扣除，消除配额竞态与误判
"""
import argparse
import functools
import ipaddress
import json
import math
import os
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import webbrowser
from datetime import datetime, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT_DIR = Path(__file__).resolve().parent
PUBLIC_DIR = ROOT_DIR / "public"
LAN_SHARE_DIR = ROOT_DIR / "data" / "lan_share"
CLIPBOARD_FILE = LAN_SHARE_DIR / "clipboard.txt"
MAX_CLIP_BYTES = 512 * 1024                # 512 KB
MAX_UPLOAD_BYTES = 100 * 1024 * 1024       # 100 MB
MAX_SHARE_TOTAL_BYTES = 500 * 1024 * 1024  # 共享目录总上限 500 MB
STREAM_CHUNK_BYTES = 64 * 1024             # 64 KB 流式读写块
MAX_DRAIN_BYTES = 32 * 1024 * 1024         # 错误响应前最多排空 32 MB，避免 Windows TCP RST
MAX_DRAIN_SECONDS = 3.0                    # 错误排空总时长上限（防慢速连接挂死）
TAILSCALE_CGNAT_NET = ipaddress.ip_network("100.64.0.0/10")

WINDOWS_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}

sys.path.insert(0, str(ROOT_DIR / "pipeline"))
from fetch_vendor import is_vendor_ready
from local_docs import format_doc_root, get_configured_doc_roots, rebuild_docs_index
from ocr_engine import OcrBusyError, is_ocr_available, run_ocr_bytes
from search_engine import federated_search, scrape_single_url

_RUN_LOCK = threading.Lock()
_AUTH_LOCK = threading.Lock()
_SHARE_LOCK = threading.Lock()
_LOG_LOCK = threading.Lock()
_INFLIGHT_UPLOAD_BYTES = 0
_AUTH_STATE_BY_IP: dict[str, dict] = {}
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
    probe_host = "127.0.0.1" if host in {"", "0.0.0.0", "localhost", "::", "::1"} else host
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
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


def sanitize_filename(raw_name: str) -> str:
    """清洗上传文件名，阻断路径穿越、非法字符与 Windows 保留设备名（含多后缀）"""
    name = urllib.parse.unquote(raw_name or "").strip()
    name = Path(name.replace("\\", "/")).name
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(". ")
    if not name or name in {".", "..", "clipboard.txt"} or name.endswith(".tmp"):
        name = f"file_{int(time.time())}.bin"
    stem = name.split(".", 1)[0].upper().rstrip(". ")
    if stem in WINDOWS_RESERVED_NAMES:
        name = f"file_{name}"
    return name[:120]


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


class LocalBoxHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = (os.name != "nt")
    daemon_threads = True
    tls_context: ssl.SSLContext | None = None

    def server_bind(self):
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            try:
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            except OSError:
                pass
        super().server_bind()

    def process_request_thread(self, request, client_address):
        if self.tls_context is not None:
            try:
                request.settimeout(5.0)
                request = self.tls_context.wrap_socket(request, server_side=True)
                request.settimeout(None)
            except OSError:
                self.shutdown_request(request)
                return
        super().process_request_thread(request, client_address)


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

    def _send_json(
        self,
        code: int,
        payload: dict,
        close_conn: bool = False,
        graceful_close: bool = False,
    ) -> None:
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
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, ssl.SSLError):
            return
        if graceful_close:
            self._graceful_close_unread()

    def _is_loopback_client(self) -> bool:
        try:
            return ipaddress.ip_address(self.client_address[0]).is_loopback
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
                return (
                    ip_obj.is_private
                    or ip_obj.is_loopback
                    or (ip_obj.version == 4 and ip_obj in TAILSCALE_CGNAT_NET)
                )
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
                wait_s = max(1, math.ceil(rec["locked_until"] - now))
                return False, f"输错次数过多，请等待 {wait_s} 秒后再试"
            if secrets.compare_digest(provided, self.auth_token):
                rec["failed"] = 0
                rec["locked_until"] = 0.0
                return True, ""
            rec["failed"] += 1
            delay = min(30.0, 2.0 * (2 ** min(rec["failed"] - 1, 4)))
            rec["locked_until"] = now + delay
            return False, f"局域网访问口令 (PIN) 错误，请 {max(1, math.ceil(delay))} 秒后重试"

    def _drain_bytes(
        self,
        count: int,
        max_drain: int = MAX_DRAIN_BYTES,
        max_seconds: float = MAX_DRAIN_SECONDS,
    ) -> bool:
        """总时长受限地排空适量未读请求体，既防止内核发 TCP RST，又防慢速连接挂死线程"""
        if count <= 0:
            return True
        if count > max_drain:
            return False
        old_to = None
        deadline = time.monotonic() + max_seconds
        try:
            old_to = self.connection.gettimeout()
        except OSError:
            pass
        rem = count
        try:
            while rem > 0:
                left = deadline - time.monotonic()
                if left <= 0:
                    return False
                try:
                    self.connection.settimeout(min(1.0, left))
                except OSError:
                    pass
                chunk = self.rfile.read(min(STREAM_CHUNK_BYTES, rem))
                if not chunk:
                    return False
                rem -= len(chunk)
            return True
        except OSError:
            return False
        finally:
            try:
                self.connection.settimeout(old_to)
            except OSError:
                pass

    def _graceful_close_unread(self, max_bytes: int = 2 * 1024 * 1024, max_seconds: float = 0.3) -> None:
        """RFC 9112 §9.6 优雅关闭：对超出排空上限的超大请求先发 FIN 再短暂排空，尽量让客户端收到 413 JSON"""
        try:
            self.connection.shutdown(socket.SHUT_WR)
        except OSError:
            pass
        old_to = None
        deadline = time.monotonic() + max_seconds
        try:
            old_to = self.connection.gettimeout()
            rem = max_bytes
            while rem > 0:
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                self.connection.settimeout(min(0.1, left))
                data = self.connection.recv(min(STREAM_CHUNK_BYTES, rem))
                if not data:
                    break
                rem -= len(data)
        except OSError:
            pass
        finally:
            try:
                self.connection.settimeout(old_to)
            except OSError:
                pass

    def _drain_unread(self, max_drain: int = MAX_DRAIN_BYTES) -> bool:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return True
        return self._drain_bytes(length, max_drain=max_drain)

    def _guard_mutating(self, expected_action: str) -> bool:
        if not self._is_allowed_host():
            drained = self._drain_unread()
            self._send_json(403, {"ok": False, "message": "拒绝非法 Host 请求"}, close_conn=True, graceful_close=(not drained))
            return False
        if not self._is_same_origin():
            drained = self._drain_unread()
            self._send_json(403, {"ok": False, "message": "拒绝跨站请求 (Origin 不匹配)"}, close_conn=True, graceful_close=(not drained))
            return False
        if self.headers.get("X-LocalBox-Action") != expected_action:
            drained = self._drain_unread()
            self._send_json(403, {"ok": False, "message": "缺少合法操作请求头"}, close_conn=True, graceful_close=(not drained))
            return False
        tok_ok, tok_msg = self._verify_token_with_backoff()
        if not tok_ok:
            drained = self._drain_unread()
            self._send_json(401, {"ok": False, "message": tok_msg}, close_conn=True, graceful_close=(not drained))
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
        if length < 0:
            self._send_json(400, {"ok": False, "message": "无效的 Content-Length"}, close_conn=True)
            return None
        if length > max_bytes:
            drained = self._drain_bytes(length)
            self._send_json(
                413,
                {"ok": False, "message": f"请求体超出大小上限 ({_fmt_bytes(max_bytes)})"},
                close_conn=True,
                graceful_close=(not drained),
            )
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
                "version": "6.9.3",
                "lan_mode": self.lan_mode,
                "auth_required": needs_pin,
                "searxng_configured": bool(os.getenv("SEARXNG_URL", "").strip()),
                "ocr_available": is_ocr_available(),
                "vendor_ready": is_vendor_ready(PUBLIC_DIR / "vendor"),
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
            res = federated_search(q, engines)
            status_code = 202 if res.get("indexing") else 200
            self._send_json(status_code, res)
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
            self._send_json(200, {"text": text, "updated_at": mtime})
            return

        if path == "/api/files":
            if not self._guard_private_get():
                return
            LAN_SHARE_DIR.mkdir(parents=True, exist_ok=True)
            items = []
            for p in LAN_SHARE_DIR.iterdir():
                if not p.is_file() or p.name == "clipboard.txt" or p.name.endswith(".tmp"):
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
                self._send_json(200, {"ok": True, "length": len(text)})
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
                drained = self._drain_bytes(length)
                self._send_json(400, {"ok": False, "message": "非法文件名"}, close_conn=True, graceful_close=(not drained))
                return
            fname, target = resolved

            # 线程安全配额核算：排除将被替换的同名旧文件体积，并计入并发在途上传预留额度
            reserved = False
            quota_exceeded = False
            with _SHARE_LOCK:
                used_bytes = 0
                for p in LAN_SHARE_DIR.iterdir():
                    if not p.is_file() or p.name == "clipboard.txt" or p.name.endswith(".tmp"):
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
                drained = self._drain_bytes(length)
                self._send_json(
                    507,
                    {"ok": False, "message": f"共享目录已达 {_fmt_bytes(MAX_SHARE_TOTAL_BYTES)} 总配额，请先删除旧文件"},
                    close_conn=True,
                    graceful_close=(not drained),
                )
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
                drained = self._drain_bytes(length - written)
                print(f"[ERR] 文件上传落盘失败 ({fname}): {exc}", flush=True)
                self._send_json(
                    400,
                    {"ok": False, "message": "上传失败：文件无法保存，请更换文件名或重试"},
                    close_conn=True,
                    graceful_close=(not drained),
                )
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
    parser = argparse.ArgumentParser(description="LocalBox v6.9.3 本地工具箱与搜索服务")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（默认仅本机 127.0.0.1）")
    parser.add_argument("--lan", action="store_true", help="开启局域网模式（监听 0.0.0.0 并对非本机设备启用 8 位随机 PIN）")
    parser.add_argument("--port", type=_valid_port, default=8080, help="监听端口 0-65535（默认 8080）")
    parser.add_argument("--tls-cert", default="", help="可选 HTTPS 证书文件路径（需与 --tls-key 同时提供）")
    parser.add_argument("--tls-key", default="", help="可选 HTTPS 私钥文件路径（需与 --tls-cert 同时提供）")
    parser.add_argument("--open", dest="open_browser", action="store_true", help="端口就绪后自动打开本机浏览器")
    args = parser.parse_args()

    tls_ctx: ssl.SSLContext | None = None
    if bool(args.tls_cert) ^ bool(args.tls_key):
        parser.error("启用 HTTPS 需同时提供 --tls-cert 与 --tls-key")
    if args.tls_cert and args.tls_key:
        cert_p = Path(args.tls_cert).expanduser()
        key_p = Path(args.tls_key).expanduser()
        if not cert_p.is_file() or not key_p.is_file():
            parser.error("指定的 --tls-cert 或 --tls-key 文件不存在")
        try:
            tls_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            if hasattr(ssl, "TLSVersion"):
                tls_ctx.minimum_version = ssl.TLSVersion.TLSv1_2
            tls_ctx.load_cert_chain(certfile=str(cert_p), keyfile=str(key_p))
        except Exception as exc:
            parser.error(f"加载 TLS 证书/私钥失败: {exc}")

    scheme = "https" if tls_ctx is not None else "http"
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
            server = LocalBoxHTTPServer((bind_host, try_port), handler)
            server.tls_context = tls_ctx
            bound_port = server.server_address[1]
            ConfiguredHandler.lan_urls = [f"{scheme}://{ip}:{bound_port}" for ip in lan_ips]
            break
        except OSError as exc:
            if server is not None:
                server.server_close()
                server = None
            last_err = exc

    if server is None:
        print(f"[错误] 端口 {args.port} 及顺延端口均被占用，请用 --port 指定其他端口: {last_err}", flush=True)
        sys.exit(1)

    bound_port = server.server_address[1]
    computed_lan_urls = [f"{scheme}://{ip}:{bound_port}" for ip in lan_ips]
    if args.port > 0 and bound_port != args.port:
        print(f"[提示] 默认端口 {args.port} 已被占用，已自动切换至空闲端口 {bound_port}", flush=True)

    print("========================================", flush=True)
    print(" LocalBox v6.9.3 本地服务已启动", flush=True)
    print(f" 电脑本机访问: {scheme}://127.0.0.1:{bound_port} (本机免 PIN)", flush=True)
    if is_lan_mode:
        if computed_lan_urls:
            for u in computed_lan_urls:
                print(f" 手机同Wi-Fi:  {u}", flush=True)
        else:
            print(f" 手机同Wi-Fi:  未检测到常规局域网 IP，请用 ipconfig 查看 Wi-Fi IPv4 后访问 :{bound_port}", flush=True)
        print(f" 局域网访问口令(PIN): {pin}", flush=True)
        print(" 提示: 第 1 个地址为默认路由网卡；若连不上请在下拉列表切换 Wi-Fi 网段或放行防火墙", flush=True)
        if tls_ctx is not None:
            print(" 安全模式: 已启用 HTTPS/TLS 加密传输", flush=True)
        else:
            print(" 安全提示: 局域网模式为明文 HTTP，仅建议在可信家庭 Wi-Fi 使用；不可信网络请用 Tailscale/WireGuard 或 --tls-cert/--tls-key", flush=True)
    else:
        print(" 当前为安全本机模式（仅 127.0.0.1）。如需手机同 Wi-Fi 互传/访问请运行 start-lan.bat", flush=True)
    print(" 按 Ctrl+C 停止服务", flush=True)
    print("========================================", flush=True)

    if args.open_browser:
        threading.Timer(0.4, lambda: webbrowser.open(f"{scheme}://127.0.0.1:{bound_port}")).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n服务已停止。", flush=True)
        server.server_close()


if __name__ == "__main__":
    main()
