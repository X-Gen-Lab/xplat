# XP-010 独立基础组件

五个组件各自以 C99 头文件和 0.1.0 版本清单发布。使用任一组件可直接复制其公共头文件。调用方拥有实例、内存和调用时机。协议仍通过 `xplat_link.h` 公开 API，其 C 源通过 `xplat_crc16.h` 使用共同的 CRC 实现。协议的状态机保留专用路径。

| 组件及头文件 | 接口和边界 | Host x86-64 / AVR 每实例常驻 C 字节 |
|---|---|---|
| foundation.crc16，xplat_crc16.h | IBM-3740，初值 0xFFFF，poly 0x1021，不反射，xorout=0。单 octet 八轮，块更新可分片，零长保留状态，坏参数保留原值 | 2 / 2 |
| foundation.codec，xplat_codec.h | 以 1、2 或 4 个 octet 编解码显式大小端无符号整数。宽度、容量、数值或字节序出错时返回 0，输出保持原值。每个 uint_least8_t 元素存一个 octet | 0 / 0。只使用调用栈及调用者提供的输入输出 |
| foundation.ringbuffer，xplat_ringbuffer.h | 借用调用方存储，可用容量等于传入长度。零容量初始化失败，满时拒写，空时拒读，保留输出。单步 O(1) | 32 / 8，另计缓冲区 |
| foundation.fsm，xplat_fsm.h | 借用可经普通数据指针读取的只读转移表，表长必须等于状态数乘事件数。初始化验证全部条目，事件一步 O(1)，缺失转移返回 0 并保留状态 | 16 / 4，另计可共享的状态表 |
| foundation.logger，xplat_logger.h | XPLAT_LOG_ENABLED 默认为 0，编译时删除整个调用及其参数求值。设为 1 时，按实例最低等级过滤；空接收器忽略记录。同步 sink 处理两个 16 位值 | 启用并创建实例 24 / 6。关闭且不创建实例时，无常驻对象 |
| link-v1，xplat_link.h | caller buffer，成帧、坏帧丢弃、重新同步。双协议上下文可交错处理输入 | 16 / 9，另计接收数组 |

表中数值来自 GCC 14.2 的目标对象布局，分别使用 Host 默认 ABI 和 `-mmcu=atmega328p`。栈、代码、驱动及调用者资源独立计量。共享实例需由应用串行访问。日志 sink 的阻塞、实时性以及中断调用资格由集成方约定。Codec 的接口按元素表示 octet，非八位 C 字节硬件验证仍待进行。CRC、FIFO、FSM 和示例协议要求精确宽度整型；带独立代码空间的目标须为 FSM 提供可按数据指针访问的表。

## 从仓外使用

可把安装前缀指向临时目录。五个纯头文件组件可以逐个安装到其他 C 工程；安装命令还提供当前工具链编译的示例协议静态库。交叉安装时同时传入同一目标的 CC 和 AR，并将安装前缀按目标分开。

```sh
make -C sdk install PREFIX=/tmp/xplat-sdk
cc -std=c99 -I/tmp/xplat-sdk/include sdk/tests/crc16_test.c -o /tmp/test-crc
(cd /tmp && ./test-crc)
cc -std=c99 -I/tmp/xplat-sdk/include sdk/examples/host_demo.c \
   -L/tmp/xplat-sdk/lib -lxplat_link -o /tmp/test-link
(cd /tmp && ./test-link)
make -C sdk test
```

在同版本的源码检出根目录执行 `PYTHONPATH=host/src:. python3 tests/device/test_foundation.py -v` 可复跑独立消费者测试。该测试为每个组件创建空目录，仅放入单个已安装头文件和调用方测试源码，逐一编译运行。协议消费者链接安装出的库并运行交错双实例测试。额外的关闭日志链接用例在 `-O0` 下引用外部 sink 和计算参数：关闭日志时链接成功，开启后报告两个尚未提供的符号。

## 验证范围

测试基线为 34990373966b。Host 测试覆盖标准 CRC 向量、分片与空输入、大小端及溢出、缓冲区哨兵、多次回绕、空满、实例隔离、FSM 错误输入、重新初始化和日志裁剪。使用 AddressSanitizer 和 UndefinedBehaviorSanitizer 复验。在 simavr 的 ATmega328P 上单独执行了五个基础组件的原测试（日志分别启用与关闭）；复用 UART 成败标记并跑了一个预期失败的对照，诊断字串由主机端记录。[AVR 测试指令和记录](https://github.com/X-Gen-Lab/xplat/blob/v0.4.0/evidence/g1/xp010/avr-foundations.txt)。源码重构后，Host、ATmega328P simavr、G474 裸机/FreeRTOS Renode 和 ESP32-S3 ESP-IDF QEMU 各自对五条 link-v1 向量通过。MCU 证据使用本次重新构建的固件；实板、电气时序和长稳测试仍待开展。XP-007 的历史协议授权与互通样本仍为前提，本次兼容声明限于 link-v1。归档的 sample-0.1 产物继续对应原版本。[XP-010 证据](https://github.com/X-Gen-Lab/xplat/tree/v0.4.0/evidence/g1/xp010)
