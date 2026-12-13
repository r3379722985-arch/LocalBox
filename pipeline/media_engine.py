"""
LocalBox v8.1 惰性本机 FFmpeg 媒体工坊（纯 Python 标准库）：
- 启动零开销：自动探测系统 PATH 中的 ffmpeg（或 .env 的 FFMPEG_BIN）
- 安全隔离：全 argv 参数列表调用（禁止 shell=True）、时间与数值边界严格校验、临时目录隔离
- 流式零膨胀：支持临时文件流式返回，避免 100MB 媒体结果在内存中重复拷贝
- 防雪崩：非阻塞任务槽（并发返回 429）、120s 超时强制 kill 子进程防僵尸进程
"""
from contextlib import contextmanager
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

_STATE_LOCK = threading.Lock()
_ACTIVE_TOKEN: object | None = None
_ACTIVE_SINCE: float = 0.0
DEFAULT_MEDIA_TIMEOUT_SEC = 120.0
MAX_STUCK_SLOT_SEC = 150.0
MAX_OUTPUT_BYTES = 100 * 1024 * 1024

ALLOWED_OPS = {"trim", "audio", "gif", "compress"}
ALLOWED_AUDIO_FMTS = {"mp3", "wav", "m4a"}
_TIME_RE = re.compile(r"^\d+(?::\d{1,2}){0,2}(?:\.\d{1,3})?$")
_MIME_BY_EXT = {
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".mkv": "video/x-matroska",
    ".webm": "video/webm",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".m4a": "audio/mp4",
    ".gif": "image/gif",
}


class MediaBusyError(Exception):
    """当前已有音视频任务正在处理，拒绝排队堆积"""


def get_ffmpeg_path() -> str | None:
    custom = os.getenv("FFMPEG_BIN", "").strip()
    if custom and Path(custom).is_file():
        return custom
    return shutil.which("ffmpeg")


def is_ffmpeg_available() -> bool:
    return get_ffmpeg_path() is not None


def _parse_time_seconds(val: str) -> float:
    parts = val.split(":")
    total = 0.0
    for part in parts:
        total = total * 60.0 + float(part)
    return total


def _validate_time(val: str, label: str) -> str:
    s = (val or "").strip()
    if not s:
        return ""
    if not _TIME_RE.match(s) or len(s) > 16:
        raise ValueError(f"{label} 时间格式无效（示例：00:00:05 或 12.5）")
    return s


def _validate_int(val, default: int, lo: int, hi: int, label: str) -> int:
    if val is None or str(val).strip() == "":
        return default
    try:
        n = int(val)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} 必须是整数") from exc
    if not (lo <= n <= hi):
        raise ValueError(f"{label} 需在 {lo}~{hi} 之间")
    return n


_WINDOWS_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def build_ffmpeg_command(
    ffmpeg_bin: str,
    op: str,
    in_path: Path,
    out_dir: Path,
    stem: str,
    params: dict,
) -> tuple[list[str], Path, str, str]:
    """根据操作类型构造安全 argv 列表，返回 (cmd, out_path, out_name, mime)"""
    op_clean = (op or "").strip().lower()
    if op_clean not in ALLOWED_OPS:
        raise ValueError(f"不支持的媒体操作: {op_clean}")

    safe_stem = re.sub(r"[^0-9A-Za-z._\u4e00-\u9fff-]", "_", stem).strip("._")[:60] or "media"
    if safe_stem.split(".", 1)[0].upper().rstrip(". ") in _WINDOWS_RESERVED_NAMES:
        safe_stem = f"media_{safe_stem}"
    start = _validate_time(str(params.get("start", "")), "起始时间")
    end = _validate_time(str(params.get("end", "")), "结束时间")
    if start and end and op_clean != "gif":
        if _parse_time_seconds(end) <= _parse_time_seconds(start):
            raise ValueError("结束时间必须大于起始时间")

    # 将 -ss 与 -to 同时放在 -i 之前：既保持快速定位，又按原视频时间轴精确截断
    base_in: list[str] = [ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error"]
    if start:
        base_in.extend(["-ss", start])
    if end and op_clean != "gif":
        base_in.extend(["-to", end])
    base_in.extend(["-i", str(in_path)])

    if op_clean == "trim":
        ext = in_path.suffix.lower()
        if ext not in {".mp4", ".mkv", ".mov", ".webm", ".mp3", ".m4a", ".wav"}:
            ext = ".mp4"
        out_name = f"{safe_stem}_trim{ext}"
        out_path = out_dir / out_name
        cmd = base_in + ["-c", "copy"]
        if ext in {".mp4", ".mov", ".m4a"}:
            cmd.extend(["-movflags", "+faststart"])
        cmd.append(str(out_path))
        return cmd, out_path, out_name, _MIME_BY_EXT.get(ext, "video/mp4")

    if op_clean == "audio":
        afmt = (str(params.get("fmt") or "mp3")).strip().lower()
        if afmt not in ALLOWED_AUDIO_FMTS:
            raise ValueError("音频格式仅支持 mp3 / wav / m4a")
        out_name = f"{safe_stem}.{afmt}"
        out_path = out_dir / out_name
        if afmt == "mp3":
            extra = ["-vn", "-c:a", "libmp3lame", "-q:a", "2"]
        elif afmt == "wav":
            extra = ["-vn", "-c:a", "pcm_s16le"]
        else:
            extra = ["-vn", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"]
        return base_in + extra + [str(out_path)], out_path, out_name, _MIME_BY_EXT[f".{afmt}"]

    if op_clean == "gif":
        fps = _validate_int(params.get("fps"), 12, 5, 25, "帧率")
        width = _validate_int(params.get("width"), 480, 120, 1280, "宽度")
        dur = _validate_int(params.get("duration"), 10, 1, 30, "时长(秒)")
        out_name = f"{safe_stem}.gif"
        out_path = out_dir / out_name
        vf = f"fps={fps},scale={width}:-1:flags=lanczos,split[s0][s1];[s0]palettegen[p];[s1][p]paletteuse"
        cmd = [ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error"]
        if start:
            cmd.extend(["-ss", start])
        cmd.extend(["-t", str(dur), "-i", str(in_path), "-vf", vf, "-loop", "0", str(out_path)])
        return cmd, out_path, out_name, "image/gif"

    # op == "compress" — 强制宽高偶数 + yuv420p，兼容全平台播放器与微信
    crf = _validate_int(params.get("crf"), 28, 18, 36, "压缩等级(CRF)")
    max_w = _validate_int(params.get("width"), 0, 0, 1920, "最大宽度")
    out_name = f"{safe_stem}_compressed.mp4"
    out_path = out_dir / out_name
    vf = f"scale='trunc(min({max_w},iw)/2)*2':-2" if max_w > 0 else "scale=trunc(iw/2)*2:trunc(ih/2)*2"
    extra = [
        "-vf", vf,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf),
        "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k",
        "-movflags", "+faststart",
    ]
    return base_in + extra + [str(out_path)], out_path, out_name, "video/mp4"


@contextmanager
def process_media_stream(
    input_path: Path,
    orig_filename: str,
    op: str,
    params: dict | None = None,
    timeout_sec: float = DEFAULT_MEDIA_TIMEOUT_SEC,
):
    """流式上下文管理器：产出 (out_path, out_name, mime, file_size)，退出自动清理临时目录并释放槽位"""
    global _ACTIVE_TOKEN, _ACTIVE_SINCE
    ffmpeg_bin = get_ffmpeg_path()
    if not ffmpeg_bin:
        raise RuntimeError("未检测到本机 ffmpeg。请安装 FFmpeg 并加入系统 PATH（或在 .env 设置 FFMPEG_BIN）")
    if not input_path.is_file():
        raise ValueError("待处理的媒体文件不存在")

    my_token = object()
    now = time.monotonic()
    with _STATE_LOCK:
        if _ACTIVE_TOKEN is not None and (now - _ACTIVE_SINCE) < MAX_STUCK_SLOT_SEC:
            raise MediaBusyError("上一项音视频任务仍在处理中，请稍候再试")
        _ACTIVE_TOKEN = my_token
        _ACTIVE_SINCE = now

    try:
        stem = Path(orig_filename or "media").stem
        with tempfile.TemporaryDirectory(prefix="localbox_media_") as td:
            out_dir = Path(td)
            cmd, out_path, out_name, mime = build_ffmpeg_command(
                ffmpeg_bin, op, input_path, out_dir, stem, params or {}
            )
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            try:
                _, err_bytes = proc.communicate(timeout=timeout_sec)
            except subprocess.TimeoutExpired as exc:
                proc.kill()
                proc.communicate()
                raise TimeoutError(f"媒体处理超过 {int(timeout_sec)} 秒超时，请缩短片段或降低分辨率") from exc

            if proc.returncode != 0 or not out_path.is_file():
                err_txt = (err_bytes or b"").decode("utf-8", errors="replace").strip()[-240:]
                raise ValueError(f"FFmpeg 处理失败: {err_txt or f'退出码 {proc.returncode}'}")

            size = out_path.stat().st_size
            if size <= 0:
                raise ValueError("输出文件为空，请检查起止时间是否超出视频总时长")
            if size > MAX_OUTPUT_BYTES:
                raise ValueError("输出文件超过 100MB 上限，请调高压缩等级或缩短时长")

            yield out_path, out_name, mime, size
    finally:
        with _STATE_LOCK:
            if _ACTIVE_TOKEN is my_token:
                _ACTIVE_TOKEN = None
                _ACTIVE_SINCE = 0.0


def process_media_file(
    input_path: Path,
    orig_filename: str,
    op: str,
    params: dict | None = None,
    timeout_sec: float = DEFAULT_MEDIA_TIMEOUT_SEC,
) -> tuple[bytes, str, str]:
    with process_media_stream(input_path, orig_filename, op, params, timeout_sec) as (out_path, out_name, mime, _):
        return out_path.read_bytes(), out_name, mime
