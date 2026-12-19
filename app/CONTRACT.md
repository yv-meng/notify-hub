# Notify Hub 契约（v1）

## 1. 为什么

TOS 没有应用事件总线/通知 API；已上架应用（Gitea、Wekan、PocketBase、Uptime Kuma、changedetection.io）各自有 webhook，但用户要逐应用配置、逐通道重复对接。Notify Hub 做"事件归一化 → 路由 → 去重 → 投递审计"这一层。

**非目标**：不做告警规则引擎（交给 n8n）、不自动修复、不存储业务数据。

## 2. 是什么

Deb 单包，`.sock` 模式。输入是各应用 webhook，输出是 gotify / ntfy / 通用 webhook / SMTP。配置页走 TOS 认证。

## 3. HTTP 契约

| 方法 | 路径 | 认证 | 说明 |
|---|---|---|---|
| GET | `/`、`/notify-hub/` | 无 | `{app, status, adapter}` |
| GET | `/api/health` | 必需 | `{ok, app, upstream}` |
| GET | `/api/audit?limit=N` | 必需 | 最近事件与投递记录 |
| GET | `/api/config` | 必需 | 配置 JSON |
| POST | `/api/config` | 必需 | 更新 `channels`、`webhook_token`、`quiet_hours`、`dedup_seconds` |
| POST | `/api/webhook[/<source>]` | 可选 token | 事件入口 |

`source` 取值：`gitea`、`wekan`、`pocketbase`、`uptime-kuma`、`changedetection`、`generic`。缺省时按 payload 形状推断（含 `repository` → gitea；含 `heartbeat`/`monitor` → uptime-kuma）。

Token：配置了 `webhook_token` 时，必须带 `X-Webhook-Token`，否则 401 且记录 `kind=webhook, event=rejected`。

## 4. 事件 schema（冻结 v1）

```json
{
  "source": "gitea",
  "event": "gitea-opened",
  "severity": "medium",
  "title": "awa/demo opened",
  "body": "",
  "project": "awa/demo",
  "actor": "awa",
  "url": "",
  "fingerprint": "3f2a...",
  "ts": "2026-12-14T03:00:00+0800"
}
```

- `severity`：`low` / `medium` / `high` / `critical`；来源字段 `severity|priority|level` 归一化。
- `fingerprint`：`sha1(source|event|title|project)[:16]`，用于去重。
- 审计条目：`kind=webhook`（原始事件）+ `kind=delivery`（每个通道结果）。
- 不记录 webhook token、通道密码等敏感字段。

## 5. 通道 schema

```json
{
  "channels": [
    {"type": "gotify", "name": "nas-gotify", "url": "http://127.0.0.1:8070", "token": "..."},
    {"type": "ntfy", "name": "phone", "url": "http://127.0.0.1:8080", "topic": "alerts", "token": ""},
    {"type": "webhook", "name": "n8n", "url": "http://127.0.0.1:5678/webhook/notify", "headers": {}},
    {"type": "smtp", "name": "mail", "host": "smtp.example.com", "port": 587, "user": "", "password": "", "from": "nas@example.com", "to": ["admin@example.com"], "tls": true}
  ],
  "webhook_token": "",
  "quiet_hours": {"start": "23:00", "end": "07:00"},
  "dedup_seconds": 300
}
```

通道可选过滤：`sources: ["gitea"]`、`min_severity: "high"`。

## 6. 投递语义

- **同步**：webhook 请求内完成投递，单通道超时 6 秒（SMTP 8 秒）。
- **失败不重试**：结果写入 delivery 审计；重试由上游 webhook 机制或 n8n 负责。
- **去重**：同一 fingerprint 在 `dedup_seconds`（默认 300）内只投递一次，返回 `{"channel":"dedup","skipped":true}`。
- **静默时段**：`quiet_hours` 内非 `critical` 事件不投递，返回 `{"channel":"quiet-hours","skipped":true}`。
- **隔离**：单通道失败不影响其他通道。

## 7. 安全边界

能碰：自己的 data/logs/socket、出站 HTTP/SMTP。
不能碰：其他应用、系统目录、docker.sock、提权。
不存储：通道 token 只存本地 `data/config.json`（600，属主应用用户）；审计不写 token。

## 8. 版本策略

- 应用 `1.0.0`；事件 schema/通道 schema 新增字段 → MINOR；改语义或删除 → MAJOR。
- 适配器（gitea/uptime-kuma 等解析）属于事件归一化逻辑，变更需在 CHANGELOG 标注并重跑测试。

## 9. 测试计划

### 9.1 本地（`test_notify_hub.py`，已过 8/8）

| # | 断言 |
|---|---|
| 1 | socket 出现 |
| 2 | 无通道时事件接收 + 审计 |
| 3 | 配置 webhook 通道成功 |
| 4 | 事件投递到 mock 且 payload 含项目名 |
| 5 | 相同事件第二次被 dedup |
| 6 | 配置 token 后无 token → 401 |
| 7 | 带 token → 200 |
| 8 | 审计包含 delivery 与 source |

### 9.2 真实 deb S4

安装、启动、认证 401/200、webhook（gitea payload → `gitea-opened`）、ui_bundle、卸载清理。已通过。

### 9.3 回归触发条件

事件 schema、通道 schema、去重/静默逻辑、token 校验任一变更 → 重跑 9.1 + 9.2。
