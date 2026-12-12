# XP-008 / XP-013 首板串口取证工位

本工位检验已装载参考回显固件的设备，在指定 UART、固定请求/应答节奏和观察窗口内能否处理五条 link-v1 向量。采集端支持 Linux，使用 Python 3.10+ 标准库。工具不会发出烧写、复位、升级或电源控制命令。USB 串口驱动在打开或关闭端口时可能改变控制线；若实板将 DTR 接至复位，应在工位图中注明并留出启动时间。

## 实板标识和接线

| 目标名 | 业务 UART | 波特率、格式 | 核对事项 |
|---|---|---|---|
| avr | ATmega328P PD1/TXD → 适配器 RX，PD0/RXD ← 适配器 TX | 9600，8N1 | 确认 16 MHz 时钟、熔丝、实际电源及适配器 I/O 电平 |
| g474-bare 或 g474-freertos | STM32G474RE PA2/TX → RX，PA3/RX ← TX（USART2，AF7） | 115200，8N1 | 确认同一板号、跳线及板载 ST-LINK VCP 路由。外接适配器时只使一个发送器驱动 MCU RX |
| esp32s3 | ESP32-S3 GPIO17/TX → RX，GPIO18/RX ← TX（UART1） | 115200，8N1 | 业务口与原生控制台/下载口分别记录。确认模组、板修订及引脚复用 |

所有连接使用适配的逻辑 UART 电平及共同地线。供电按板卡和工位接线图，记录电压、地线、适配器编号和实际跳线；USB 适配器的电源脚保持工位设计规定的状态。程序使用无硬件流控的请求/应答节奏。核对实际图纸和原生端口说明后操作。[AVR](../../examples/hardware/avr-link/README.md) · [G474](../../examples/hardware/g474-link/README.md) · [S3](../../examples/native/esp32s3/idf/README.md)

## 采集一份报告

1. 从[空白工位模板](../../examples/bench/serial-fixture.template.json)复制到产品私有目录。填写工位库存核准的 `target`、板壳/PCB 的 `serial`、实物 `revision`、编程/测量探针 `probe` 和固定连接配置 `fixture`。所有板级数据由工位人员现场核实。
2. 由匹配目标的授权工具烧写正确镜像，并独立读回指定地址范围。保存板号、工具型号及版本、编程器序列号、地址/长度和读回字节。AVR 的 Intel HEX 是地址化文本；与读回 Flash 作比较时，按同一地址与空洞约定还原字节。多镜像设备分角色保留装载记录。本程序只对提供的 `firmware.file`（相对于工位清单所在目录，或绝对路径）重新计算 SHA-256 并与 `firmware.sha256` 比较。芯片内的 Flash 由前述独立读回证明。
3. 建立授权台账中的“实板 ↔ 工位插座 ↔ USB-UART”的绑定。将独立台账内的 USB VID、PID、USB serial、接口号填入 `usb`。VID / PID 用四位小写十六进制，接口号用两位小写十六进制，serial 区分大小写。选填 `tty` 可额外固定内核 TTY 名。多个桥接器之间识别线序须使用实际接线记录；USB-UART 的序列号只能标识适配器。序列号缺失的桥接器无法完成该采集模式的身份核对。
4. 将固定的 `/dev/serial/by-id/...` 路径填入 `device`。可用以下第一条只读命令取得一个候选适配器的身份，与工位台账核对。通过比对后，使用第二条命令发送五个探测帧，选择一个尚未使用的报告文件名。运行时按已打开 fd 的 major/minor 查 sysfs 中最近的 USB interface 和 device，并比对所有已固定字段；随后才设置串口和发送。采集时保持目标与工位独占，预先退出串口监视器。

```sh
python3 engineering/scripts/serial_identity.py "$BENCH_UART"
python3 engineering/scripts/serial_capture.py --fixture "$BENCH_CONFIG" --output "$NEW_REPORT" \
    --settle-ms 500 --window-ms 300
```

初始观察窗口保存启动时已收到的数据。随后按原始 JSON 顺序发送五帧；坏 CRC 帧的预期是窗口内 0 octet，有效帧的完整回显须逐字节相同。固定语料 SHA-256 随报告保存。[冻结语料](../../tests/vectors/link-v1.json)

每个向量有一个独立的写截止和一个接收观察窗口；`--window-ms` 范围 10–3000，`--settle-ms` 范围 0–5000。在本地设备调用及时返回的条件下，五组串口等待总上限为 settle + 10 × window 毫秒；默认 3500 ms，另计文件、计算及系统调度。各接收阶段最多保存 4096 octet，检测到更多待读数据时停止并保存失败报告。超出窗口的迟到字节、进程被强制杀死、存储介质失败、内核驱动异常挂死不在可保证的记录范围。

报告保存申报信息、打开的 TTY 和 USB 身份、镜像摘要、语料摘要、工具摘要、UTC 起止和单调时钟相对时间。每个向量同时记录预期、实际提交给驱动的 TX octet、驱动返回的 RX octet 及逐次 I/O 的时间。窗口比对失败可继续采下一帧；中途断开/报错则保存已观测字节并标明剩余项 `not-run`。文件先暂存并同步到本地文件系统，再通过硬链接一次性发布到未用的新文件名。并发使用同一名称会被拒绝；异常退出后遗留的 .lock 应由工位人员核实进程状态后处理。工位路径需支持同目录硬链接，并具备创建文件和访问指定 TTY 的权限。

## 无板自检

在仓库根目录执行。测试把已编译的 Linux C 事件循环接到 PTY master，从 slave 运行同一采集程序；另一次独立进程故意回显 CRC 错帧，另一进程在收到首个字节后退出。还会测无响应超时、固件摘要失败、普通文件/PTY 冒充真实 USB 端口和报告保护。

```sh
python3 tests/system/test_serial_capture.py --save-synthetic-dir "$(mktemp -d)" -v
python3 -m unittest discover -s tests -t . -p test_serial_identity.py -v
```

PTY 报告显式标为 `source=synthetic-pty`；回显全部通过的报告也有 `hil_qualified=false`。合成 sysfs 正向用例核查的是 USB 定位逻辑。当前实际采集证据均来自这些软件自检。[原始报告与测试](../../engineering/records/bench/serial-pty)

## 可签收的范围

实板执行只可作为“在该连接和窗口下完成 UART 向量观测”的报告；`source=physical-port-attempt` 记录所选采集模式，还需检查 `status`、实际 USB 身份、逐项原始记录及失败字段。主机读写时间包含 USB 调度、内核缓冲和用户态延迟。MCU ISR 延迟、控制周期、栈峰值、电气波形、实际烧录与独立读回需要各自的仪器/工具和证据。资格签发方将这些材料一起审核，并按项目签发规则登记。此次没有填写实板或量产测量值。[资格工作流](qualification.md)
