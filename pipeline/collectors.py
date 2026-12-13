import hashlib
import html
import json
import os
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

import feedparser
import httpx

ROOT_DIR = Path(__file__).resolve().parent.parent
_L3_LOCK = threading.Lock()

TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "spm", "fbclid", "gclid", "igshid", "mc_cid", "mc_eid",
}


def normalize_url(url: str) -> str:
    """规范化 URL：移除常见追踪参数与末尾斜杠，保留业务参数"""
    raw = (url or "").strip()
    if not raw:
        return ""
    parts = urlsplit(raw)
    query_pairs = [
        (k, v) for k, v in parse_qsl(parts.query, keep_blank_values=False)
        if k.lower() not in TRACKING_PARAMS
    ]
    clean_path = parts.path.rstrip("/") or "/"
    return urlunsplit(
        (parts.scheme.lower(), parts.netloc.lower(), clean_path, urlencode(query_pairs), "")
    )


def clean_html(raw_html: str, max_len: int = 500) -> str:
    """剥离脚本、样式与 HTML 标签，并还原 HTML 实体"""
    text = re.sub(r"<script[^>]*>.*?</script>", " ", raw_html or "", flags=re.I | re.S)
    text = re.sub(r"<style[^>]*>.*?</style>", " ", text, flags=re.I | re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:max_len]


def _extract_path(obj, path: str):
    """按点路径从 JSON 对象中取值，如 'data.items'"""
    if not path:
        return obj
    cur = obj
    for part in path.split("."):
        if isinstance(cur, dict):
            cur = cur.get(part)
        elif isinstance(cur, list) and part.isdigit():
            idx = int(part)
            cur = cur[idx] if 0 <= idx < len(cur) else None
        else:
            return None
    return cur


def _request_with_retry(
    client: httpx.Client,
    method: str,
    url: str,
    retries: int = 2,
    allow_304: bool = False,
    **kwargs,
) -> httpx.Response:
    """仅对网络/超时异常以及 429/5xx 进行指数退避重试，4xx 直接失败"""
    last_exc: Exception | None = None
    for attempt in range(max(0, retries) + 1):
        try:
            resp = client.request(method, url, **kwargs)
            if allow_304 and resp.status_code == 304:
                return resp
            if resp.status_code in {429, 500, 502, 503, 504} and attempt < retries:
                time.sleep(1.5 * (attempt + 1))
                continue
            resp.raise_for_status()
            return resp
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code < 500 and exc.response.status_code != 429:
                raise
            last_exc = exc
            if attempt < retries:
                time.sleep(1.5 * (attempt + 1))
        except httpx.RequestError as exc:
            last_exc = exc
            if attempt < retries:
                time.sleep(1.5 * (attempt + 1))
    assert last_exc is not None
    raise last_exc


def _httpx_client(timeout: float, follow_redirects: bool = True) -> httpx.Client:
    proxy = os.getenv("OUTBOUND_PROXY", "").strip()
    kwargs: dict = {"timeout": timeout, "follow_redirects": follow_redirects}
    if proxy:
        kwargs["proxy"] = proxy
    return httpx.Client(**kwargs)


def fetch_l1_rss(source: dict, retries: int = 2, cache: dict | None = None) -> list[dict]:
    """L1 轻采集：支持 ETag / Last-Modified 条件请求，304 时瞬间跳过"""
    headers = {"User-Agent": "LocalBox-Intel/6.9.3 (+https://github.com)"}
    if cache:
        if cache.get("etag"):
            headers["If-None-Match"] = cache["etag"]
        if cache.get("last_modified"):
            headers["If-Modified-Since"] = cache["last_modified"]

    with _httpx_client(timeout=15.0, follow_redirects=True) as client:
        resp = _request_with_retry(
            client, "GET", source["url"], retries=retries, allow_304=True, headers=headers
        )

    if resp.status_code == 304:
        if cache is not None:
            cache["not_modified"] = True
        return []

    if cache is not None:
        cache["etag"] = resp.headers.get("etag", "")
        cache["last_modified"] = resp.headers.get("last-modified", "")

    feed = feedparser.parse(resp.text)
    max_items = int(source.get("max_items", 25))
    items: list[dict] = []
    for entry in feed.entries[:max_items]:
        url = normalize_url(entry.get("link", ""))
        title = re.sub(r"\s+", " ", html.unescape(entry.get("title") or "")).strip()
        if not url or not title:
            continue

        summary_raw = entry.get("summary") or entry.get("description") or ""
        published = (
            entry.get("published")
            or entry.get("updated")
            or datetime.now(timezone.utc).isoformat()
        )
        items.append({
            "source": source["name"],
            "category": source.get("category") or "未分类",
            "title": title[:200],
            "url": url,
            "summary": clean_html(summary_raw),
            "published_at": published,
        })
    return items


def fetch_l1_json_api(source: dict, retries: int = 2) -> list[dict]:
    """L1 扩展：通用公开 JSON API 采集器"""
    headers = {
        "User-Agent": "LocalBox-Intel/6.9.3 (+https://github.com)",
        "Accept": "application/json",
    }
    if isinstance(source.get("headers"), dict):
        headers.update({str(k): str(v) for k, v in source["headers"].items()})

    with _httpx_client(timeout=15.0, follow_redirects=True) as client:
        resp = _request_with_retry(client, "GET", source["url"], retries=retries, headers=headers)
    data = resp.json()
    raw_list = _extract_path(data, source.get("items_path", ""))
    if not isinstance(raw_list, list):
        return []

    title_f = source.get("title_field", "title")
    url_f = source.get("url_field", "url")
    summary_f = source.get("summary_field", "description")
    url_prefix = source.get("url_prefix", "")
    max_items = int(source.get("max_items", 20))
    now_iso = datetime.now(timezone.utc).isoformat()

    items: list[dict] = []
    for row in raw_list[:max_items]:
        if not isinstance(row, dict):
            continue
        title = html.unescape(str(_extract_path(row, title_f) or "")).strip()
        raw_u = str(_extract_path(row, url_f) or "").strip()
        if raw_u and url_prefix and not raw_u.startswith(("http://", "https://")):
            raw_u = url_prefix.rstrip("/") + "/" + raw_u.lstrip("/")
        url = normalize_url(raw_u)
        if not title or not url:
            continue
        summary = clean_html(str(_extract_path(row, summary_f) or ""), max_len=500)
        items.append({
            "source": source["name"],
            "category": source.get("category") or "接口情报",
            "title": title[:200],
            "url": url,
            "summary": summary,
            "published_at": now_iso,
        })
    return items


def fetch_l2_dynamic(source: dict, retries: int = 2) -> list[dict]:
    """L2 重采集降级层：有 Firecrawl Key 时走 Firecrawl，否则自动降级走免费 r.jina.ai"""
    target_url = normalize_url(source["url"])
    firecrawl_key = os.getenv("FIRECRAWL_API_KEY", "").strip()

    with _httpx_client(timeout=30.0, follow_redirects=True) as client:
        if firecrawl_key:
            resp = _request_with_retry(
                client,
                "POST",
                "https://api.firecrawl.dev/v1/scrape",
                retries=retries,
                headers={"Authorization": f"Bearer {firecrawl_key}"},
                json={"url": target_url, "formats": ["markdown"]},
            )
            data = resp.json().get("data", {})
            md_text = data.get("markdown", "")
            title = data.get("metadata", {}).get("title") or source["name"]
        else:
            resp = _request_with_retry(
                client,
                "GET",
                f"https://r.jina.ai/{target_url}",
                retries=retries,
                headers={"Accept": "text/plain"},
            )
            md_text = resp.text
            title = source["name"]

    clean_md = re.sub(r"\s+", " ", html.unescape(md_text)).strip()[:700]
    return [{
        "source": source["name"],
        "category": source.get("category") or "定向监控",
        "title": html.unescape(title).strip()[:200],
        "url": target_url,
        "summary": clean_md,
        "published_at": datetime.now(timezone.utc).isoformat(),
    }]


def fetch_diff_monitor(source: dict, retries: int = 2, cache: dict | None = None) -> list[dict]:
    """网页变动盯盘：仅当页面提取正文哈希相对上次发生变化时，才产出一条变动简报"""
    target_url = normalize_url(source["url"])
    headers = {"User-Agent": "LocalBox-Intel/6.9.3 (+https://github.com)"}
    with _httpx_client(timeout=20.0, follow_redirects=True) as client:
        resp = _request_with_retry(client, "GET", target_url, retries=retries, headers=headers)

    raw_html = resp.text
    title_match = re.search(r"<title[^>]*>(.*?)</title>", raw_html, flags=re.I | re.S)
    page_title = clean_html(title_match.group(1), 160) if title_match else source["name"]

    pattern = source.get("regex_extract")
    if pattern:
        try:
            m = re.search(pattern, raw_html, flags=re.I | re.S)
        except re.error as exc:
            raise ValueError(f"diff 源正则 regex_extract 语法错误: {exc}") from exc
        extracted = clean_html(m.group(0) if m else "", max_len=1500)
    else:
        extracted = clean_html(raw_html, max_len=1500)

    new_hash = hashlib.sha256(extracted.encode("utf-8")).hexdigest()
    prev_hash = (cache or {}).get("content_hash", "")
    if cache is not None:
        cache["content_hash"] = new_hash

    if prev_hash and prev_hash == new_hash:
        if cache is not None:
            cache["not_modified"] = True
        return []

    now_iso = datetime.now(timezone.utc).isoformat()
    stamp = now_iso[:16].replace("T", " ")
    # 每次变动附带哈希短锚点以绕过静态 URL 去重，确保真正变动能入库
    diff_url = f"{target_url}#diff-{new_hash[:8]}"
    label = "页面内容发生更新" if prev_hash else "首次建立盯盘基线"
    return [{
        "source": source["name"],
        "category": source.get("category") or "变动监控",
        "title": f"[{label}] {page_title} ({stamp} #{new_hash[:6]})",
        "url": diff_url,
        "summary": extracted[:500],
        "published_at": now_iso,
    }]


def _resolve_path(path_str: str) -> Path:
    p = Path(path_str)
    return p if p.is_absolute() else (ROOT_DIR / p)


def _normalize_cookies_for_playwright(raw_cookies: list[dict], target_url: str) -> list[dict]:
    """兼容浏览器扩展（如 Cookie-Editor）导出的 JSON Cookie 字段"""
    same_site_map = {
        "strict": "Strict",
        "lax": "Lax",
        "none": "None",
        "no_restriction": "None",
        "unspecified": "Lax",
    }
    normalized = []
    for c in raw_cookies:
        name = str(c.get("name", "")).strip()
        value = str(c.get("value", ""))
        if not name:
            continue

        item: dict = {"name": name, "value": value}
        domain = c.get("domain")
        path = c.get("path") or "/"
        if domain:
            item["domain"] = domain
            item["path"] = path
        else:
            item["url"] = target_url

        exp = c.get("expires") or c.get("expirationDate")
        if exp is not None:
            try:
                exp_val = float(exp)
                if exp_val > 0:
                    item["expires"] = exp_val
            except (TypeError, ValueError):
                pass

        if "httpOnly" in c:
            item["httpOnly"] = bool(c["httpOnly"])
        if "secure" in c:
            item["secure"] = bool(c["secure"])

        raw_ss = str(c.get("sameSite", "")).lower()
        if raw_ss in same_site_map:
            item["sameSite"] = same_site_map[raw_ss]

        normalized.append(item)
    return normalized


def _parse_cookie_header(cookie_header: str, target_url: str) -> list[dict]:
    cookies = []
    for chunk in (cookie_header or "").split(";"):
        chunk = chunk.strip()
        if "=" not in chunk:
            continue
        k, v = chunk.split("=", 1)
        k = k.strip()
        if k:
            cookies.append({"name": k, "value": v.strip(), "url": target_url})
    return cookies


def fetch_l3_auth(source: dict) -> list[dict]:
    """L3 登录态/强反爬采集（本地 Playwright + Cookie）"""
    if source.get("local_only", True) and os.getenv("CI", "").lower() == "true":
        return []

    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError(
            "未安装 Playwright。本地启用 L3 请先执行: "
            "pip install -r requirements-l3.txt && playwright install chromium"
        ) from exc

    target_url = source["url"].strip()
    headless = bool(source.get("headless", True))
    timeout_ms = int(source.get("timeout_ms", 25000))
    wait_selector = source.get("wait_selector")
    wait_ms = int(source.get("wait_ms", 1500))
    scroll_times = int(source.get("scroll_times", 0))
    block_media = bool(source.get("block_media", True))
    max_items = int(source.get("max_items", 20))
    user_agent = source.get(
        "user_agent",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    )

    storage_state_path = None
    if source.get("storage_state"):
        p = _resolve_path(source["storage_state"])
        if not p.exists():
            raise FileNotFoundError(
                f"找不到登录会话文件: {p}。请先运行 python pipeline/save_auth.py 生成。"
            )
        storage_state_path = str(p)

    extra_cookies: list[dict] = []
    if not storage_state_path and source.get("cookie_file"):
        p = _resolve_path(source["cookie_file"])
        if not p.exists():
            raise FileNotFoundError(f"找不到 Cookie 文件: {p}")
        raw_data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(raw_data, dict) and "cookies" in raw_data:
            extra_cookies = _normalize_cookies_for_playwright(raw_data["cookies"], target_url)
        elif isinstance(raw_data, list):
            extra_cookies = _normalize_cookies_for_playwright(raw_data, target_url)
    elif not storage_state_path and source.get("cookie_env"):
        raw_header = os.getenv(source["cookie_env"], "").strip()
        if not raw_header:
            raise ValueError(f"环境变量 {source['cookie_env']} 为空，无法注入 Cookie。")
        extra_cookies = _parse_cookie_header(raw_header, target_url)

    with _L3_LOCK:
        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=headless,
                args=["--disable-blink-features=AutomationControlled"],
            )
            try:
                ctx_kwargs: dict = {
                    "user_agent": user_agent,
                    "viewport": {"width": 1366, "height": 900},
                    "locale": "zh-CN",
                }
                if storage_state_path:
                    ctx_kwargs["storage_state"] = storage_state_path

                context = browser.new_context(**ctx_kwargs)
                if extra_cookies:
                    context.add_cookies(extra_cookies)

                page = context.new_page()
                page.add_init_script(
                    "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
                )

                if block_media:
                    page.route(
                        "**/*",
                        lambda route: route.abort()
                        if route.request.resource_type in {"image", "media", "font"}
                        else route.continue_(),
                    )

                page.goto(target_url, wait_until="domcontentloaded", timeout=timeout_ms)
                if wait_selector:
                    page.wait_for_selector(wait_selector, timeout=timeout_ms)
                if wait_ms > 0:
                    page.wait_for_timeout(wait_ms)

                for _ in range(max(0, scroll_times)):
                    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                    page.wait_for_timeout(1200)

                login_check = source.get("login_check_selector")
                if login_check and page.locator(login_check).count() > 0:
                    raise RuntimeError(
                        f"{source['name']} 登录态已过期（命中 {login_check}），"
                        "请重新运行 python pipeline/save_auth.py 刷新会话。"
                    )

                now_iso = datetime.now(timezone.utc).isoformat()
                item_selector = source.get("item_selector")
                items: list[dict] = []

                if item_selector:
                    title_sel = source.get("title_selector")
                    link_sel = source.get("link_selector") or "a"
                    summary_sel = source.get("summary_selector")

                    loc = page.locator(item_selector)
                    count = min(loc.count(), max_items)
                    for idx in range(count):
                        card = loc.nth(idx)
                        card_text = card.inner_text().strip()

                        if title_sel and card.locator(title_sel).count() > 0:
                            title = card.locator(title_sel).first.inner_text().strip()
                        else:
                            title = card_text.splitlines()[0] if card_text else ""

                        href = ""
                        if link_sel and card.locator(link_sel).count() > 0:
                            href = card.locator(link_sel).first.get_attribute("href") or ""
                        elif card.get_attribute("href"):
                            href = card.get_attribute("href") or ""

                        full_url = (
                            normalize_url(urljoin(page.url, href))
                            if href
                            else normalize_url(page.url)
                        )

                        if summary_sel and card.locator(summary_sel).count() > 0:
                            summary = card.locator(summary_sel).first.inner_text().strip()
                        else:
                            summary = card_text

                        title = re.sub(r"\s+", " ", title).strip()
                        summary = re.sub(r"\s+", " ", summary).strip()[:500]
                        if not title:
                            continue

                        items.append({
                            "source": source["name"],
                            "category": source.get("category") or "登录源",
                            "title": title[:160],
                            "url": full_url,
                            "summary": summary,
                            "published_at": now_iso,
                        })
                else:
                    content_sel = source.get("content_selector") or "main, article, body"
                    target_loc = page.locator(content_sel)
                    raw_text = (
                        target_loc.first.inner_text()
                        if target_loc.count() > 0
                        else page.locator("body").inner_text()
                    )
                    clean_text = re.sub(r"\s+", " ", raw_text).strip()[:700]
                    page_title = (page.title() or source["name"]).strip()
                    items.append({
                        "source": source["name"],
                        "category": source.get("category") or "登录源",
                        "title": page_title[:200],
                        "url": normalize_url(page.url),
                        "summary": clean_text,
                        "published_at": now_iso,
                    })

                context.close()
                return items
            finally:
                browser.close()


def fetch_source(source: dict, retries: int = 2, cache: dict | None = None) -> list[dict]:
    """统一采集入口，按类型路由"""
    src_type = source.get("type", "rss").lower()
    if src_type == "rss":
        return fetch_l1_rss(source, retries=retries, cache=cache)
    if src_type == "json_api":
        return fetch_l1_json_api(source, retries=retries)
    if src_type == "diff":
        return fetch_diff_monitor(source, retries=retries, cache=cache)
    if src_type == "dynamic":
        return fetch_l2_dynamic(source, retries=retries)
    if src_type == "auth":
        return fetch_l3_auth(source)
    raise ValueError(f"不支持的采集类型: {src_type}")
