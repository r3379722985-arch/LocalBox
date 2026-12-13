"""
LocalBox v6.9.3 本地离线 OCR 引擎（按需惰性加载 RapidOCR）：
- 平时零内存占用、不强制安装，未安装时按操作系统返回准确安装命令
- 使用 daemon 线程 + 带超时自愈的任务槽：并发请求快速拒绝（429），若极端异常卡死超过最大占限（90s）自动释放槽位防永久锁死
"""
import importlib.util
import os
import threading
import time

_STATE_LOCK = threading.Lock()
_ACTIVE_TOKEN: object | None = None
_ACTIVE_SINCE: float = 0.0
_OCR_INSTANCE = None
DEFAULT_OCR_TIMEOUT_SEC = 45.0
MAX_STUCK_SLOT_SEC = 90.0


class OcrBusyError(Exception):
    """当前已有 OCR 识别任务正在执行，拒绝排队堆积"""


def is_ocr_available() -> bool:
    return importlib.util.find_spec("rapidocr_onnxruntime") is not None


def _install_hint() -> str:
    if os.name == "nt":
        return ".venv\\Scripts\\python.exe -m pip install -r requirements-ocr.txt"
    return ".venv/bin/python -m pip install -r requirements-ocr.txt"


def _get_engine():
    global _OCR_INSTANCE
    if _OCR_INSTANCE is not None:
        return _OCR_INSTANCE
    try:
        from rapidocr_onnxruntime import RapidOCR
    except ImportError as exc:
        raise RuntimeError(
            f"未安装本地 OCR 引擎。请在项目目录执行: {_install_hint()}"
        ) from exc
    _OCR_INSTANCE = RapidOCR()
    return _OCR_INSTANCE


def run_ocr_bytes(image_bytes: bytes, timeout_sec: float = DEFAULT_OCR_TIMEOUT_SEC) -> dict:
    global _ACTIVE_TOKEN, _ACTIVE_SINCE
    if not image_bytes:
        raise ValueError("图片数据为空")
    if not is_ocr_available():
        raise RuntimeError(f"未安装本地 OCR 引擎。请在项目目录执行: {_install_hint()}")

    my_token = object()
    now = time.monotonic()
    with _STATE_LOCK:
        if _ACTIVE_TOKEN is not None and (now - _ACTIVE_SINCE) < MAX_STUCK_SLOT_SEC:
            raise OcrBusyError("上一张图片仍在 OCR 识别中，请稍候再试")
        _ACTIVE_TOKEN = my_token
        _ACTIVE_SINCE = now

    done_evt = threading.Event()
    holder: dict = {"res": None, "err": None}

    def _worker() -> None:
        global _ACTIVE_TOKEN, _ACTIVE_SINCE
        t0 = time.perf_counter()
        try:
            engine = _get_engine()
            result, _ = engine(image_bytes)
            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            lines: list[dict] = []
            if result:
                for row in result:
                    if len(row) >= 3:
                        lines.append({
                            "text": str(row[1]),
                            "score": round(float(row[2]), 3),
                        })
            holder["res"] = {
                "ok": True,
                "text": "\n".join(item["text"] for item in lines),
                "line_count": len(lines),
                "lines": lines,
                "elapsed_ms": elapsed_ms,
            }
        except Exception as exc:
            holder["err"] = exc
        finally:
            with _STATE_LOCK:
                if _ACTIVE_TOKEN is my_token:
                    _ACTIVE_TOKEN = None
                    _ACTIVE_SINCE = 0.0
            done_evt.set()

    t = threading.Thread(target=_worker, name="localbox-ocr", daemon=True)
    try:
        t.start()
    except Exception:
        with _STATE_LOCK:
            if _ACTIVE_TOKEN is my_token:
                _ACTIVE_TOKEN = None
                _ACTIVE_SINCE = 0.0
        raise

    if not done_evt.wait(timeout=timeout_sec):
        raise TimeoutError(f"OCR 识别超过 {int(timeout_sec)} 秒超时（首次加载模型或图片过大），请稍后重试")

    if holder["err"] is not None:
        raise holder["err"]
    return holder["res"]
