"""
LocalBox v6.9 联邦聚合搜索引擎（纯 Python 标准库，零额外依赖）：
- local:   检索本地全量 SQLite 数据库（支持多词分词与通配符转义）
- docs:    检索本地文档/代码笔记 FTS5 索引
- github:  搜索 GitHub 开源仓库（免 Key，支持可选 GITHUB_TOKEN 提速）
- fdroid:  搜索 F-Droid 免费开源安卓应用库
- hn:      搜索 Hacker News Algolia 全文索引
- searxng: 可选接入自建/自定义 SearXNG JSON API（配置 SEARXNG_URL）
"""
import html
import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from local_docs import DocsIndexingError, search_local_docs
from storage import init_db, search_items

UA = "LocalBox-Search/6.9 (+https://github.com)"

_INTERNAL_HOST_SUFFIXES = (
    ".local",
    ".localhost",
    ".internal",
    ".lan",
    ".home.arpa",
    ".corp",
    ".intranet",
)
_FAKE_IP_NET = ipaddress.ip_network("198.18.0.0/15")


def _mask_proxy_creds(text: str) -> str:
    return re.sub(r"(https?://)[^/@\s]+@", r"\1***@", text)


def _get_outbound_proxy() -> str | None:
    """读取显式出网代理配置 OUTBOUND_PROXY（默认留空走安全直连 IP 钉选）"""
    raw = os.getenv("OUTBOUND_PROXY", "").strip()
    if not raw:
        return None
    parts = urllib.parse.urlsplit(raw)
    if parts.scheme.lower() not in {"http", "https"} or not parts.hostname:
        raise ValueError("OUTBOUND_PROXY 配置无效，仅支持合法的 http:// 或 https:// 代理地址")
    return raw


def _is_local_or_private_host(host: str) -> bool:
    h = (host or "").strip().lower().rstrip(".")
    if not h or h in {"localhost", "127.0.0.1", "::1", "0.0.0.0"} or any(
        h.endswith(sfx) for sfx in _INTERNAL_HOST_SUFFIXES
    ):
        return True
    try:
        ip = ipaddress.ip_address(h)
        mapped = getattr(ip, "ipv4_mapped", None)
        check_ip = mapped if mapped is not None else ip
        return not check_ip.is_global
    except ValueError:
        return "." not in h


def _check_public_ip(ip_str: str) -> None:
    ip = ipaddress.ip_address(ip_str)
    mapped = getattr(ip, "ipv4_mapped", None)
    check_ip = mapped if mapped is not None else ip
    if (
        not check_ip.is_global
        or check_ip.is_private
        or check_ip.is_loopback
        or check_ip.is_link_local
        or check_ip.is_reserved
        or check_ip.is_multicast
        or check_ip.is_unspecified
    ):
        raise ValueError("禁止抓取内网或保留网段地址")


def _validate_public_hostname(host: str) -> str:
    h = (host or "").strip().lower().rstrip(".")
    if not h or h in {"localhost", "127.0.0.1", "::1", "0.0.0.0"} or any(
        h.endswith(sfx) for sfx in _INTERNAL_HOST_SUFFIXES
    ):
        raise ValueError("禁止抓取本机或内网域名")
    try:
        ipaddress.ip_address(h)
    except ValueError:
        if "." not in h:
            raise ValueError("禁止抓取本机或内网域名")
        last_label = h.rsplit(".", 1)[-1]
        if last_label.isdigit() or re.fullmatch(r"0x[0-9a-f]+", last_label):
            raise ValueError("禁止使用非标准数字 IP 地址")
    else:
        _check_public_ip(h)
    return h


def _resolve_and_validate_public(
    host: str,
    port: int,
    allow_unresolved_for_proxy: bool = False,
) -> list[tuple]:
    """解析并校验全部 DNS 记录均为公网地址，返回可直接用于 socket.connect 的解析列表"""
    h = _validate_public_hostname(host)
    try:
        infos = socket.getaddrinfo(h, port, 0, socket.SOCK_STREAM)
    except socket.gaierror as exc:
        if allow_unresolved_for_proxy:
            return []
        raise ValueError(f"域名解析失败: {exc}") from exc
    except Exception as exc:
        raise ValueError(f"域名解析失败: {exc}") from exc
    if not infos:
        if allow_unresolved_for_proxy:
            return []
        raise ValueError("域名无有效解析记录")
    # 兼容 Clash/Mihomo 等 TUN Fake-IP (198.18.0.0/15) DNS：
    # - IP 字面量 198.18.x.x 已在 _validate_public_hostname 中无条件拦截
    # - 域名在显式 OUTBOUND_PROXY 模式下放行给代理远端解析；直连模式下拒绝并给出清晰配置提示
    resolved_ips = [ipaddress.ip_address(info[4][0]) for info in infos]
    if all(ip.version == 4 and ip in _FAKE_IP_NET for ip in resolved_ips):
        if allow_unresolved_for_proxy:
            return []
        raise ValueError(
            "检测到域名解析为代理 Fake-IP (198.18.x.x)；若正在使用 TUN/代理软件，请在 .env 配置 OUTBOUND_PROXY=http://127.0.0.1:端口 后重试"
        )
    for info in infos:
        _check_public_ip(info[4][0])
    return infos


def _validate_public_url(url: str, via_proxy: bool = False) -> str:
    """SSRF 前置校验：只允许公网 http/https，拒绝回环、内网、CGNAT、链路本地、保留与未指定 IP"""
    parts = urllib.parse.urlsplit((url or "").strip())
    if parts.scheme.lower() not in {"http", "https"} or not parts.hostname:
        raise ValueError("仅支持合法的 http / https 网址")
    port = parts.port or (443 if parts.scheme.lower() == "https" else 80)
    _resolve_and_validate_public(parts.hostname, port, allow_unresolved_for_proxy=via_proxy)
    return parts.geturl()


def _connect_pinned_public(host: str, port: int, timeout: float | None):
    """单次解析校验后直接连已校验 IP，彻底消除 DNS Rebinding TOCTOU 窗口"""
    infos = _resolve_and_validate_public(host, port)
    last_err: Exception | None = None
    for family, socktype, proto, _, sockaddr in infos:
        sock = None
        try:
            sock = socket.socket(family, socktype, proto)
            if timeout is not None and timeout is not socket._GLOBAL_DEFAULT_TIMEOUT:
                sock.settimeout(timeout)
            sock.connect(sockaddr)
            return sock
        except OSError as exc:
            last_err = exc
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
    raise last_err or OSError("无法连接到目标公网地址")


class _PinnedPublicHTTPConnection(http.client.HTTPConnection):
    def connect(self):
        self.sock = _connect_pinned_public(self.host, self.port, self.timeout)


class _PinnedPublicHTTPSConnection(http.client.HTTPSConnection):
    def connect(self):
        raw_sock = _connect_pinned_public(self.host, self.port, self.timeout)
        ctx = self._context if hasattr(self, "_context") else ssl.create_default_context()
        try:
            self.sock = ctx.wrap_socket(raw_sock, server_hostname=self.host)
        except Exception:
            try:
                raw_sock.close()
            except OSError:
                pass
            raise


class _PinnedPublicHTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_PinnedPublicHTTPConnection, req)


class _PinnedPublicHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_PinnedPublicHTTPSConnection, req, context=ssl.create_default_context())


class _SafePublicRedirectHandler(urllib.request.HTTPRedirectHandler):
    """每次 3xx 重定向都重新校验目标协议与域名，配合 IP 钉选连接彻底堵住 SSRF"""

    def __init__(self, via_proxy: bool = False):
        super().__init__()
        self.via_proxy = via_proxy

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        resolved = urllib.parse.urljoin(req.full_url, newurl)
        _validate_public_url(resolved, via_proxy=self.via_proxy)
        return super().redirect_request(req, fp, code, msg, headers, resolved)


def _build_public_opener(proxy_url: str | None = None):
    if proxy_url:
        # 显式代理模式：仅放行已通过公网目标校验的请求与重定向，防止经代理解析绕回内网
        return urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url}),
            urllib.request.HTTPHandler(),
            urllib.request.HTTPSHandler(context=ssl.create_default_context()),
            _SafePublicRedirectHandler(via_proxy=True),
        )
    # 默认直连模式：显式禁用环境代理，防止本机代理导致 IP 钉选直连误拦截或代理绕过 SSRF
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        _PinnedPublicHTTPHandler(),
        _PinnedPublicHTTPSHandler(),
        _SafePublicRedirectHandler(via_proxy=False),
    )


def _http_get_json(
    url: str,
    headers: dict | None = None,
    timeout: float = 10.0,
    enforce_public: bool = False,
    bypass_proxy: bool = False,
) -> dict | list:
    req_headers = {"User-Agent": UA, "Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    proxy_url = None if bypass_proxy else _get_outbound_proxy()
    if enforce_public:
        url = _validate_public_url(url, via_proxy=bool(proxy_url))
        opener = _build_public_opener(proxy_url=proxy_url)
        req = urllib.request.Request(url, headers=req_headers)
        try:
            with opener.open(req, timeout=timeout) as resp:
                raw = resp.read(2 * 1024 * 1024).decode("utf-8", errors="replace")
                return json.loads(raw)
        except urllib.error.URLError as exc:
            if proxy_url:
                raise RuntimeError(_mask_proxy_creds(f"经代理访问失败: {exc.reason}")) from exc
            raise
    req = urllib.request.Request(url, headers=req_headers)
    if bypass_proxy:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    elif proxy_url:
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url})
        )
    else:
        opener = None
    try:
        ctx_resp = opener.open(req, timeout=timeout) if opener is not None else urllib.request.urlopen(req, timeout=timeout)
        with ctx_resp as resp:
            raw = resp.read(2 * 1024 * 1024).decode("utf-8", errors="replace")
            return json.loads(raw)
    except urllib.error.URLError as exc:
        if proxy_url:
            raise RuntimeError(_mask_proxy_creds(f"经代理访问失败: {exc.reason}")) from exc
        raise


def _http_get_public_text(url: str, headers: dict | None = None, timeout: float = 15.0) -> str:
    proxy_url = _get_outbound_proxy()
    safe_url = _validate_public_url(url, via_proxy=bool(proxy_url))
    req_headers = {"User-Agent": UA, "Accept": "text/plain, text/html;q=0.9"}
    if headers:
        req_headers.update(headers)
    opener = _build_public_opener(proxy_url=proxy_url)
    req = urllib.request.Request(safe_url, headers=req_headers)
    try:
        with opener.open(req, timeout=timeout) as resp:
            return resp.read(1024 * 1024).decode("utf-8", errors="replace")
    except urllib.error.URLError as exc:
        if proxy_url:
            raise RuntimeError(_mask_proxy_creds(f"经代理访问失败: {exc.reason}")) from exc
        raise


def search_local(query: str, limit: int = 40) -> list[dict]:
    conn = init_db(read_only=True)
    try:
        rows = search_items(conn, query, limit=limit)
    finally:
        conn.close()
    return [
        {
            "engine": "local",
            "title": r["title"],
            "url": r["url"],
            "summary": r.get("ai_summary") or r.get("summary") or "",
            "meta": f"{r['source']} · {r['category']} · 评分 {r.get('score', 5)}",
        }
        for r in rows
    ]


def search_github(query: str, limit: int = 12) -> list[dict]:
    qs = urllib.parse.urlencode({"q": query, "sort": "stars", "order": "desc", "per_page": limit})
    headers = {"Accept": "application/vnd.github+json"}
    token = os.getenv("GITHUB_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        data = _http_get_json(f"https://api.github.com/search/repositories?{qs}", headers=headers)
    except urllib.error.HTTPError as exc:
        if exc.code == 403:
            raise RuntimeError("GitHub 匿名搜索已达速率上限，可在 .env 填入 GITHUB_TOKEN 提速") from exc
        raise RuntimeError(f"GitHub 接口返回 HTTP {exc.code}") from exc
    items = data.get("items", []) if isinstance(data, dict) else []
    out = []
    for repo in items[:limit]:
        stars = repo.get("stargazers_count", 0)
        lang = repo.get("language") or "未知"
        upd = (repo.get("updated_at") or "")[:10]
        out.append({
            "engine": "github",
            "title": repo.get("full_name", ""),
            "url": repo.get("html_url", ""),
            "summary": (repo.get("description") or "无描述")[:260],
            "meta": f"★ {stars:,} · {lang} · 更新 {upd}",
        })
    return out


def search_fdroid(query: str, limit: int = 12) -> list[dict]:
    qs = urllib.parse.urlencode({"q": query})
    data = _http_get_json(f"https://search.f-droid.org/api/search_apps?{qs}")
    apps = data.get("apps", []) if isinstance(data, dict) else []
    out = []
    for app in apps[:limit]:
        out.append({
            "engine": "fdroid",
            "title": app.get("name", ""),
            "url": app.get("url", ""),
            "summary": (app.get("summary") or "")[:260],
            "meta": "F-Droid 开源安卓应用",
        })
    return out


def search_hn(query: str, limit: int = 12) -> list[dict]:
    qs = urllib.parse.urlencode({"query": query, "hitsPerPage": limit})
    data = _http_get_json(f"https://hn.algolia.com/api/v1/search?{qs}")
    hits = data.get("hits", []) if isinstance(data, dict) else []
    out = []
    for h in hits[:limit]:
        title = h.get("title") or h.get("story_title") or ""
        if not title:
            continue
        oid = h.get("objectID", "")
        url = h.get("url") or f"https://news.ycombinator.com/item?id={oid}"
        pts = h.get("points") or 0
        cmts = h.get("num_comments") or 0
        out.append({
            "engine": "hn",
            "title": title,
            "url": url,
            "summary": f"HN 讨论: https://news.ycombinator.com/item?id={oid}",
            "meta": f"{pts} 赞 · {cmts} 评论",
        })
    return out


def search_searxng(query: str, limit: int = 15) -> list[dict]:
    base = os.getenv("SEARXNG_URL", "").strip().rstrip("/")
    if not base:
        raise RuntimeError("未配置 SEARXNG_URL（请在 .env 中填入启用了 format=json 的 SearXNG 地址）")
    allow_local = os.getenv("SEARXNG_ALLOW_LOCAL", "").strip().lower() == "true"
    parsed_base = urllib.parse.urlsplit(base)
    proxy_url = _get_outbound_proxy()
    if allow_local:
        if parsed_base.scheme.lower() not in {"http", "https"} or not parsed_base.hostname:
            raise RuntimeError("SEARXNG_URL 必须是合法的 http:// 或 https:// 地址")
    else:
        try:
            _validate_public_url(base, via_proxy=bool(proxy_url))
        except ValueError as exc:
            raise RuntimeError(
                f"SEARXNG_URL 安全校验未通过 ({exc})；若为本机/内网自建实例，请在 .env 显式设置 SEARXNG_ALLOW_LOCAL=true"
            ) from exc
    qs = urllib.parse.urlencode({"q": query, "format": "json"})
    bypass_proxy = allow_local and _is_local_or_private_host(parsed_base.hostname or "")
    data = _http_get_json(
        f"{base}/search?{qs}",
        timeout=12.0,
        enforce_public=(not allow_local),
        bypass_proxy=bypass_proxy,
    )
    rows = data.get("results", []) if isinstance(data, dict) else []
    out = []
    for r in rows[:limit]:
        out.append({
            "engine": "searxng",
            "title": r.get("title", ""),
            "url": r.get("url", ""),
            "summary": (r.get("content") or "")[:260],
            "meta": f"SearXNG · {r.get('engine', 'web')}",
        })
    return out


ENGINE_MAP = {
    "local": search_local,
    "docs": search_local_docs,
    "github": search_github,
    "fdroid": search_fdroid,
    "hn": search_hn,
    "searxng": search_searxng,
}


def federated_search(query: str, engines: list[str] | None = None) -> dict:
    q = (query or "").strip()[:200]
    if not q:
        return {"query": "", "engines": [], "total": 0, "results": [], "errors": {}, "indexing": {}}
    selected = [e for e in (engines or ["local", "github", "fdroid", "hn"]) if e in ENGINE_MAP]
    if not selected:
        selected = ["local"]

    results: list[dict] = []
    errors: dict[str, str] = {}
    indexing: dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=min(5, len(selected))) as pool:
        fmap = {pool.submit(ENGINE_MAP[e], q): e for e in selected}
        for fut in as_completed(fmap):
            eng = fmap[fut]
            try:
                results.extend(fut.result())
            except DocsIndexingError as exc:
                errors[eng] = exc.code
                indexing[eng] = {
                    "status": exc.code,
                    "processed": exc.processed,
                    "message": str(exc),
                }
            except Exception as exc:
                errors[eng] = _mask_proxy_creds(str(exc))[:140]

    order = {e: idx for idx, e in enumerate(selected)}
    results.sort(key=lambda r: order.get(r["engine"], 99))
    return {
        "query": q,
        "engines": selected,
        "total": len(results),
        "results": results,
        "errors": errors,
        "indexing": indexing,
    }


def scrape_single_url(url: str) -> dict:
    """按需抓单篇网页：默认 IP 钉选直抓（零 TOCTOU），可选 OUTBOUND_PROXY 经代理抓取，正文过短自动降级走免费 r.jina.ai；
    回退失败（如外网不可达）时保留已抓到的正文，只有两级都没拿到内容才报错。"""
    proxy_url = _get_outbound_proxy()
    safe_url = _validate_public_url(url, via_proxy=bool(proxy_url))
    title = ""
    text = ""
    mode = "L1"
    l1_error: Exception | None = None
    try:
        raw_html = _http_get_public_text(safe_url, timeout=12.0)
        m = re.search(r"<title[^>]*>(.*?)</title>", raw_html, flags=re.I | re.S)
        if m:
            title = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m.group(1)))).strip()
        cleaned = re.sub(r"<script[^>]*>.*?</script>", " ", raw_html, flags=re.I | re.S)
        cleaned = re.sub(r"<style[^>]*>.*?</style>", " ", cleaned, flags=re.I | re.S)
        cleaned = html.unescape(re.sub(r"<[^>]+>", "\n", cleaned))
        lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in cleaned.splitlines()]
        text = "\n".join(ln for ln in lines if len(ln) > 1)[:6000]
    except ValueError:
        raise
    except Exception as exc:
        l1_error = exc
        text = ""

    if len(text) < 200:
        fallback = ""
        l2_error: Exception | None = None
        try:
            md = _http_get_public_text(f"https://r.jina.ai/{safe_url}", headers={"Accept": "text/plain"}, timeout=22.0)
            fallback = md.strip()[:8000]
        except ValueError:
            raise
        except Exception as exc:
            l2_error = exc
        if fallback:
            mode = "L2 (r.jina.ai)"
            text = fallback
            if not title:
                first_line = text.splitlines()[0] if text else safe_url
                title = first_line.lstrip("# ").replace("Title:", "").strip()[:160]
        elif not text:
            raise (l1_error or l2_error or RuntimeError("抓取失败：未获取到正文"))
        # 回退不可用时保留 L1 已抓到的短正文，而不是整体报错

    return {"url": safe_url, "title": title or safe_url, "mode": mode, "content": text}
