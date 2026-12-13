"""LocalBox v6.9.3 环境与配置自检工具"""
import importlib
import sqlite3
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_vendor import ASSETS as VENDOR_ASSETS, is_vendor_file_valid


def check():
    print("=== LocalBox v6.9.3 环境体检 ===")
    py_ver = sys.version.split()[0]
    ver_ok = sys.version_info >= (3, 10)
    print(f"  [{'OK' if ver_ok else 'ERR'}] Python {py_ver} (要求 3.10+)")

    for pkg in ("httpx", "feedparser", "yaml"):
        try:
            importlib.import_module(pkg)
            print(f"  [OK] 核心依赖 {pkg}")
        except Exception as exc:
            print(f"  [ERR] 核心依赖 {pkg} 不可用: {exc}")

    try:
        importlib.import_module("playwright")
        print("  [OK] 可选依赖 playwright (L3 登录源可用)")
    except Exception:
        print("  [OPT] 可选依赖 playwright 未安装 (仅 L3 登录源需要)")

    try:
        importlib.import_module("rapidocr_onnxruntime")
        print("  [OK] 可选依赖 rapidocr-onnxruntime (本地离线 OCR 可用)")
    except Exception:
        print("  [OPT] 可选依赖 rapidocr-onnxruntime 未安装 (本地 OCR 可按需安装)")

    cfg_path = ROOT_DIR / "config" / "sources.yaml"
    try:
        import yaml
    except ImportError as exc:
        print(f"  [ERR] 缺少依赖 PyYAML，无法读取 sources.yaml: {exc}")
    else:
        try:
            cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
            srcs = cfg.get("sources", [])
            print(f"  [OK] sources.yaml 解析正常，已配置 {len(srcs)} 个信息源")
        except Exception as exc:
            print(f"  [ERR] sources.yaml 格式错误: {exc}")

    db_path = ROOT_DIR / "data" / "intel.db"
    if db_path.exists():
        try:
            conn = sqlite3.connect(db_path)
            cnt = conn.execute("SELECT COUNT(*) FROM items").fetchone()[0]
            conn.close()
            print(f"  [OK] SQLite 数据库完整，当前库存 {cnt} 条")
        except Exception as exc:
            print(f"  [ERR] SQLite 异常: {exc}")
    else:
        print("  [INFO] 尚未生成 data/intel.db（首次运行 pipeline/run.py 后自动创建）")

    for vf in VENDOR_ASSETS:
        rel_vf = f"public/vendor/{vf}"
        target = ROOT_DIR / rel_vf
        if is_vendor_file_valid(vf):
            print(f"  [OK] 离线前端包 {rel_vf} (完整性校验通过)")
        elif target.is_file():
            print(f"  [WARN] 离线前端包 {rel_vf} 疑似损坏或截断，请重新运行 python pipeline/fetch_vendor.py")
        else:
            print(f"  [OPT] 离线前端包 {rel_vf} (未下载时按需走 CDN，可运行 python pipeline/fetch_vendor.py)")

    for req_file in ("server.py", "pipeline/search_engine.py", "public/index.html", "public/app.js", "public/sw.js"):
        ok = (ROOT_DIR / req_file).is_file()
        print(f"  [{'OK' if ok else 'MISS'}] 关键文件 {req_file}")


if __name__ == "__main__":
    check()
