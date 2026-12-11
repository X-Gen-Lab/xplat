# XP-012 协议运行适配

`platform/components/link.session/src/session.c` 调用原有 `xplat_link` 成帧组件，链接阶段选择一个流、单调时钟和活动指示输出。每个有效帧触发一次活动输出翻转，再把编码后的应答分段发送。已有样机/build 及其历史证据仍按各自版本复现。新应用使用相同的线格式，增加 100 ms 的接收片段超时和有界的收发步进。

| 组合 | 执行器与等待条件 | 资源及时间 |
|---|---|---|
| Linux / GCC | 文件描述符开启 O_NONBLOCK。消费或发送最多 16 octet 后让出本轮，遇 EAGAIN 才 poll 对应方向。输入 EOF 在待发帧排空后结束。标准输入和输出表示独立管道或已配置好的字节流 | CLOCK_MONOTONIC 取低 32 位毫秒；每个端口记录虚拟活动输出。32 octet 接收缓冲 |
| ATmega328P / AVR-GCC / 裸机 | 超级循环每步最多 8 octet，USART0 9600 8N1 每次检查 RXC 或 UDRE；接收错误丢弃当前部分帧 | 16 MHz，Timer0 CTC 分频 64，比较值 249。ISR 将毫秒计数加一，主循环通过保存/恢复中断状态原子取样。USART0 使用 PD0/PD1，活动输出 PB5，接收 16 octet |
| NUCLEO-G474RE / Arm GCC / FreeRTOS V11.1.0 | 静态任务每步最多 16 octet；等待时启用 USART2 RXNE 或 TXE 电平中断。中断只关闭该唤醒源并通知任务。FreeRTOS 在 UART 唤醒或 100 ms timeout 后推进会话 | HSI16，USART2 PA2/PA3 AF7、115200 8N1，GPIOA5 活动输出。1 kHz 的 32 位 FreeRTOS tick，32 octet 接收缓冲，256 个 StackType_t 的静态任务栈 |

输入字节、物理错误、读写暂不可用、EOF 和永久流错误各有返回值。调用者在一个执行上下文中驱动会话，两个实例可以绑定不同的流、RX 状态、TX 缓冲和时钟。RX/TX 数组由调用者分配、互不重叠，并在整个会话期间有效。应用保留未发出的 TX 后缀；遇背压时下一次继续上次的位置。底层 read/write 只交付或接收一个字节，当次返回后不再借用调用者数据。一次步进可额外完成一个或多个帧的编码；每次编码受该目标最大负载限制。MCU 示例使用请求/应答节奏，持续上游流量可能触发 UART 溢出。模拟测试用时不能当作硬实时上界。

计时采用无符号模减法。`now - last_rx >= 100` 时清除解析器的部分输入，以新定界符重新开始。时间戳基于本轮软件观察时刻。32 位毫秒计数约每 49.71 天回绕，会话应在一个周期内得到调度。Host 测试注入跨越 UINT32_MAX 的 20 ms 和 100 ms 间隙；两种 MCU 模型另外注入 150 ms 间隙，实际检查超时、恢复回包和 GPIO 寄存器。没有电平模拟的 Linux 使用虚拟 GPIO，本文 GPIO 能力限于活动指示输出。

## 构建和复测

仓外产品可通过 `xplat init --template link`、`xplat configure`、`xplat build --locked` 和 `xplat test --locked` 选择同一组域 Provider。下述 Make 入口保留原有参考工程复跑路径，共享同一份执行器和协议状态机。[仓外工程与模型命令](README.md)

从仓库根目录运行。GNU Make、Python 3.9+、宿主 C99 编译器、对应的 GNU 交叉工具链及库头为构建前提。`avr-test` 需 libsimavr 开发包；G474 仿真用 Renode 1.17.1。FreeRTOS 恢复脚本适用于首次准备的干净目录，会核对仓内归档哈希。

```sh
make -C tests/device/runtime test
make -C tests/device/runtime avr avr-test
sh examples/hardware/g474-link/restore-kernel.sh
make -C tests/device/runtime g474
python3 platform/providers/bsp/stm32g474/model/g474_renode.py tests/device/runtime/build/g474.elf
```

`BUILD` 可覆盖默认的 platform/runtime/build。`HOST_CC`、`AVR_CC`、`AVR_OBJCOPY`、`AVR_NM`、`ARM_CC`、`ARM_OBJCOPY`、`KERNEL` 可指定工具或内核目录；`CPPFLAGS` 可传入 Arm newlib 的 sysroot 头路径；`EXTRA_CFLAGS` 可传入锁定构建选项。以非系统目录安装 libsimavr 时按其实际路径设置 `SIM_CFLAGS`、`SIM_LIBS` 与运行时共享库路径。模型脚本的 `--renode` 可指定可执行文件。每种不同工具链、修订和配置选择独立的 BUILD 目录。

- Linux 产出 `linux-event-loop` 及链接 map。测试将五个共同向量重复 4000 次，通过两端非阻塞管道收发并核对全部输出。
- AVR 产出 `avr.elf`、`avr.hex`、`avr.map`。链接参数将 malloc、calloc、realloc、free 引用改向未提供的 wrapper，使意外的常规分配引用导致链接失败。再用 avr-nm 审核最终符号及未定义引用。XP-012 归档固件当时测得 83 B 静态 RAM，含会话与时钟。XP-030 的仓外工程和资源报告见[新组合记录](../../engineering/records/xp030-link/README.md)，栈峰值另计。
- G474 产出 `g474.elf`、`g474.bin`、`g474.map`，采用原启动文件、链接脚本与静态内核配置。Renode 使用原 G474 设备树模型，从实际 ELF 观察 USART2 IRQ 触发路径、GPIO 和超时行为。其 RCC 为简化模型；实板接线、时钟、栈余量、抖动与吞吐门槛归入 XP-013。

[初始缺失入口检查](../../engineering/records/runtime/red.txt) · [交叉工具链、向量、回包、GPIO、资源与摘要记录](../../engineering/records/runtime/qualification.txt) · [本次 AVR 原始 map](../../engineering/records/runtime/avr.map)
