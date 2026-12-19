"""PocketBase 适配器：/api/health 健康检查 + record 事件解析。"""

name = "pocketbase"


def health_url(upstream: str) -> str:
    base = str(upstream or "").rstrip("/")
    return f"{base}/api/health" if base else ""


def parse_event(payload: dict) -> dict:
    if not isinstance(payload, dict):
        return {"event": "unknown", "summary": str(payload)[:200]}
    action = str(payload.get("action") or payload.get("type") or "").strip().lower()
    collection = payload.get("collection") or payload.get("collectionName") or ""
    record = payload.get("record") or {}
    record_id = ""
    if isinstance(record, dict):
        record_id = str(record.get("id") or "")
    event = f"record-{action}" if action else "pocketbase-event"
    return {
        "event": event,
        "collection": str(collection)[:80],
        "record": record_id[:80],
        "summary": f"collection={collection} action={action}".strip()[:300],
    }
