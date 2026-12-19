"""Changedetection.io 适配器：健康检查 + 页面变更（watch）事件归一化。"""

import re

name = "changedetection"


def health_url(upstream: str) -> str:
    base = str(upstream or "").rstrip("/")
    return f"{base}/" if base else ""


def _clean(value, limit: int = 240) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def parse_event(payload: dict) -> dict:
    if not isinstance(payload, dict):
        return {"source": "changedetection", "event": "watch-changed", "severity": "medium",
                "title": str(payload)[:120], "body": "", "project": "", "actor": "", "url": ""}

    watch = payload.get("watch") if isinstance(payload.get("watch"), dict) else {}
    uuid = _clean(watch.get("uuid") or payload.get("watch_uuid") or payload.get("uuid"), 80)
    title = _clean(watch.get("title") or payload.get("watch_title") or payload.get("title"), 120)
    url = _clean(watch.get("url") or payload.get("watch_url") or payload.get("url"), 200)
    diff = payload.get("diff") or payload.get("diff_full") or payload.get("current_snapshot") or payload.get("text") or ""

    is_test = bool(payload.get("test") or payload.get("test_notification"))
    event = "watch-test" if is_test else "watch-changed"
    label = title or url or uuid or "watch"
    severity = "medium"
    body = _clean(diff, 240)

    return {
        "source": "changedetection",
        "event": event,
        "severity": severity,
        "title": f"Page changed: {label}"[:160],
        "body": body,
        "project": uuid or label,
        "actor": "",
        "url": url,
    }
