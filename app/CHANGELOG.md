# notify-hub CHANGELOG

## 1.0.2 (2026-12-19)

- chore: point help/official to the dedicated repository https://github.com/yv-meng/notify-hub


## 1.0.0 (2026-12-14)

- 初始发布：`/v2/proxy/notify-hub/api/webhook/<source>` 事件入口。
- 事件归一化：gitea、wekan、pocketbase、uptime-kuma、changedetection、generic。
- 通道路由：gotify、ntfy、webhook、SMTP；支持 `sources` 与 `min_severity` 过滤。
- 去重：`fingerprint` + `dedup_seconds`（默认 300 秒）。
- 静默时段：`quiet_hours`，critical 事件不受限。
- 安全：可选 `webhook_token`；配置页走 TOS Cookie + X-Csrf-Token。
- 审计：webhook 与 delivery 两类 JSONL 记录，2MB 轮转。
- 测试：本地 socket 8/8、真实 deb S4 全过、S3 0 警告。
