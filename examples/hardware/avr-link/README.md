# ATmega328P 裸机 USART0 回显样例

这个目标把 SDK 的 C99 帧解析器接到 ATmega328P 的 USART0。连接条件为 16 MHz 系统时钟、9600 baud、8N1，PD0 为 RXD、PD1 为 TXD。AVR 启动文件由 avr-libc 提供。主循环轮询，每次最多接收 16 个负载 octet。上位机在一个有效请求完成回显后再发下一帧，连续发送多个请求可能在回显期间触发 RX overrun。检测到硬件帧错误、接收溢出或奇偶校验错误会清空当前解析状态，等待下一个边界。

## 复现

在仓库根目录运行下列命令。第一条依赖 GNU Make、gcc-avr、binutils-avr、avr-libc。后两条还依赖宿主 C 编译器、libsimavr-dev 和 libsimavr2。可用 BUILD 指定独立输出目录。

```sh
make -C examples/hardware/avr-link all
make -C examples/hardware/avr-link sim
make -C examples/hardware/avr-link contract-sim
```

`all` 生成包含 AVR 启动向量的 ELF、Intel HEX 和链接 map，并运行 avr-size。`sim` 在模拟的 ATmega328P 上加载同一 ELF，将固定测试向量送入 USART0，捕获固件发出的每个字节并校验。测试夹具在主机运行。串口回显用例包括以下连续三次交换。

| 注入字节（十六进制） | 期望输出 |
|---|---|
| 7E 00 E1 F1 7E | 观察窗口内无输出，CRC 已改动一位 |
| 7E 00 E1 F0 7E | 原帧，证明 CRC 错误后可继续接收有效空帧 |
| 7E 02 7D 5D 7D 5E 43 A0 7E | 原帧，负载内含转义符和定界符 |

`contract-sim` 将主机测试使用的 `platform/components/adapters/link-v1/tests/link_contracts.c` 重新编译为独立目标 ELF，在 simavr 中执行全部断言，覆盖 256 种负载长度、帧分片、损坏恢复、缓冲区边界和多实例隔离。为节省 SRAM，失败断言经 USART 发送一次失败标志；每条测试表达式与 Host 相同。契约测试专用 ELF 包含测试数据、报告代码和较大的临时数组。下表仅统计可部署的回显 ELF。

## 本次测量

在 Linux x86-64 上使用 GCC-AVR 14.2.0、avr-libc 2.2.1、GNU Binutils 2.43.90.20250122、simavr 1.6，按 Makefile 默认 `-Os` 编译。ELF 仿真通过上述三次交换。实测产物见 `engineering/records/avr`。通过板上 USB-UART 复测时需要记录板修订、熔丝、实际时钟、引脚连接和电平，使用与 MCU 兼容的 UART 电平并共地。

| 段或对象 | 字节 | 来源 |
|---|---:|---|
| .text | 980 | avr-size |
| .data | 0 | avr-size |
| .bss | 65 | avr-size |
| 接收上下文 | 9 | avr-nm -S |
| 接收负载 | 16 | avr-nm -S |
| 编码输出缓冲 | 40 | avr-nm -S |

Flash 装载量为 .text + .data，共 980 B；启动时静态 RAM 为 .data + .bss，共 65 B。栈峰值、中断延迟、电气波形和上板运行情况仍待实测。固件从地址 0 启动，量产中若使用 Boot 分区，须先验证分区预算、起始向量与链接脚本。

## 五目标共同向量

`make -C examples/hardware/avr-link golden-sim` 用宿主 C 编译器和 libsimavr 构建夹具，直接加载发行证据中的 AVR 回显 ELF。Python 驱动读取 `tests/vectors/link-v1.json`，在同一次模拟启动中依次送入五帧，每帧发送完额外观察 250000 个 CPU 周期，比较 USART0 的完整输出。两次 CRC 错帧均无回包，其余三帧回包分别为 5、9、8 个 octet。该目标仅需 Python 3.9+、宿主编译器与前述 simavr 开发库。[共同向量](../../../tests/vectors/link-v1.json) · [ELF、向量摘要与逐帧记录](../../../engineering/records/avr/simavr-golden.txt)
