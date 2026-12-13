# 六节点机器人控制器

[产品清单](product.json)定义独立镜像。Linux 运行控制和故障注入程序，ESP32-S3 的 ESP-IDF 5.5.6 工程在上行与下行间转发，H743 运行 FreeRTOS 底盘任务，G071 管理默认低电平的电源输出，左右 G474 各拥有一套电机环路。每个节点有独立目标和资源域。左右镜像的节点身份必须不同。

## 在隔离目录重建

准备 [SDK](../../docs/guides/sdk-install.md)、Arm GNU Embedded、Renode、ESP QEMU 和 Linux C 编译器。按 [上游组件说明](../../examples/ecosystem/README.md)取得与锁匹配且有权本地使用的缓存。`REGISTRY` 指向组件缓存，不能指向 SDK 安装目录。运行以下命令后检查 `report.json`、`build/product.lock`、产品 ZIP 和 `development-update`。

```sh
out=$(mktemp -d)
python3 engineering/ci/ci/replay-stm32-robot.py --registry "$REGISTRY" --out "$out/replay"
python3 xplat.py verify --product "$out/replay/consumer/product.json" \
    --out-dir "$out/replay/build" --archive "$out/replay/build/stm32-robot-controller-0.7.0.zip"
```

重放从锁恢复 Nexus CRC、XLink Compact 与 Universal Boot 工具，逐个执行节点并核对整包。两个电机应用的向量地址为 `0x08010200`。首个分区保留 512 字节给 UFI1 封套，映像止于第一个 bank 末端以内。第二个 bank 的暂存区从 `0x08044000` 开始，容量 208 KiB。工具用临时工程身份签封包内两个 BIN、复验载荷和链接地址并拒绝篡改。签封测试独立于可重复构建的产品 ZIP。没有执行实物写入、激活、回滚或生产签名。

## 停止与状态确认

UART2 上行 115200，UART1 下行 9600。R/1 仍用 Link v1 帧、20 字节载荷、XLink Compact 编解码和 Nexus CRC。节点身份、会话、票据与应答语义归本产品所有。网关和 Linux 共用 [drive_matches](protocol/drive.c)。同一总线最多有一个待确认事务。

| 阶段 | 可观察事实 |
|---|---|
| 请求停止 | Linux 记下节点、会话、当前票据、新序号和发送时刻。允许 STOP 抢占其他事务。被抢占的结果失效，目标当前状态未知。 |
| 命令送达 | 节点收到完整有效的寻址 STOP 即撤销需求。过期、无编号或重复的 STOP 也禁能，但不产生确认。网关完成转发不能证明送达。 |
| 本地禁能 | 已接受的 STOP 推进票据与序号。执行端须确认软件输出已关闭、需求为零、状态为 OFFLINE 或 TRIPPED，才能发送 STOPPED。禁能失败不签发 STOPPED。 |
| 应答与状态 | 网关和 Linux 分别核对待处理事务、节点、会话、序号、递增票据、应答类型及节点状态。STOPPED 值为 6。普通 REPORT、过期、重复或不相符的回复均不能确认停止。TRIPPED 仍需恢复。 |
| 丢包与重试 | 250 ms 失效，缺少有效观测时保留未知。每次重试重新编号。若原命令已执行而应答丢失，票据已变，需重连。无有效续期 600 ms 节点撤销需求，Host 的历史报告也失效。 |

CONNECT 使用非零新会话与零票据。会话按 16 位、命令序号按 32 位无符号串行半区比较。节点票据从热复位序号左移 16 位开始，每次接受命令加一并跳过零。重连须丢弃旧事务，先回 READY，再分别 ARM 和 DRIVE。旧固件无法确认新增 STOPPED，部署时应一起更新六个节点。启动世代只保存在 `.noinit`，无法跨断电保证唯一。冷启动、监督程序重启或身份即将复用时，接入方须清空在途帧并提供未复用的会话。该条件未满足时不能沿用已有观测或据此恢复运行。

## 故障锁存和恢复

- G474 参考参数使用原始 ADC 计数，设定值低于 1024，租期 80 个 PWM 周期。首次驱动请求即使被拒于过流也保留其有效阈值。达到或超过阈值即撤销租期并清零占空比，后续请求不能改大阈值解除故障。
- 过流恢复要求连续四个有效采样周期、Break 释放、电流严格低于锁存阈值。重复越限、错时采样或 Break 会重新计数。没有阈值的过流锁禁止清除。ADC 或 DMA 故障须关闭并重新初始化设备。
- 健康采样不会自动清锁。只有显式新 CONNECT 才可在禁能状态请求恢复。条件未满足则维持 TRIPPED。清锁后仍要重新 ARM 和 DRIVE。STOP、失联、重复连接或旧票据都不能代替恢复。复位后默认禁能，重新采样并验证首次驱动请求。参见[实时控制](../../docs/guides/stm32-runtime-devices.md)。

## 联合软件执行与实物边界

重放脚本将 [Host 和网关](simulation/main.c)、四份隔离的[节点执行代码](endpoint/endpoint.c)和两份 G4 环路状态接到同一软件总线。调度时钟、UART 和设备寄存器由[软件夹具](../../tests/device/cube/robot_joint.c)代替。报告的 `joint` 字段记录双轴正向采样、旧会话和丢包、输出写失败、超时重试、重启、持续过流及恢复。该层与按镜像执行的模型测试单独记录。

S3 模型验证启动与可观测 UART，STM32 模型只检查各自可观测的程序状态。QEMU 的第二路串口与外部多点总线没有构成完整电气链路。同一条下行总线需要可仲裁的外部收发与方向控制，禁止直接并接多个推挽输出。台架验证须先隔离功率级，确认极性、限流、硬件关断、时钟、传感和通信，再按授权逐项测试。模型结果不授予实物运行资格。
