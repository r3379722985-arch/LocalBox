import os
import re
import httpx


def _match_kw(kw: str, text: str) -> bool:
    k = (kw or "").strip().lower()
    if not k:
        return False
    if k.startswith("\\b") or k.endswith("\\b"):
        prefix = r"\b" if k.startswith("\\b") else ""
        suffix = r"\b" if k.endswith("\\b") else ""
        core = k[2 if prefix else 0 : len(k) - (2 if suffix else 0)]
        if not core:
            return False
        try:
            return re.search(prefix + re.escape(core) + suffix, text, flags=re.IGNORECASE) is not None
        except re.error:
            return core in text
    return k in text


def rule_filter_and_score(item: dict, filter_cfg: dict) -> tuple[bool, int, list[str]]:
    """
    本地零成本规则过滤与打分。
    返回: (是否保留, 权重分 1-10, 命中的标签列表)
    """
    text = f"{item.get('title', '')} {item.get('summary', '')}".lower()

    for bad in filter_cfg.get("exclude_keywords", []):
        if _match_kw(bad, text):
            return False, 0, []

    matched_tags = []
    score = 5
    for kw in filter_cfg.get("include_keywords", []):
        if _match_kw(kw, text):
            label = kw.replace("\\b", "").strip() or kw
            if label not in matched_tags:
                matched_tags.append(label)
            score += 1

    return True, min(score, 10), matched_tags[:5]


def is_ai_enabled(settings: dict, force_disable: bool = False) -> bool:
    if force_disable:
        return False
    env_flag = os.getenv("ENABLE_AI", "").lower() == "true"
    enabled = bool(settings.get("enable_ai", False)) or env_flag
    api_key = os.getenv("AI_API_KEY", "").strip()
    return enabled and bool(api_key)


def summarize_with_ai(item: dict, settings: dict, force_disable: bool = False) -> str:
    """
    可选 AI 摘要开关：
    仅当开启开关、提供 AI_API_KEY 且条目的规则评分达到 ai_min_score 时才调用。
    """
    if not is_ai_enabled(settings, force_disable=force_disable):
        return ""

    min_score = int(settings.get("ai_min_score") or 6)
    if int(item.get("score", 5)) < min_score:
        return ""

    api_key = os.getenv("AI_API_KEY", "").strip()
    base_url = os.getenv(
        "AI_BASE_URL",
        settings.get("ai_base_url", "https://api.openai.com/v1"),
    ).rstrip("/")
    model = os.getenv("AI_MODEL", settings.get("ai_model", "gpt-4o-mini"))

    prompt = (
        "请用极简中文提炼以下信息，禁止废话，严格输出 1~2 句核心结论（不超过 80 字）：\n"
        f"标题：{item['title']}\n"
        f"正文：{item['summary']}"
    )

    try:
        with httpx.Client(timeout=20.0) as client:
            resp = client.post(
                f"{base_url}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "model": model,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.2,
                    "max_tokens": 120,
                },
            )
            resp.raise_for_status()
            data = resp.json()
            return data["choices"][0]["message"]["content"].strip()
    except Exception as exc:
        print(f"[WARN] AI 摘要降级为规则摘要 ({item['title'][:20]}): {exc}")
        return ""
