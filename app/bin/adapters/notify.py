"""Notify Hub 适配器：跨应用 webhook 归一化 + 通道路由 + 去重 + 投递审计。"""

import hashlib
import json
import smtplib
import time
import urllib.error
import urllib.request
from email.message import EmailMessage
from pathlib import Path

name = "notify"

SEVERITIES = {"low": 1, "medium": 2, "high": 3, "critical": 4}


def health_url(upstream: str) -> str:
    return ""


def _severity(payload: dict) -> str:
    raw = str(payload.get("severity") or payload.get("priority") or payload.get("level") or "").strip().lower()
    if raw in ("critical", "emergency", "fatal", "p1"):
        return "critical"
    if raw in ("high", "error", "p2"):
        return "high"
    if raw in ("low", "info", "debug", "p4"):
        return "low"
    return "medium"


def _text(value, limit: int = 300) -> str:
    return str(value or "").strip()[:limit]


def parse_event(payload: dict) -> dict:
    if not isinstance(payload, dict):
        return {"source": "generic", "event": "unknown", "severity": "medium", "title": str(payload)[:120], "body": "", "fingerprint": ""}

    source = str(payload.get("_source") or payload.get("source") or "generic").strip().lower()
    if source == "generic" and isinstance(payload.get("repository"), dict):
        source = "gitea"
    elif source == "generic" and ("heartbeat" in payload or "monitor" in payload):
        source = "uptime-kuma"
    event = "event"
    title = ""
    body = ""
    project = ""
    actor = ""
    url = ""

    if source == "gitea":
        action = _text(payload.get("action"), 40)
        repo = payload.get("repository") or {}
        project = _text(repo.get("full_name") or repo.get("name"), 80)
        actor = _text((payload.get("sender") or {}).get("login"), 60)
        commits = payload.get("commits") or []
        if action:
            event = f"gitea-{action}"
            title = f"{project or 'repository'} {action}"
        elif commits:
            event = "gitea-push"
            title = f"{project or 'repository'} push ({len(commits)} commits)"
        else:
            event = "gitea-event"
            title = project or "Gitea event"
        url = _text((payload.get("repository") or {}).get("html_url"), 200)
        body = _text((commits[0] or {}).get("message") if commits else "", 200)
    elif source == "uptime-kuma":
        heartbeat = payload.get("heartbeat") or {}
        monitor = payload.get("monitor") or {}
        status = heartbeat.get("status")
        event = "monitor-down" if status == 0 else "monitor-up" if status == 1 else "monitor-pending"
        title = f"{_text(monitor.get('name'), 60) or 'monitor'} {event.split('-')[-1]}"
        body = _text(payload.get("msg"), 240)
        project = _text(monitor.get("url") or monitor.get("hostname"), 120)
        severity = "high" if status == 0 else "low"
        payload = {**payload, "severity": severity}
    elif source == "changedetection":
        watch = payload.get("watch") or {}
        title = _text(watch.get("title") or watch.get("url"), 80) or "page changed"
        event = "page-changed"
        url = _text(watch.get("url"), 200)
        body = _text(payload.get("diff") or payload.get("current_snapshot"), 240)
        project = _text(watch.get("title"), 80)
    elif source == "wekan":
        from . import wekan

        parsed = wekan.parse_event(payload)
        event = parsed.get("event") or "wekan-event"
        title = _text(parsed.get("summary"), 80) or event
        project = _text(parsed.get("board"), 80)
        actor = _text(parsed.get("user"), 60)
    elif source == "pocketbase":
        from . import pocketbase

        parsed = pocketbase.parse_event(payload)
        event = parsed.get("event") or "pocketbase-event"
        title = f"{parsed.get('collection') or 'collection'} {event}"
        project = _text(parsed.get("collection"), 80)
    else:
        event = _text(payload.get("event") or payload.get("type") or "event", 60)
        title = _text(payload.get("title") or payload.get("message") or payload.get("msg"), 80) or event
        body = _text(payload.get("body") or payload.get("description"), 300)
        project = _text(payload.get("project") or payload.get("app"), 80)
        actor = _text(payload.get("actor") or payload.get("user"), 60)
        url = _text(payload.get("url"), 200)

    severity = _severity(payload)
    fingerprint = hashlib.sha1(f"{source}|{event}|{title}|{project}".encode("utf-8")).hexdigest()[:16]
    return {
        "source": source,
        "event": event,
        "severity": severity,
        "title": title[:120],
        "body": body,
        "project": project,
        "actor": actor,
        "url": url,
        "fingerprint": fingerprint,
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }


def _dedup(state, fingerprint: str, window: int) -> bool:
    path = Path(state.data_dir) / "dedup.json"
    now = time.time()
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, ValueError):
        data = {}
    data = {key: value for key, value in data.items() if now - float(value) < max(window, 60)}
    hit = fingerprint in data
    data[fingerprint] = now
    try:
        path.write_text(json.dumps(data), encoding="utf-8")
    except OSError:
        pass
    return hit


def _priority(severity: str) -> int:
    return {"low": 2, "medium": 5, "high": 8, "critical": 10}.get(severity, 5)


def _post_json(url: str, payload: dict, headers: dict, timeout: float = 6.0) -> dict:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(url, data=body, method="POST", headers={"Content-Type": "application/json", **headers})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return {"ok": 200 <= response.status < 300, "status": response.status}


def _post_text(url: str, text: str, headers: dict, timeout: float = 6.0) -> dict:
    request = urllib.request.Request(url, data=text.encode("utf-8"), method="POST", headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return {"ok": 200 <= response.status < 300, "status": response.status}


def _send_gotify(channel: dict, event: dict) -> dict:
    url = str(channel.get("url") or "").rstrip("/")
    token = str(channel.get("token") or "")
    if not url or not token:
        return {"ok": False, "error": "missing url/token"}
    return _post_json(
        f"{url}/message?token={token}",
        {
            "title": f"[{event['source']}] {event['title']}",
            "message": "\n".join(filter(None, [event.get("body"), event.get("url")])),
            "priority": _priority(event["severity"]),
        },
        {},
    )


def _send_ntfy(channel: dict, event: dict) -> dict:
    url = str(channel.get("url") or "").rstrip("/")
    topic = str(channel.get("topic") or "alerts")
    if not url:
        return {"ok": False, "error": "missing url"}
    headers = {
        "Title": f"[{event['source']}] {event['title']}".encode("utf-8"),
        "Priority": str({"low": 2, "medium": 3, "high": 4, "critical": 5}.get(event["severity"], 3)),
        "Tags": event["severity"],
    }
    if channel.get("token"):
        headers["Authorization"] = f"Bearer {channel['token']}"
    return _post_text(f"{url}/{topic}", "\n".join(filter(None, [event.get("body"), event.get("url")])), headers)


def _send_webhook(channel: dict, event: dict) -> dict:
    url = str(channel.get("url") or "")
    if not url:
        return {"ok": False, "error": "missing url"}
    return _post_json(url, event, dict(channel.get("headers") or {}))


def _send_smtp(channel: dict, event: dict) -> dict:
    host = str(channel.get("host") or "")
    if not host:
        return {"ok": False, "error": "missing host"}
    message = EmailMessage()
    message["Subject"] = f"[{event['source']}] {event['title']}"
    message["From"] = str(channel.get("from") or channel.get("user") or "notify@localhost")
    message["To"] = ", ".join(channel.get("to") or [])
    message.set_content("\n".join(filter(None, [event.get("body"), event.get("url")])))
    port = int(channel.get("port") or 587)
    with smtplib.SMTP(host, port, timeout=8) as client:
        if channel.get("tls", True):
            client.starttls()
        if channel.get("user"):
            client.login(str(channel["user"]), str(channel.get("password") or ""))
        client.send_message(message)
    return {"ok": True, "status": "sent"}


SENDERS = {"gotify": _send_gotify, "ntfy": _send_ntfy, "webhook": _send_webhook, "smtp": _send_smtp}


def _match(channel: dict, event: dict) -> bool:
    sources = channel.get("sources") or []
    if sources and event.get("source") not in sources:
        return False
    minimum = str(channel.get("min_severity") or "low")
    return SEVERITIES.get(event.get("severity"), 2) >= SEVERITIES.get(minimum, 1)


def _in_quiet_hours(config: dict) -> bool:
    quiet = config.get("quiet_hours") or {}
    start, end = quiet.get("start"), quiet.get("end")
    if not start or not end:
        return False
    current = time.strftime("%H:%M")
    return start <= current <= end if start <= end else (current >= start or current <= end)


def forward(state, event: dict, payload: dict) -> list[dict]:
    config = state.load_config()
    channels = config.get("channels") or []
    if not channels:
        return []
    if _in_quiet_hours(config) and event.get("severity") != "critical":
        return [{"channel": "quiet-hours", "ok": True, "skipped": True}]
    window = int(config.get("dedup_seconds") or 300)
    if _dedup(state, event.get("fingerprint") or "", window):
        return [{"channel": "dedup", "ok": True, "skipped": True}]

    results = []
    for channel in channels:
        if not isinstance(channel, dict):
            continue
        if not _match(channel, event):
            continue
        sender = SENDERS.get(str(channel.get("type") or "").lower())
        label = str(channel.get("name") or channel.get("type") or "channel")
        if sender is None:
            results.append({"channel": label, "ok": False, "error": "unknown type"})
            continue
        try:
            result = sender(channel, event)
            results.append({"channel": label, **result})
        except urllib.error.HTTPError as exc:
            results.append({"channel": label, "ok": False, "status": exc.code})
        except Exception as exc:  # noqa: BLE001
            results.append({"channel": label, "ok": False, "error": type(exc).__name__})
    return results
