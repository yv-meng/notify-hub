# Notify Hub

TOS 7 Deb 应用（iframe / .sock）：notify 的 TOS 认证网关、访问审计与 webhook 事件入口。

## 集成点

- 健康检查：`GET /api/status` 探测上游（默认 ``）
- 事件入口：`POST /v2/proxy/notify-hub/api/webhook`（配置到 notify 的 outgoing webhook）
- 审计：`GET /api/audit`，记录访问与 webhook 事件（JSONL，2MB 轮转）
- 投递统计：`GET /api/stats`（webhook 数、拒绝数、严重级分布、各通道 ok/fail/skipped 汇总）
- 通道健康：`GET /api/channels` 探测各通道（webhook/gotify/ntfy URL、SMTP TCP）；`POST /api/test` 发送测试事件并返回投递结果
- 认证：平台 `Cookie` + `X-Csrf-Token`（缺失返回 401）

## 构建与提交

```bash
python3 tos-apps/gateway-kit/generate.py --app=notify-hub
# 产物：tos-apps/notify-hub/（4 文件 + DEBIAN + bin + webui.bz2）
```

## 权限与运行时清单

| 权限/路径 | 用途 |
|---|---|
| Unix socket `/var/api/notify-hub.sock` | 平台代理 |
| `/usr/local/notify-hub/data` | 配置与审计日志 |
| User `notify-hub` | 隔离运行 |
| Shared Folder: None | 不使用共享文件夹 |

Privacy Policy: https://github.com/yv-meng/tos-privacy
