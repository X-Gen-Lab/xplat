# XP-006 协议共同输入与五组运行证据

本次归档冻结示例协议 `link-v1` 的五条 UART 观测输入。它们取自 simavr、Renode 和 ESP32-S3 QEMU 已有的探针，受测设备继续使用归档工件。共同核心为 `platform/components/adapters/link-v1/src/xplat_link.c`，SHA-256 为 `60b916faf757721c91e9d09b3208ea6721d9b9fb98970a5c684a912447d72ef9`。历史产品 xgen-link 的互操作性在 XP-007 单独追踪。

## 冻结的输入

机器可读文件包含有序的 `id`、线路字节 `wire` 和期望解码负载 `payload`。其中 null 表示坏 CRC，空字符串表示成功收到了零长度帧。向量文件的 SHA-256 为 `884654434060591c28248e819857b27318f1ee251bbcfc064db74be316624aec`。[link-v1.json](../../tests/vectors/link-v1.json)

| 顺序及 ID | 线路 octet | Host 解码器预期 | 设备串口预期 |
|---|---|---|---|
| 1. bad-empty-crc | 7e 00 e1 f1 7e | BAD_FRAME | 观测窗口内 0 octet |
| 2. empty | 7e 00 e1 f0 7e | FRAME，负载为空 | 原样回显 5 octet |
| 3. escaped | 7e 02 7d 5d 7d 5e 43 a0 7e | FRAME，负载 7d 7e | 原样回显 9 octet |
| 4. bad-abc-crc | 7e 03 61 62 63 82 cb 7e | BAD_FRAME | 观测窗口内 0 octet |
| 5. abc | 7e 03 61 62 63 82 ca 7e | FRAME，负载 61 62 63 | 原样回显 8 octet |

CRC-16/IBM-3740（CCITT-FALSE）的 poly=0x1021、init=0xFFFF、refin=false、refout=false、xorout=0。校验覆盖解码后的长度 octet 与负载 octet，高字节先传输。通过的帧含末尾定界符。坏帧之后继续输入有效帧，用于检验接收状态机的恢复。

## 五组证据卡

容量单位均为 C 八位字节，指应用层接收负载与编码输出数组。平台总 RAM、驱动缓冲区、栈高水位及连续线速吞吐量须分别量测。表中“已过”只记录该行所列入口和工件。各 MCU 的物理板 UART 实测项仍为 0/5。

| 目标、运行环境 | 入口、执行上下文及触发 | RX / TX 容量 | 共同向量已过 | 该入口尚未跑 | 原始记录 |
|---|---|---:|---|---|---|
| Linux x86-64，原生 Host 进程 | GCC 编译公共源及测试桩，通过 stdin 喂 octet、直接读取解码事件和再编码结果。另测五帧连续输入 | 桩 255 / 518；host_demo 为 3 / 16 | 1–5 | 无 | [Host 五向量](../../engineering/records/host/protocol-golden.txt) |
| ATmega328P，裸机，simavr 1.6 | 16 MHz 模型、USART0 9600 8N1；共享 JSON 在同一归档 ELF 的连续会话中按序注入 | 16 / 40 | 1–5 | 无 | [五向量连续回放](../../engineering/records/avr/simavr-golden.txt) · [原三向量复跑](../../engineering/records/avr/uart-replay.txt) · [归档和契约测试](../../engineering/records/avr/measurement.txt) |
| NUCLEO-G474RE，裸机，Renode 1.17.1 | USART2 轮询，模型启动后逐 octet 注入，每个间隔 1 ms 模型时间，末尾再运行 2 ms 后核对完整捕获 | 32 / 80 | 1–5 | 无 | [双镜像逐帧记录中的 bare](../../engineering/records/g474/renode-golden.txt) |
| NUCLEO-G474RE，FreeRTOS，Renode 1.17.1 | USART2 RX 中断通知静态任务，任务上下文解析、回显；相同注入间隔和观测窗口 | 32 / 80 | 1–5 | 无 | [双镜像逐帧记录中的 freertos](../../engineering/records/g474/renode-golden.txt) |
| ESP32-S3，ESP-IDF 5.4.2，Espressif QEMU | 按 flasher_args 还原 Flash。原生 Bootloader 进入 app_main 后，UART1 任务阻塞读字节；坏帧超时观测 400 ms，有效 echo 单次读超时 3 s | 32 / 72，另有 1,024 B 驱动 RX | 1–5 | 无 | [QEMU 逐帧记录](../../engineering/records/esp32s3/qemu-golden.txt) · [目标构建来源](../../engineering/records/esp32s3/README.md) |

MSP430 候选单列为目标对象编译证据。16 位 ABI 接收状态 10 B；固件链接、模型执行、串口或实板验证均待开展，共同向量执行计数为 0/5。[目标对象与测量](../../engineering/records/msp430/README.md)

## 复现

从工程根目录执行。Host 只需 GCC 与 Python 标准库；模型验证分别要求 Renode 1.17.1、Espressif QEMU esp_develop_9.0.0_20240606 或 simavr 1.6。三个 MCU 入口均可回放已有工件。

```sh
python3 tests/device/test_link_vectors.py -v
python3 platform/providers/bsp/stm32g474/model/check_uart.py --renode renode --vectors tests/vectors/link-v1.json
python3 platform/providers/native/esp-idf/tests/qemu_probe.py --qemu qemu-system-xtensa \
  --evidence engineering/records/esp32s3 --vectors tests/vectors/link-v1.json
make -C examples/hardware/avr-link golden-sim
```

Host 测试逐项比较 C 解码事件、负载和再编码结果。Renode 和 QEMU 比较串口输出，记录仿真探针观察到的行为；超时表示有限窗口内没有输出。AVR 的 golden-sim 入口将共享 JSON 送入模拟 USART0，并检验归档 ELF 对错帧的拒绝和后续帧回显。五个运行配置各通过五个向量，共 25 项结果。实板验收须保存板卡编号、镜像摘要、探针配置、物理串口捕获和采样时间。
