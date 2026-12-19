"""Uptime Kuma 适配器：健康检查 + 监控告警事件归一化（down / up / pending / maintenance）。"""

name = "uptime-kuma"


def health_url(upstream: str) -> str:
    base = str(upstream or "").rstrip("/")
    return f"{base}/" if base else ""


def _text(value, limit: int = 240) -> str:
    return str(value or "").strip()[:limit]


def parse_event(payload: dict) -> dict:
    if not isinstance(payload, dict):
        return {"source": "uptime-kuma", "event": "unknown", "severity": "medium", "title": str(payload)[:120], "body": "", "project": "", "actor": "", "url": ""}

    heartbeat = payload.get("heartbeat") or {}
    monitor = payload.get("monitor") or {}
    status = heartbeat.get("status")
    message = _text(payload.get("msg") or heartbeat.get("msg"), 240)
    name = _text(monitor.get("name") or monitor.get("hostname"), 80)
    target = _text(monitor.get("url") or monitor.get("hostname"), 200)
    kind = _text(monitor.get("type"), 20)

    if status == 0:
        event, severity, label = "monitor-down", "high", "down"
    elif status == 1:
        event, severity, label = "monitor-up", "low", "up"
    elif status == 2:
        event, severity, label = "monitor-pending", "medium", "pending"
    elif status == 3:
        event, severity, label = "monitor-maintenance", "low", "maintenance"
    elif "certificate" in message.lower():
        event, severity, label = "certificate-expiry", "high", "certificate expiry"
    else:
        event, severity, label = "monitor-event", "medium", "event"

    title = f"{name or 'monitor'} {label}"
    return {
        "source": "uptime-kuma",
        "event": event,
        "severity": severity,
        "title": title[:120],
        "body": message,
        "project": name or target,
        "actor": kind,
        "url": target,
    }
