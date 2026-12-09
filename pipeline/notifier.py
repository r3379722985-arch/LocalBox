import os
import httpx


def notify_high_value(new_items: list[dict]) -> None:
    """
    可选 Webhook 推送：仅当设置环境变量 NOTIFY_WEBHOOK_URL 且有高分新增时触发。
    兼容飞书、钉钉、企微及通用 JSON Webhook。
    """
    webhook_url = os.getenv("NOTIFY_WEBHOOK_URL", "").strip()
    if not webhook_url or not new_items:
        return

    try:
        min_score = int((os.getenv("NOTIFY_MIN_SCORE") or "").strip() or "8")
    except ValueError:
        min_score = 8
    selected = [i for i in new_items if int(i.get("score", 5)) >= min_score]
    if not selected:
        return

    lines = [f"LocalBox 新增 {len(selected)} 条高价值情报："]
    for item in selected[:8]:
        brief = item.get("ai_summary") or item.get("summary", "")[:80]
        lines.append(f"- [{item['category']}] {item['title']}\n  {brief}\n  {item['url']}")
    text = "\n".join(lines)

    if "feishu" in webhook_url or "larksuite" in webhook_url:
        payload = {"msg_type": "text", "content": {"text": text}}
    else:
        payload = {"msgtype": "text", "text": {"content": text}, "content": text}

    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(webhook_url, json=payload)
            resp.raise_for_status()
        print(f"[OK] 已推送 {len(selected)} 条高分情报到 Webhook")
    except Exception as exc:
        print(f"[WARN] Webhook 推送失败: {exc}")
