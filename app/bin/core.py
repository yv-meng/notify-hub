"""gateway-kit core：TOS .sock 认证、审计、CORS、健康检查与 webhook 入口。

被生成的应用通过 bin/<appid> 启动：core.run(app_config)。
"""

from __future__ import annotations

import json
import os
import socket
import socketserver
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, urlparse

MAX_AUDIT = 500
AUDIT_FILE_LIMIT = 2 * 1024 * 1024


class GatewayState:
    def __init__(self, app: str, data_dir: Path, adapter):
        self.app = app
        self.data_dir = data_dir
        self.adapter = adapter
        self.audit_path = data_dir / "audit.log"
        self.config_path = data_dir / "config.json"
        self.audit: list[dict] = []
        data_dir.mkdir(parents=True, exist_ok=True)
        if not self.config_path.is_file():
            self.save_config({"upstream": "", "events": []})

    def load_config(self) -> dict:
        try:
            return json.loads(self.config_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"upstream": "", "events": []}

    def save_config(self, config: dict) -> None:
        self.config_path.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def record(self, entry: dict) -> None:
        self.audit.append(entry)
        if len(self.audit) > MAX_AUDIT:
            del self.audit[: len(self.audit) - MAX_AUDIT]
        try:
            if self.audit_path.is_file() and self.audit_path.stat().st_size > AUDIT_FILE_LIMIT:
                self.audit_path.replace(self.audit_path.with_suffix(".log.1"))
            with self.audit_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            pass


def probe(url: str, timeout: float = 3.0) -> dict:
    started = time.time()
    if not url:
        return {"url": "", "ok": False, "status": 0, "error": "not_configured", "ms": 0}
    try:
        request = urllib.request.Request(url, method="GET", headers={"User-Agent": "gateway-kit/1.0"})
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return {"url": url, "ok": True, "status": response.status, "ms": int((time.time() - started) * 1000)}
    except urllib.error.HTTPError as exc:
        return {"url": url, "ok": True, "status": exc.code, "ms": int((time.time() - started) * 1000)}
    except Exception as exc:  # noqa: BLE001
        return {"url": url, "ok": False, "status": 0, "error": type(exc).__name__, "ms": int((time.time() - started) * 1000)}


def _read_audit_records(state, max_lines: int = 2000) -> list[dict]:
    records: list[dict] = []
    try:
        for line in state.audit_path.read_text(encoding="utf-8", errors="replace").splitlines()[-max_lines:]:
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if isinstance(item, dict):
                records.append(item)
    except OSError:
        pass
    return records


def collect_stats(state) -> dict:
    records = _read_audit_records(state)
    webhooks = 0
    rejected = 0
    by_severity: dict[str, int] = {}
    deliveries: dict[str, dict] = {}
    totals = {"ok": 0, "fail": 0, "skipped": 0}
    last_event = ""
    for record in records:
        kind = record.get("kind")
        if kind == "webhook":
            if record.get("event") == "rejected":
                rejected += 1
                continue
            webhooks += 1
            severity = str(record.get("severity") or "medium")
            by_severity[severity] = by_severity.get(severity, 0) + 1
            last_event = str(record.get("ts") or last_event)
        elif kind == "delivery":
            for item in record.get("results") or []:
                if not isinstance(item, dict):
                    continue
                channel = str(item.get("channel") or "unknown")
                stat = deliveries.setdefault(channel, {"ok": 0, "fail": 0, "skipped": 0})
                if item.get("skipped"):
                    stat["skipped"] += 1
                    totals["skipped"] += 1
                elif item.get("ok"):
                    stat["ok"] += 1
                    totals["ok"] += 1
                else:
                    stat["fail"] += 1
                    totals["fail"] += 1
    return {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "webhooks": webhooks,
        "rejected": rejected,
        "by_severity": by_severity,
        "deliveries": deliveries,
        "totals": totals,
        "last_event": last_event,
    }


def _probe_channel(channel: dict) -> dict:
    ctype = str(channel.get("type") or "").lower()
    label = str(channel.get("name") or ctype or "channel")
    started = time.time()
    if ctype == "smtp":
        host = str(channel.get("host") or "")
        port = int(channel.get("port") or 587)
        if not host:
            return {"name": label, "type": ctype, "ok": False, "error": "missing host", "ms": 0}
        try:
            with socket.create_connection((host, port), timeout=3.0):
                pass
            return {"name": label, "type": ctype, "ok": True, "ms": int((time.time() - started) * 1000)}
        except OSError as exc:
            return {"name": label, "type": ctype, "ok": False, "error": type(exc).__name__, "ms": int((time.time() - started) * 1000)}
    url = str(channel.get("url") or "").strip()
    if ctype in ("gotify", "ntfy", "webhook") and url:
        result = probe(url, timeout=3.0)
        row = {"name": label, "type": ctype, "ok": bool(result.get("ok")), "status": result.get("status", 0), "ms": result.get("ms", 0)}
        if result.get("error"):
            row["error"] = result["error"]
        return row
    return {
        "name": label, "type": ctype or "unknown", "ok": False,
        "error": "missing url" if ctype in ("gotify", "ntfy", "webhook") else "unknown type", "ms": 0,
    }


def probe_channels(config: dict) -> dict:
    channels = [c for c in (config.get("channels") or []) if isinstance(c, dict)]
    rows = [_probe_channel(channel) for channel in channels]
    reachable = sum(1 for row in rows if row.get("ok"))
    return {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "channels": rows,
        "summary": {"total": len(rows), "reachable": reachable},
    }


def make_handler(state: GatewayState, auth_disabled: bool):
    class Handler(BaseHTTPRequestHandler):
        server_version = "GatewayKit/1.0"
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):  # noqa: A003
            return

        def _send(self, status: int, payload):
            body = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            origin = self.headers.get("Origin")
            if origin:
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Access-Control-Allow-Credentials", "true")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Csrf-Token, Cookie")
            self.end_headers()
            self.wfile.write(body)

        def _authorized(self) -> bool:
            if auth_disabled:
                return True
            return bool((self.headers.get("X-Csrf-Token") or "").strip()) and bool((self.headers.get("Cookie") or "").strip())

        def _audit(self, status: int, extra: dict | None = None) -> None:
            entry = {
                "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "method": self.command,
                "path": urlparse(self.path).path,
                "status": status,
                "peer": str(self.client_address),
            }
            if extra:
                entry.update(extra)
            state.record(entry)

        def do_OPTIONS(self):  # noqa: N802
            self._send(204, b"")
            self._audit(204)

        def do_GET(self):  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path
            if path in ("/", f"/{state.app}", f"/{state.app}/"):
                self._send(200, {"app": state.app, "status": "running", "adapter": state.adapter.name})
                self._audit(200)
                return
            if not self._authorized():
                self._send(401, {"error": "unauthorized", "reason": "missing Cookie/X-Csrf-Token"})
                self._audit(401)
                return
            config = state.load_config()
            if path.endswith("/api/health"):
                upstream = state.adapter.health_url(config.get("upstream") or "")
                self._send(200, {"ok": True, "app": state.app, "upstream": upstream})
            elif path.endswith("/api/audit"):
                limit = 100
                query = parse_qs(parsed.query)
                if "limit" in query:
                    try:
                        limit = min(500, max(1, int(query["limit"][0])))
                    except ValueError:
                        pass
                self._send(200, state.audit[-limit:])
            elif path.endswith("/api/config"):
                self._send(200, config)
            elif path.endswith("/api/status"):
                self._send(200, probe(state.adapter.health_url(config.get("upstream") or "")))
            elif path.endswith("/api/stats"):
                self._send(200, collect_stats(state))
            elif path.endswith("/api/channels"):
                result = probe_channels(config)
                state.record({
                    "ts": result["generated_at"], "kind": "channels_probe",
                    "reachable": result["summary"]["reachable"], "total": result["summary"]["total"],
                })
                self._send(200, result)
            else:
                self._send(404, {"error": "not found"})
            self._audit(200)

        def do_POST(self):  # noqa: N802
            path = urlparse(self.path).path
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b"{}"
            if "/api/webhook" in path:
                source = path.split("/api/webhook", 1)[1].strip("/").split("/")[0] or "generic"
                try:
                    payload = json.loads(raw or b"{}")
                except ValueError:
                    payload = {"raw": raw.decode("utf-8", "replace")[:2000]}
                if isinstance(payload, dict):
                    payload.setdefault("_source", source)
                config = state.load_config()
                expected = str(config.get("webhook_token") or "")
                supplied = (self.headers.get("X-Webhook-Token") or "").strip()
                if not supplied:
                    query = parse_qs(urlparse(self.path).query)
                    supplied = str((query.get("token") or [""])[0]).strip()
                if expected and supplied != expected:
                    self._send(401, {"error": "invalid_webhook_token"})
                    state.record({"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "kind": "webhook", "event": "rejected", "summary": "invalid token"})
                    return
                event = state.adapter.parse_event(payload)
                state.record({"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "kind": "webhook", **event})
                forward = getattr(state.adapter, "forward", None)
                forwarded = None
                if callable(forward):
                    try:
                        forwarded = forward(state, event, payload)
                    except Exception as exc:  # noqa: BLE001
                        forwarded = [{"channel": "internal", "ok": False, "error": type(exc).__name__}]
                    state.record(
                        {
                            "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                            "kind": "delivery",
                            "event": event.get("event", "unknown"),
                            "source": event.get("source", source),
                            "summary": ", ".join(f"{r.get('channel')}={'ok' if r.get('ok') else 'fail'}" for r in forwarded),
                            "results": forwarded,
                        }
                    )
                self._send(200, {"ok": True, "event": event.get("event", "unknown"), "forwarded": forwarded})
                return
            if not self._authorized():
                self._send(401, {"error": "unauthorized"})
                self._audit(401)
                return
            if path.endswith("/api/config"):
                try:
                    payload = json.loads(raw or b"{}")
                except ValueError:
                    self._send(400, {"error": "invalid json"})
                    return
                config = state.load_config()
                config.update({k: payload[k] for k in ("upstream", "channels", "routes", "webhook_token", "quiet_hours") if k in payload})
                state.save_config(config)
                self._send(200, {"ok": True, "config": config})
            elif path.endswith("/api/test"):
                try:
                    payload = json.loads(raw or b"{}")
                except ValueError:
                    payload = {}
                if not isinstance(payload, dict):
                    payload = {}
                source = str(payload.get("source") or "test").strip().lower() or "test"
                event_payload = {
                    "source": source,
                    "event": str(payload.get("event") or "test"),
                    "severity": str(payload.get("severity") or "low"),
                    "title": str(payload.get("title") or f"Notify Hub test {time.strftime('%H:%M:%S')}"),
                    "body": str(payload.get("body") or "Channel connectivity test"),
                    "project": "notify-hub",
                }
                event = state.adapter.parse_event(event_payload)
                forward = getattr(state.adapter, "forward", None)
                forwarded = None
                if callable(forward):
                    try:
                        forwarded = forward(state, event, event_payload)
                    except Exception as exc:  # noqa: BLE001
                        forwarded = [{"channel": "internal", "ok": False, "error": type(exc).__name__}]
                state.record({
                    "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "kind": "test",
                    "event": event.get("event", "test"),
                    "summary": ", ".join(f"{r.get('channel')}={'ok' if r.get('ok') else 'fail'}" for r in (forwarded or [])),
                    "results": forwarded,
                })
                self._send(200, {"ok": True, "event": event.get("event", "test"), "forwarded": forwarded})
            else:
                self._send(404, {"error": "not found"})
            self._audit(200)

    return Handler


class ThreadingUnixServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    allow_reuse_address = True


def run(app: str, data_dir: Path, adapter, socket_path: str | None = None) -> int:
    socket_path = socket_path or f"/var/api/{app}.sock"
    auth_disabled = os.environ.get("AUTH_DISABLED", "0") == "1"
    state = GatewayState(app, data_dir, adapter)
    handler = make_handler(state, auth_disabled)

    if os.path.exists(socket_path):
        try:
            os.unlink(socket_path)
        except OSError:
            pass
    os.makedirs(os.path.dirname(socket_path), exist_ok=True)
    server = ThreadingUnixServer(socket_path, handler)
    try:
        os.chmod(socket_path, 0o660)
    except OSError:
        pass
    print(f"{app} gateway listening on {socket_path}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        try:
            os.unlink(socket_path)
        except OSError:
            pass
    return 0
