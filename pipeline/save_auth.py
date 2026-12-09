"""
交互式登录态保存脚本（用于 L3 强反爬/需登录网站）：
用法: python pipeline/save_auth.py <目标网址> <输出会话路径>
示例: python pipeline/save_auth.py https://example.com/login data/auth/example.json
"""
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent


def main():
    if len(sys.argv) < 3:
        print("用法: python pipeline/save_auth.py <目标网址> <输出会话路径>")
        print("示例: python pipeline/save_auth.py https://example.com/login data/auth/example.json")
        sys.exit(1)

    target_url = sys.argv[1].strip()
    out_path = Path(sys.argv[2].strip())
    if not out_path.is_absolute():
        out_path = ROOT_DIR / out_path
    out_path.parent.mkdir(parents=True, exist_ok=True)

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("[错误] 未安装 Playwright，请先运行:")
        print("  pip install -r requirements-l3.txt && playwright install chromium")
        sys.exit(1)

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=False,
            args=["--disable-blink-features=AutomationControlled"],
        )
        context = browser.new_context(viewport={"width": 1366, "height": 900}, locale="zh-CN")
        page = context.new_page()
        page.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
        )
        page.goto(target_url, wait_until="domcontentloaded")
        print(f"\n[1] 已打开: {target_url}")
        print("[2] 请在弹出的浏览器窗口中手动完成登录（含扫码/验证码）。")
        input("[3] 登录成功且能看到内容后，回到这里按【回车】保存会话...")

        context.storage_state(path=str(out_path))
        print(f"[OK] 登录态已保存到: {out_path}")
        browser.close()


if __name__ == "__main__":
    main()
