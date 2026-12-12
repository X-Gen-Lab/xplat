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

## 通信和故障边界

上行 UART2 为 115200，下行 UART1 为 9600。控制请求和应答采用 Link v1 帧，业务载荷 20 字节。重连建立会话，ARM 与 DRIVE 分开，失联、停止或过期应答不得维持驱动。电机还受采样、Break、DMA 和本地周期租期约束。STOP 保留故障锁，恢复要重新连接并显式使能。控制时基与互锁见[实时控制](../../docs/guides/stm32-runtime-devices.md)。

Linux 软件在环覆盖协议、转发和故障恢复。S3 模型验证启动与可观测 UART，STM32 模型只检查各自可观测的程序状态。QEMU 的第二路串口与外部多点总线没有构成完整电气链路。同一条下行总线需要可仲裁的外部收发与方向控制，禁止直接并接多个推挽输出。台架验证须先隔离功率级，确认极性、限流、硬件关断、时钟、传感和通信，再按授权逐项测试。模型结果不授予实物运行资格。
