# ESP Robot Gateway

网关接收电源、底盘和传感器节点的状态，检查启动号与序号，按心跳判断失联，向采集端转发遥测。Linux 与各 ESP 工程共用 [gateway.c](gateway/gateway.c) 和 [gateway.h](gateway/gateway.h)。网关不执行运动控制或安全联锁。参考范围为 Linux x86-64、ESP-IDF 5.5.6、特定板型与 QEMU 机型，未接入 ROS 2。

## 先运行 Linux 系统测试

在仓库根目录运行。需要 Linux、Python、GCC、binutils 和本地回环网络。测试会建立临时仓外工程，实际构建、测试、验证 ZIP 并运行解出的两个 ELF。

```sh
P=products/esp-robot-gateway
OUT=$(mktemp -d)
PYTHONPATH=host/src python3 -m unittest -v tests.device.test_robot_gateway \
    tests.device.test_connectivity tests.device.test_esp_services tests.system.test_esp_robot_gateway

python3 xplat.py configure --product "$P/host-system.json" --out-dir "$OUT/linux"
for op in build test package; do
    python3 xplat.py "$op" --product "$P/host-system.json" --out-dir "$OUT/linux" --locked || exit 1
done
ARCHIVE="$OUT/linux/robot-host-system-0.6.0.zip"
python3 xplat.py verify --product "$P/host-system.json" --archive "$ARCHIVE" --out-dir "$OUT/linux"
```

[系统测试](../../tests/system/test_esp_robot_gateway.py)先让采集端拒绝连接，推送同一节点的两条消息，确认重连时只发送最新值。再断开采集端，观察超时、重连、节点重启和失败升级标志。网关进程重启后应恢复配置并清空易失会话。最后让临时副本中的一个真实成员以 23 退出，检查拒绝重封包、上一版 ZIP 和独立验证回执仍可用。

手动观察时分别构建两个工程。网关在回环地址上连接 TCP 采集端，可先在该端口启动只读采集程序。

```sh
python3 xplat.py test --project "$P/host.json" --out-dir "$OUT/gateway"
python3 xplat.py test --project "$P/peer.json" --out-dir "$OUT/peer"
"$OUT/gateway/current/app.elf" config "$OUT/config.bin" 18883 3000
"$OUT/gateway/current/app.elf" serve "$OUT/config.bin"
```

在另一个终端中，令 `OUT` 指向上述临时目录，`PORT` 取网关输出 `Gateway ready port=` 右侧的数字。peer 参数依次是 UDP 端口、节点号、启动号、序号、数值、标志。

```sh
"$OUT/peer/current/app.elf" "$PORT" 2 7 19 32381 1
python3 - "$PORT" <<'PY'
import socket, sys
with socket.socket(type=socket.SOCK_DGRAM) as client:
    client.settimeout(2)
    client.sendto(b"STATUS", ("127.0.0.1", int(sys.argv[1])))
    print(client.recv(512).decode())
PY
```

- `online`、`faults`、`pending` 为节点位图，最低位对应节点 1。`invalid`、`stale`、`expired`、`restarts` 记录错误帧、重复或过期帧、失联、重启。`update_failures` 来自节点上报。
- TCP 每行一个 JSON 对象，字段为 `node, boot, sequence, value, flags`。单向采集端若回写或断开，服务将关闭该连接并重试。连接与部分写入的超时各为 2 秒，指数退避从 50 毫秒增至 2 秒。
- 每节点缓存一个最新值，`coalesced` 计数反映覆盖。中断后从完整行重发，接收端应按节点、启动号与序号去重。TCP 写入成功无法证明采集端持久化。Ctrl+C 或 SIGTERM 取消会话并释放套接字。

## 固件与模型

先按平台 SDK 指南准备 ESP-IDF 5.5.6、匹配的编译器与 Espressif QEMU。以下命令只构建或运行软件模型。切换目标时使用独立输出目录。

```sh
python3 xplat.py test --project "$P/project.json" --out-dir "$OUT/s3"
python3 xplat.py build --project "$P/project.json" --target esp32c6-idf --out-dir "$OUT/c6"
python3 xplat.py test --project "$P/tests/network.json" --out-dir "$OUT/offline"
python3 xplat.py test --project "$P/provision.json" --out-dir "$OUT/enroll"
python3 xplat.py build --project "$P/thread.json" --out-dir "$OUT/thread"
python3 xplat.py build --project "$P/ethernet.json" --out-dir "$OUT/ethernet"
```

| 入口 | 构建范围与执行边界 |
| --- | --- |
| `project.json` | 默认 `esp32s3-idf55`。还可指定 `esp32-idf`、`esp32s2-idf`、`esp32c2-idf`、`esp32c3-idf`、`esp32c5-idf`、`esp32c6-idf`、`esp32h2-idf`、`esp32p4-idf`。仅 ESP32、S3、C3 选择 UART 模型执行器。 |
| `tests/network.json` | S3 上在无 IP 接口时启动真实 ESP-MQTT，观察异步故障、离线发布、UDP 拒绝、参数检查和两轮启动停止。没有成功 TLS 握手或射频证据。 |
| `provision.json` | 需要 BLE 和 Wi-Fi。S3 使用 NimBLE、Wi-Fi Provisioning Manager 和 Security 2。空白模型验证缺少配网记录时拒绝启动。 |
| `thread.json` | H2 默认，C6、C5 可解析。要求原生 802.15.4，使用 OpenThread、IPv6、事件循环及角色变更通知。 |
| `ethernet.json` | 仅 ESP32-P4-Function-EV-Board v1.4。板上 IP101GRI 由静态绑定获得 RMII、管理、复位和时钟线路。等待 DHCP 最长 30 秒，记录状态并释放驱动。 |

后三个工程是分别构建的原生服务消费者。P4 板载 C6 若用于无线网络，需要单独的 C6 固件、主从传输和上层驱动。H2 与 P4 的网关默认保持串行路径，没有自动安装外部网卡。不要在这些网关上设置 broker，除非应用同时提供已初始化的外部 IP 接口。

### 共享业务进入固件的证据

在同一源码树中执行上文的 Linux 网关和 S3 测试后，运行以下命令。它逐项比对网关源文件、构建锁、实际翻译单元和链接图，再用 `nm` 核对 `robot_receive`、`robot_expire`、`robot_self_check` 的符号地址。

```sh
python3 "$P/tests/shared.py" "$OUT/gateway/current" "$OUT/s3/current"
```

提供 Linux 和九个 ESP 目标的各一份 `current` 目录时，加 `--complete` 强制检查完整集合。Linux 和三种 QEMU 机型必须附成功执行回执，另六个目标按构建记录单独列出。此工具核对本地可信构建，接收外部发行包时还应验证独立来源的摘要。

### 联合模型与 NVS 故障

以下脚本只接受自己构建并信任的本地镜像目录。先完成上文的 `peer.json` 和 S3 测试。设置 `S3_ROM` 指向与该 QEMU 匹配的 `esp32s3_rev0_rom.bin`。

```sh
python3 "$P/tests/uart.py" --evidence "$OUT/s3/current" --peer "$OUT/peer/current" \
    --qemu "$(command -v qemu-system-xtensa)" --rom "$S3_ROM"
python3 "$P/tests/nvs.py" --evidence "$OUT/s3/current" \
    --qemu "$(command -v qemu-system-xtensa)" --rom "$S3_ROM" \
    --generator "$IDF_PATH/components/nvs_flash/nvs_partition_generator/nvs_partition_gen.py"
```

[联合模型](tests/uart.py)在运行中的 Linux peer 与 S3 模型间逐帧转送 UDP 和 UART1 数据。它核对两端的源码散列和 ELF，验证三个节点、序号回绕、故障标志、重启和两个 400 毫秒静默窗口。[NVS 测试](tests/nvs.py)从擦空的临时 Flash 启动，同一介质再启动，随后用 IDF 工具生成不同设置。它检查自定义超时、错误 CRC、截断记录和越界超时，逐次比较完整 NVS 分区。所有操作均在临时目录中进行。

## 业务与部署契约

### 节点消息

UART1 为 115200 波特，UART0 只承载启动和诊断输出。下游每条 [Link v1](../../docs/specifications/link-v1.md) 帧携带 12 字节，大端整数。Linux UDP 使用每报文一帧的同一格式。合法帧原样回显。重复、过期或损坏的业务帧不应得到确认。短探针独立于遥测会话。

| 偏移 | 字节 | 含义 |
| --- | --- | --- |
| 0 | 2 | ASCII G、版本 1 |
| 2 | 1 | 1 电源、2 底盘、3 传感器 |
| 3 | 1 | 位 0 故障、位 1 升级失败，其余位保留为零 |
| 4 | 2 | 启动号。重启后递增，允许回绕 |
| 6 | 4 | 同一次启动中的序号，允许回绕 |
| 10 | 2 | 原始遥测字，单位由两端预先约定 |

按半区间规则判断新消息，恰好半圈视为过期。离线事件只清除在线标志，保留启动号和序号以拒绝旧帧。网关重启后这些会话重新建立。CRC 只检测传输损坏，部署网络还需要访问控制与端点认证。

### 持久化与上行

- Linux 配置文件与 NVS 命名空间 `xplat-robot` 的 `config` blob 共用八字节记录。前两字节为 G 和 1，随后是大端 uint16 超时毫秒数（100 到 60000）与端口（1 到 65535），最后为前六字节的 CRC-16/IBM-3740 大端值。Linux 同目录建临时文件、同步文件并原子改名。IDF 首次缺失时写入 3000 和 8883，提交并回读。损坏或不兼容的记录导致启动失败，不会自动清空分区。
- 同命名空间中可选 `broker` 为 DNS 主机名字串，只传主机名。缺失时网关不启动网络。若使用 Wi-Fi，先由受信任的配网流程写入 IDF 站点配置。TLS 使用证书包，部署方需保证可信时间、可验证的服务器证书和服务端授权。该工程没有内建客户凭据。
- MQTT 使用 TLS、主题 `robot/telemetry`、QoS 1，内容为 12 字节业务数据。出站队列上限 8192 字节，单次提交不超过 512 字节。入队成功不代表已交付。可选 `udp` 为数值 IPv4 字串，网络启用后向同端口附送完整 Link 帧。UDP 无保密与确认，仅适用受控网络。
- [服务接口](../../platform/providers/service/esp-network/include/xp_idf_network.h)由单一任务管理。SDK 回调只更新状态快照。拥有者至少每 100 毫秒推进一次，检查 `ip`、`broker`、`last_error`、`failures` 和 `dropped`。站点连接超时 15 秒，退避 250 毫秒至 30 秒。MQTT 自身每 5 秒重试。外部接口模式以代理连接作为 IP 可用的保守判据，关闭顺序为 MQTT、站点、共享服务。
- 配网工程读取 `xplat-enroll` 中由受信任工站单独生成的 16 字节 `salt` 和 384 字节 `verifier` blob，通过 Security 2 配对，最长等待 180 秒。已配网设备跳过配对。Thread 工程从 `xplat-robot` 的 `dataset` blob 读取原生 Operational Dataset TLV，缺失时不自行组网。材料不写入仓库、命令参数或日志。演示分区未提供量产密钥保护，量产应另行验证加密存储及设备身份流程。

### OTA 与产品发布

[分区表](partitions.csv)适用至少 4 MiB Flash，包含 64 KiB NVS、8 KiB otadata、PHY 初始化数据和两个各 0x1e0000 字节的应用槽。IDF 启动回滚已启用。网关只在业务自检、配置、设备和已配置服务的本地初始化完成后调用 `xp_idf_ota_resolve_trial`。此健康门不等待网络连接。候选写入、镜像验证和激活由 [原生 OTA 接口](../../platform/providers/native/esp-idf/ota/include/xp_idf_ota.h)执行，部署端须验证镜像授权。串口和遥测路径不接受远程刷写命令。

[六镜像产品](product.json)复用 [Robot Lab](../robot-lab/README.md) 的 AVR、STM32G474 FreeRTOS、AT89S52、STM32G474 裸机四个成员，增加 S3 和 Linux。需要各自的编译器和模型。依赖表约束构建顺序，各成员执行回执独立，旧节点固件并未接入本页遥测总线。使用与 Linux 产品相同的五步发布流程，将 `--product` 改为 `"$P/product.json"`、输出改为全新的目录、ZIP 名称改为 `esp-robot-gateway-0.6.0.zip`。交给接收方时，要从受信任渠道单独提供 SHA-256。物理射频、以太网、整车联调、功能安全和生产签名需分别取得资格。

第三方适配与本地回滚演练见[生态验证](integrations.md)。
