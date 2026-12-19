"""Outline 适配器：/_health 健康检查 + 文档/评论/用户 webhook 事件归一化。"""

import re

name = "outline"


def health_url(upstream: str) -> str:
    base = str(upstream or "").rstrip("/")
    return f"{base}/_health" if base else ""


def _text(value, limit: int = 240) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


SINGULAR = {
    "documents": "document",
    "collections": "collection",
    "comments": "comment",
    "users": "user",
    "groups": "group",
    "shares": "share",
    "attachments": "attachment",
    "revisions": "revision",
    "stars": "star",
    "views": "view",
}

SENSITIVE_ACTIONS = ("delete", "archive", "unpublish", "suspend", "remove", "revoke")


def _severity(namespace: str, action: str) -> str:
    if any(word in action for word in SENSITIVE_ACTIONS):
        return "high"
    if namespace in ("users", "groups", "shares"):
        return "medium"
    return "low"


def _label(namespace: str, model: dict, model_id: str) -> str:
    if namespace == "users":
        return _text(model.get("name") or model.get("email") or model_id, 100)
    if namespace == "comments":
        return _text(model.get("documentTitle") or model.get("documentId") or model_id, 100)
    if namespace == "collections":
        return _text(model.get("name") or model_id, 100)
    return _text(model.get("title") or model.get("name") or model.get("urlId") or model_id, 100)


def parse_event(payload: dict) -> dict:
    if not isinstance(payload, dict):
        return {"source": "outline", "event": "unknown", "severity": "medium",
                "title": str(payload)[:120], "body": "", "project": "", "actor": "", "url": ""}

    raw_event = _text(payload.get("event") or payload.get("type") or "outline-event", 80)
    namespace, _, action = raw_event.partition(".")
    namespace = namespace.strip().lower()
    action = (action or namespace).strip().lower()
    singular = SINGULAR.get(namespace, namespace or "outline")
    event = f"{singular}-{action}" if namespace else "outline-event"

    # Outline 标准结构：{"event": "documents.publish", "payload": {"id": ..., "model": {...}}}
    body_obj = payload.get("payload") if isinstance(payload.get("payload"), dict) else {}
    model = body_obj.get("model") if isinstance(body_obj.get("model"), dict) else {}
    if not model and isinstance(payload.get("model"), dict):
        model = payload.get("model")
    model_id = _text(body_obj.get("id") or model.get("id") or "", 80)

    label = _label(namespace, model, model_id)
    title = f"{singular.capitalize()} {action}: {label}" if label else f"Outline {raw_event}"

    details = [v for v in (
        _text(model.get("url"), 160),
        _text(model.get("collectionId") or model.get("documentId") or "", 80),
        _text(model.get("role") or model.get("status") or "", 40),
    ) if v]
    body = _text(body_obj.get("body") or model.get("body") or model.get("description") or model.get("text") or "", 200)
    if details and not body:
        body = _text(" | ".join(details), 200)

    created_by = model.get("createdBy") if isinstance(model.get("createdBy"), dict) else {}
    actor = _text(payload.get("actorId") or created_by.get("id") or "", 80)
    project = _text(model.get("collectionId") or model.get("documentId") or model_id, 100)
    url = _text(model.get("url"), 200)

    return {
        "source": "outline",
        "event": event,
        "severity": _severity(namespace, action),
        "title": title[:160],
        "body": body,
        "project": project,
        "actor": actor,
        "url": url,
    }
