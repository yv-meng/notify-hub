"""适配器注册表：每个应用一个适配器，负责健康检查 URL 与 webhook 事件解析。"""

from . import changedetection, gitea, notify, outline, pocketbase, uptime_kuma, vaultwarden, wekan

ADAPTERS = {
    "changedetection": changedetection,
    "gitea": gitea,
    "notify": notify,
    "outline": outline,
    "pocketbase": pocketbase,
    "uptime-kuma": uptime_kuma,
    "vaultwarden": vaultwarden,
    "wekan": wekan,
}

DEFAULT_ADAPTER = wekan


def load_adapter(name: str):
    return ADAPTERS.get(str(name or "").strip().lower(), DEFAULT_ADAPTER)
