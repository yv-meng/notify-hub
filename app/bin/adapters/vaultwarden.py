"""Vaultwarden 适配器：/alive 健康检查 + 安全事件（登录/新设备/告警）归一化。"""

name = "vaultwarden"


def health_url(upstream: str) -> str:
    base = str(upstream or "").rstrip("/")
    return f"{base}/alive" if base else ""


def _text(value, limit: int = 240) -> str:
    return str(value or "").strip()[:limit]


def parse_event(payload: dict) -> dict:
    if not isinstance(payload, dict):
        return {"source": "vaultwarden", "event": "unknown", "severity": "medium",
                "title": str(payload)[:120], "body": "", "project": "", "actor": "", "url": ""}

    raw_event = _text(payload.get("event") or payload.get("type") or "vaultwarden-event", 60)
    event = raw_event.strip().lower().replace("_", "-").replace(" ", "-")
    title = _text(payload.get("title") or payload.get("message") or raw_event, 120)
    body = _text(payload.get("body") or payload.get("detail") or payload.get("description"), 240)
    actor = _text(payload.get("user") or payload.get("email") or payload.get("username"), 80)
    device = _text(payload.get("device") or payload.get("client") or payload.get("ip"), 80)
    url = _text(payload.get("url"), 200)

    if any(word in event for word in ("fail", "blocked", "denied", "breach")):
        severity = "high"
    elif any(word in event for word in ("new-device", "login", "password", "key", "export")):
        severity = "medium" if "new-device" not in event and "export" not in event else "high"
    elif any(word in event for word in ("logout", "locked", "info")):
        severity = "low"
    else:
        severity = "medium"

    return {
        "source": "vaultwarden",
        "event": event,
        "severity": severity,
        "title": title[:160],
        "body": body,
        "project": device,
        "actor": actor,
        "url": url,
    }
