# P010 验收记录（offline）

## 查重（2026-12-27）
- 实时 gh repo list ThingsPanel --limit 400 --json name,description,url：252 个仓。名称/说明搜索 DSMR/P1 meter/Homey Energy Dongle 无专属匹配，gh search prs --owner ThingsPanel --state open DSMR 与 P1 meter 均返回 []。
- 本机 /Volumes/KIOXIA/code 无 DSMR/Homey 专属仓；先查重后新建一个独立本地仓。
- 正式资源中心公开增量 GET https://r.thingspanel.cn/api/market/plugins 返回 code=0,data=[]。未发现公开增量插件，不保证旧内置/私有租户无该配置。P001 仅 HTTP GET，不读取 raw TCP/WS P1；复用服务 SDK。
- 两任务均免费，固定 evcc 模板无赞助要求，MIT 参考许可证保留，独立实现。无厂商云与生产设备操作。

## 两种型号的模拟验证
- TestTCPReplay：模拟网关分块 DSMR telegram；生产 TCP 采集器 DNS、允许列表、超时、CRC 与 OBIS 解析。净功率 -125W，电量3.5kWh，真零与缺相独立。
- TestHomeyWebsocketReplay：本地 /ws 分 text/binary 两消息；生产流拼接和同一解析路径。
- TestCRCAndMapping：CRC 标准 vector、错误帧丢弃、错误单位/NaN/冲突重复拒绝、长度上限、设备身份稳定。
- TestSDKDiscoveryAndForm：SDK 真 HTTP 健康、表单、发现、分页、标识与输入隐私、控制拒绝。
- TestMockPlatformLifecycle：模拟平台 ServiceAccessList 托管身份，设备 token 独立、远端覆盖拒绝、故障离线、恢复、轮换、解绑旧 worker 停止。
- TestLocalMQTTWire：临时独立 loopback Mosquitto，生产 worker 发出真零、净负功率、采样时间与在线状态；不等于真实平台 ACL。

实际测试命令结果见 test-results.txt。

## 验收状态
- 本地代码及提交：完成。
- 源证据及模拟测试：两个型号通过；样本完全人工构造，不是真机数据。
- 平台验收未执行：需隔离 ThingsPanel 真租户、安装器签名、服务注册、表单渲染、认证、TLS/网络 ACL、轮换与历史落库。
- 真机验收未执行：需 DSMR P1-to-LAN 与 Homey Energy Dongle 真机、各型号/固件、不同 DSMR 版本、单/三相、长时间采样、网关连接限频。
- 发布未执行：无镜像推送、远端创建/提交、市场投稿、生产部署或控制。SDK v1.1.0 明确授权见 licenses/sdk/。第一方公开代码仓授权不代表指定开源许可证；实际构建架构和 registry digest、平台验收以及正式发布另行记录。
