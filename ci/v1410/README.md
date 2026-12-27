# 独立 Linux 平台验收（P010）
本目录使用 P001 已验证的 Linux 原生准备流程（ThingsPanel/ThingsPanel HTTP Poll 验收源码提交 52aa135），独立适配 P010 双传输模拟器。仅通过 GitHub Actions 手工运行触发，使用一次性 Ubuntu 24.04 X64 runner、独立 Compose 项目、官方 v1.4.10 固定提交（后端 API v1.4.9）、官方签名的 AMD64 Agent、runner 独立临时签名目录和本地镜像，不推送镜像或发布市场，也不访问客户设备。
- TCP 1502、WebSocket 8080，使用同一隔离模拟器 IP 的精确 /32 allowlist，两份不同设备哈希标识；不同原始发现标识与平台命名空间设备号分离。
- 验收实际安装 enabled、真实租户设备绑定、发现 is_bind、当前值、历史值、在线状态，再切换模拟器 recovery 值验证新值和历史，最后逐个删除本次创建的设备并检查未绑定。
- 只有固定阶段结论、安装状态及校验后的非敏感摘要进入 artifact；私有日志和临时凭据销毁。没有平台成功运行记录之前，不得宣称平台测试通过。实际物理电表和正式发布不在本流程范围内。

首轮实际运行 https://github.com/ThingsPanel/thingspanel-connector-dsmr-local/actions/runs/52158747066（3d8c99c）：官方安装 enabled、实际绑定、TCP 发现绑定与当前值通过；历史查询失败。该运行仍保留为未验收通过证据。对照 pinned v1.4.9 /telemetry/datas/history 接收 Unix 秒并在服务层乘 1000 的实现，修复请求范围为 Unix 秒；下一次运行独立验证，并将固定 FAIL_GATE 名称纳入公开证据，不将首次失败改写为通过。
