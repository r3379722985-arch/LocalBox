"""
LocalBox v6.9.3 离线前端依赖下载器（纯标准库）：
首次联网执行一次，即可将 pdf-lib.min.js 与 jsQR.js 下载到 public/vendor/，实现完全断网使用 PDF 工具与二维码识别。
用法: python pipeline/fetch_vendor.py
"""
import hashlib
import os
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
VENDOR_DIR = ROOT_DIR / "public" / "vendor"
UA = "LocalBox-Vendor/6.9.3 (+https://github.com)"
MAX_VENDOR_BYTES = 10 * 1024 * 1024

ASSETS = {
    "pdf-lib.min.js": {
        "min_bytes": 100_000,
        "marker": b"PDFDocument",
        "urls": [
            "https://cdn.jsdelivr.net/npm/pdf-lib@1.17.1/dist/pdf-lib.min.js",
            "https://unpkg.com/pdf-lib@1.17.1/dist/pdf-lib.min.js",
        ],
    },
    "jsQR.js": {
        "min_bytes": 20_000,
        "marker": b"jsQR",
        "urls": [
            "https://cdn.jsdelivr.net/npm/jsqr@1.4.0/dist/jsQR.js",
            "https://unpkg.com/jsqr@1.4.0/dist/jsQR.js",
        ],
    },
}

_VENDOR_CACHE_LOCK = threading.Lock()
_VENDOR_VALIDATION_CACHE: dict[str, tuple[int, int, bool]] = {}


def _is_valid_vendor_bytes(data: bytes, min_bytes: int, marker: bytes) -> bool:
    if len(data) < min_bytes or len(data) > MAX_VENDOR_BYTES:
        return False
    head = data.lstrip()[:32].lower()
    if head.startswith((b"<!doctype", b"<html")):
        return False
    return marker in data


def is_vendor_file_valid(fname: str, vendor_dir: Path = VENDOR_DIR) -> bool:
    """校验单个离线依赖文件存在、体积达标、非 HTML 错误页且包含关键导出符号（带 stat 缓存）"""
    meta = ASSETS.get(fname)
    if not meta:
        return False
    target = vendor_dir / fname
    try:
        if not target.is_file():
            return False
        st = target.stat()
    except OSError:
        return False

    min_bytes = int(meta["min_bytes"])
    if st.st_size < min_bytes or st.st_size > MAX_VENDOR_BYTES:
        return False

    cache_key = str(target.resolve())
    with _VENDOR_CACHE_LOCK:
        cached = _VENDOR_VALIDATION_CACHE.get(cache_key)
        if cached and cached[0] == st.st_size and cached[1] == st.st_mtime_ns:
            return cached[2]

    try:
        data = target.read_bytes()
    except OSError:
        return False

    ok = _is_valid_vendor_bytes(data, min_bytes=min_bytes, marker=meta["marker"])
    with _VENDOR_CACHE_LOCK:
        if len(_VENDOR_VALIDATION_CACHE) > 64:
            _VENDOR_VALIDATION_CACHE.clear()
        _VENDOR_VALIDATION_CACHE[cache_key] = (st.st_size, st.st_mtime_ns, ok)
    return ok


def is_vendor_ready(vendor_dir: Path = VENDOR_DIR) -> bool:
    """校验全部必需离线前端依赖均已完整落盘"""
    return all(is_vendor_file_valid(fname, vendor_dir=vendor_dir) for fname in ASSETS)


def _build_vendor_opener():
    proxy = os.getenv("OUTBOUND_PROXY", "").strip()
    if proxy:
        parts = urllib.parse.urlsplit(proxy)
        if parts.scheme.lower() in {"http", "https"} and parts.hostname:
            return urllib.request.build_opener(
                urllib.request.ProxyHandler({"http": proxy, "https": proxy})
            )
    return urllib.request.build_opener()


def _atomic_write_bytes(target: Path, data: bytes) -> None:
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp_name, target)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _download_with_retry(url: str, min_bytes: int, marker: bytes, retries: int = 2) -> bytes:
    last_exc: Exception | None = None
    opener = _build_vendor_opener()
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with opener.open(req, timeout=25) as resp:
                data = resp.read(MAX_VENDOR_BYTES + 1)
            if not _is_valid_vendor_bytes(data, min_bytes=min_bytes, marker=marker):
                raise ValueError("返回内容未通过脚本完整性检查（体积异常、非 JS 或缺少关键符号）")
            return data
        except Exception as exc:
            last_exc = exc
            if attempt < retries:
                time.sleep(1.2 * (attempt + 1))
    assert last_exc is not None
    raise last_exc


def download_all() -> int:
    VENDOR_DIR.mkdir(parents=True, exist_ok=True)
    failures = 0
    for fname, meta in ASSETS.items():
        target = VENDOR_DIR / fname
        min_bytes = int(meta["min_bytes"])
        if is_vendor_file_valid(fname, vendor_dir=VENDOR_DIR):
            sha = hashlib.sha256(target.read_bytes()).hexdigest()[:16]
            print(f"[SKIP] {fname} 已存在且通过完整性校验 ({target.stat().st_size // 1024} KB, sha256:{sha}...)")
            continue
        if target.exists():
            print(f"[WARN] 检测到 {fname} 文件损坏或截断，将重新下载覆盖...")
        ok = False
        for u in meta["urls"]:
            try:
                print(f"[GET] 正在下载 {fname} <- {u}")
                data = _download_with_retry(u, min_bytes=min_bytes, marker=meta["marker"], retries=2)
                _atomic_write_bytes(target, data)
                sha = hashlib.sha256(data).hexdigest()[:16]
                print(f"[OK] 已保存到 {target} ({len(data) // 1024} KB, sha256:{sha}...)")
                ok = True
                break
            except Exception as exc:
                print(f"[WARN] 下载失败 ({u}): {exc}")
        if not ok:
            failures += 1
            print(f"[ERR] {fname} 所有源均下载失败，请检查网络或手动放入 public/vendor/{fname}")
    if failures == 0:
        print("[提示] 若已安装 PWA，请联网刷新一次页面让 Service Worker 自动同步离线缓存；")
        print("       若部署至 GitHub Pages，请一并提交并推送 public/vendor/ 目录。")
    return failures


if __name__ == "__main__":
    sys.exit(1 if download_all() > 0 else 0)
