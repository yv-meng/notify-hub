"""Gitea 适配器：/api/healthz 健康检查 + 代码托管事件归一化（push / PR / issue / release）。"""

import re

name = "gitea"


def health_url(upstream: str) -> str:
    base = str(upstream or "").rstrip("/")
    return f"{base}/api/healthz" if base else ""


def _text(value, limit: int = 300) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def parse_event(payload: dict) -> dict:
    if not isinstance(payload, dict):
        return {"source": "gitea", "event": "unknown", "severity": "medium", "title": str(payload)[:120], "body": "", "project": "", "actor": "", "url": ""}

    repository = payload.get("repository") or {}
    project = _text(repository.get("full_name") or repository.get("name"), 100)
    actor = _text((payload.get("sender") or {}).get("login"), 60)
    url = _text(repository.get("html_url"), 200)
    action = _text(payload.get("action"), 40)
    event = ""
    title = ""
    body = ""
    severity = "medium"

    pull = payload.get("pull_request")
    issue = payload.get("issue")
    release = payload.get("release")
    commits = payload.get("commits") or []
    ref = str(payload.get("ref") or "")

    if isinstance(pull, dict):
        number = pull.get("number") or pull.get("id")
        event = f"pr-{action or 'updated'}"
        title = f"PR #{number}: {_text(pull.get('title'), 80)}"
        body = _text(pull.get("body"), 200)
        url = _text(pull.get("html_url") or url, 200)
        severity = "high" if action in ("closed", "merged") else "medium"
    elif isinstance(issue, dict):
        number = issue.get("number") or issue.get("id")
        event = f"issue-{action or 'updated'}"
        title = f"Issue #{number}: {_text(issue.get('title'), 80)}"
        body = _text(issue.get("body"), 200)
        url = _text(issue.get("html_url") or url, 200)
        severity = "high" if action == "opened" else "medium"
    elif isinstance(release, dict):
        tag = _text(release.get("tag_name") or release.get("name"), 60)
        event = f"release-{action or 'published'}"
        title = f"Release {tag}"
        body = _text(release.get("body"), 240)
        url = _text(release.get("html_url") or url, 200)
        severity = "high"
    elif commits or ref:
        branch = re.sub(r"^refs/heads/", "", ref)
        event = "push"
        title = f"Push to {branch or 'repository'} ({len(commits)} commit{'s' if len(commits) != 1 else ''})"
        body = _text((commits[0] or {}).get("message") if commits else "", 200)
        severity = "medium"
    elif action:
        event = f"repo-{action}"
        title = f"{project or 'repository'} {action}"
    else:
        event = "gitea-event"
        title = project or "Gitea event"

    return {
        "source": "gitea",
        "event": event,
        "severity": severity,
        "title": title[:160],
        "body": body,
        "project": project,
        "actor": actor,
        "url": url,
    }
