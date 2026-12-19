"""Wekan 适配器：健康检查走 Wekan REST API，webhook 事件解析为审计事件。"""

name = "wekan"


def health_url(upstream: str) -> str:
    base = str(upstream or "").rstrip("/")
    return f"{base}/api/info" if base else ""


def parse_event(payload: dict) -> dict:
    """把 Wekan outgoing webhook 载荷归一化为审计事件。

    Wekan 的 webhook 载荷格式随版本变化（JSON 或表单），这里做宽松解析：
    - 优先取结构化字段（event/board/card）
    - 回退到 text 字段做关键词识别
    """
    if not isinstance(payload, dict):
        return {"event": "unknown", "summary": str(payload)[:200]}

    text = str(payload.get("text") or payload.get("message") or "").strip()
    event = str(payload.get("event") or payload.get("type") or "").strip().lower()
    board = payload.get("board") or payload.get("boardId") or payload.get("board_id")
    card = payload.get("card") or payload.get("cardId") or payload.get("card_id")
    user = payload.get("user") or payload.get("username") or ""

    if not event:
        lowered = text.lower()
        if "card" in lowered and any(word in lowered for word in ("created", "added", "moved", "archived", "deleted")):
            event = "card-change"
        elif "list" in lowered:
            event = "list-change"
        elif "board" in lowered:
            event = "board-change"
        else:
            event = "wekan-event"

    return {
        "event": event,
        "board": str(board or "")[:80],
        "card": str(card or "")[:80],
        "user": str(user or "")[:80],
        "summary": re_sub(text)[:300],
    }


def re_sub(text: str) -> str:
    import re

    return re.sub(r"\s+", " ", text).strip()
