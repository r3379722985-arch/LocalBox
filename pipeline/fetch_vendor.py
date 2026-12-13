"""
LocalBox v8.1 离线前端依赖下载器（纯标准库）：
首次联网执行一次，即可将 pdf-lib、jsQR 与 pdf.js 下载到 public/vendor/，
实现完全断网使用 PDF 合并/水印/转图片与二维码识别。
用法: python pipeline/fetch_vendor.py
"""
import hashlib
import os
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
VENDOR_DIR = ROOT_DIR / "public" / "vendor"
UA = "LocalBox-Vendor/8.1 (+https://github.com)"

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
    "pdf.min.js": {
        "min_bytes": 100_000,
        "marker": b"pdfjsLib",
        "urls": [
            "https://cdn.jsdelivr.net/npm/pdfjs-dist@3.11.174/build/pdf.min.js",
            "https://unpkg.com/pdfjs-dist@3.11.174/build/pdf.min.js",
        ],
    },
    "pdf.worker.min.js": {
        "min_bytes": 200_000,
        "marker": b"pdfjsWorker",
        "urls": [
            "https://cdn.jsdelivr.net/npm/pdfjs-dist@3.11.174/build/pdf.worker.min.js",
            "https://unpkg.com/pdfjs-dist@3.11.174/build/pdf.worker.min.js",
        ],
    },
}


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
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = resp.read(12 * 1024 * 1024)
            head = data.lstrip()[:32].lower()
            if len(data) < min_bytes or head.startswith((b"<!doctype", b"<html")) or marker not in data:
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
        if target.exists() and target.stat().st_size >= min_bytes:
            sha = hashlib.sha256(target.read_bytes()).hexdigest()[:16]
            print(f"[SKIP] {fname} 已存在 ({target.stat().st_size // 1024} KB, sha256:{sha}...)")
            continue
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
