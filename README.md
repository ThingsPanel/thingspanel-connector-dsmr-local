# ThingsPanel DSMR/P1 本地电表连接器（P010）

TP-819-v2 第二批 P010 免费候选。将 meter/dsmr（DSMR/P1-to-LAN TCP）和 meter/dsmr-ws（Homey Energy Dongle Local API）合并为一个独立服务插件。只读采集，不支持任何控制命令。

## 两个接入方式

- TCP：配置 DSMR/P1-to-TCP 网关主机/IP 和端口，evcc 模板默认参考端口 1502（不是 Modbus，实际端口由网关决定）。
- Homey Energy Dongle：设备所有者在 Homey App 的高级设置启用 Local API。填主机/IP，选择 ws（默认80端口，固定 /ws）。wss 使用系统 CA 正常验证证书，默认443；不代表具体 Homey 固件提供 TLS。
- 解析带 CRC 的 DSMR 4/5 风格 P1 电量 telegram，严格校验 CRC-16/ARC；拒绝错误/不完整帧。未验证无 CRC DSMR2/3、加密或非标准封装；不处理直接物理串口、DTR、mDNS、气/水/热等 M-Bus 数据。
- 每个绑定定期连入一个已授权端点，读取一个有效 telegram 后关闭，间隔和失败退避后重新连接。默认采样周期10秒，不保证每秒 telegram 都留存。失败不输出虚构零值，成功后恢复；同一物理表只绑定一次，连接频率由运维和网关能力决定。

## 设备绑定及安全

VCRT 接入点填写 transport、host、port（空则按 transport 默认）、timeout_seconds（1–60，默认15）、interval_seconds（1–3600，默认10）。CFG 的 remote_id 由生产解析器读取实际有效 telegram 后发现并绑定。优先使用电表设备标识 0-0:96.1.1 的 SHA-256 截断值，缺少时采用 endpoint 哈希；换端点或硬件后需重新发现。原始序号不返回/上报。设备改变导致标识不匹配时拒绝旧绑定遥测。

平台托管身份与设备 MQTT username 独立；上游本地 API 无虚构密钥，设备所有者必须开启和授权访问。启动/周期/通知时对账，凭据失效时取消绑定，解绑/更新等待旧 worker 停止再继续。reconciliation 仅允许 per-device protocol_config 提供 remote_id，不能覆盖租户接入点地址。

运营者设置 DSMR_ALLOWED_CIDRS（逗号分隔）。托管模式必须有明确允许列表，拒绝 /0、link-local、未指定和组播目标，DNS 解析后验证所有地址；无后端本地模式默认 loopback。生产须另外校验租户级网络隔离，不能视进程级 allowlist 为多租户 ACL。仅访问已授权设备。

## 安装

使用 Connector Kit service-go 和 SDK v1.1.0。device-connector.yaml 和 plugin-catalog-entry.example.json 为候选清单，镜像引用/镜像 ID 必须换成真实产物，签名目录另行核验。

- CONNECTOR_SERVICE_IDENTIFIER=dsmr-local
- CONNECTOR_INSTANCE_ID（平台分配）
- THINGSPANEL_BACKEND_URL、TP_PLUGIN_RUNTIME_TOKEN 或 token file（托管身份）
- TP_MQTT_BROKER（设备 MQTT 凭据独立由平台提供）
- DSMR_ALLOWED_CIDRS（运维批准的目标 IP/CIDR）
- SERVICE_SYNC_INTERVAL（默认为60s，最小5s）

examples/ 中两个接入点为 TEST-NET 占位，不能当作实际设备使用。

## 字段映射（数值）

| OBIS | ThingsPanel 标识 | 单位 |
|---|---|---|
| 1-0:1.7.0 / 2.7.0 | power_import_w / power_export_w | W（kW ×1000） |
| 1-0:1.8.0 / 2.8.0 | energy_import_kwh / energy_export_kwh | kWh |
| 1-0:1.8.1/.2 / 2.8.1/.2 | energy_import_t1_kwh / energy_import_t2_kwh / energy_export_t1_kwh / energy_export_t2_kwh | kWh |
| 1-0:31.7.0 / 51.7.0 / 71.7.0 | current_l1_a / current_l2_a / current_l3_a | A |
| 1-0:32.7.0 / 52.7.0 / 72.7.0 | voltage_l1_v / voltage_l2_v / voltage_l3_v | V |
| 1-0:21.7.0 / 41.7.0 / 61.7.0 | power_import_l1_w / power_import_l2_w / power_import_l3_w | W |
| 1-0:22.7.0 / 42.7.0 / 62.7.0 | power_export_l1_w / power_export_l2_w / power_export_l3_w | W |

缺总值时仅全三相功率/两档电量都存在才求和；power_net_w 和 power_net_{l1,l2,l3}_w 为进口减出口，仅两方向存在时输出。真0保留，缺字段不补0，非法单位/非数字/冲突已知字段拒绝。observed_at 为连接器校验样本的 UTC RFC3339 时间，不是电表原生或账单时间。

## 测试与运行

```sh
go test -count=1 -v ./...
go test -race -count=1 ./...
go vet ./...
go build ./...
CONNECTOR_SERVICE_IDENTIFIER=dsmr-local CONNECTOR_INSTANCE_ID=offline-demo \
  CONNECTOR_LISTEN_ADDR=127.0.0.1:19001 go run .
curl http://127.0.0.1:19001/health
curl http://127.0.0.1:19001/api/v1/form/config
```

测试只创建 loopback TCP/WS 模拟器、模拟平台 API、独立 Mosquitto（若安装）。未触及生产租户/容器。见 [验收记录](docs/acceptance.md)。Dockerfile 为候选构建入口，未推远端。

## 参考证据

- [Netbeheer Nederland DSMR 5.0.2 P1 Companion Standard](https://www.netbeheernederland.nl/sites/default/files/2024-02/dsmr_5.0.2_p1_companion_standard.pdf) 第6、7章 CRC/OBIS/单位。
- [Athom Homey Energy Dongle Local API](https://support.homey.app/hc/en-us/articles/18985951863452-Homey-Energy-Dongle-Local-API) 设备启用权限、WebSocket 原始电表数据。
- evcc 固定提交 458a0261dd771587cf944ce4dc2971eade9f9942：[DSMR 模板](https://github.com/evcc-io/evcc/blob/458a0261dd771587cf944ce4dc2971eade9f9942/templates/definition/meter/dsmr.yaml)、[Homey 模板](https://github.com/evcc-io/evcc/blob/458a0261dd771587cf944ce4dc2971eade9f9942/templates/definition/meter/dsmr-ws.yaml)、[DSMR 参考](https://github.com/evcc-io/evcc/blob/458a0261dd771587cf944ce4dc2971eade9f9942/meter/dsmr.go)、[OBIS 参考](https://github.com/evcc-io/evcc/blob/458a0261dd771587cf944ce4dc2971eade9f9942/meter/obis/obis.go)。独立编写事实映射；参考与依赖许可见 licenses/。

## 1.0.1 原版目录兼容性测试候选（非正式发布）

仅测试独立分支，不改变已审批 1.0.0 镜像或正式目录。按原版打包器要求使用 UID/GID 65534:65534，运营方必须显式填写 DSMR_ALLOWED_CIDRS 精确批准的设备目标 CIDR，无默认值、拒绝 /0，未配置时不启动托管插件。隔离实验台经官方 API 显式提供 fixture CIDR，非生产默认配置。Go 业务源代码不变。正式目录白名单扩展、签名与平台发布须另行验证。
