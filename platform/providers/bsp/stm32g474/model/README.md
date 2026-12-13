# G474 串口与时钟模型

## 裸机和 FreeRTOS

在项目根目录使用 Python 3 和 Renode 1.17.1 运行。脚本直接加载 engineering/records/g474 下的交付 ELF。在同一启动会话中先注入 CRC 错帧并检查无输出，再依次送入合法的空帧与带有 0x7D、0x7E 负载的帧，分次记录并核对 USART2 输出。

```sh
python3 platform/providers/bsp/stm32g474/model/check_uart.py
```

模型起点为 Zephyr v4.2.0 的 NUCLEO-G474RE 板级 Devicetree。上游板描述默认将 LPUART1 用作 Zephyr 控制台。本固件使用独立的 USART2 PA2/PA3，仿真输入通过设备树附加 `&usart2 { status = "okay"; };` 启用同片外设。展平时使用 Zephyr 对应的 hal_stm32 引脚定义，Antmicro dts2repl 生成 Renode 模型，`--override-system-clock-frequency 16000000` 设置 SysTick，USART2 输入时钟按固件复位条件设为 16 MHz。交付模型去掉了远程 SVD 寄存器注释下载，以便离线复测。[Zephyr 板定义](https://github.com/zephyrproject-rtos/zephyr/blob/v4.2.0/boards/st/nucleo_g474re/nucleo_g474re.dts) · [hal_stm32](https://github.com/zephyrproject-rtos/hal_stm32/tree/1e753266ddfb4b07a8a0b1ec566e9637ea45d5ef) · [dts2repl](https://github.com/antmicro/dts2repl/tree/e0c6e26ef9251635405d61b1d878fb29f3acc0eb)

CPU 模型为 Cortex-M4F，Flash 起址 0x08000000，SRAM 起址 0x20000000。上游转换器将 USART2 映射为共享的 STM32F7_USART 寄存器模型，地址 0x40004400、中断号 38。记录覆盖裸机轮询和 FreeRTOS 中断唤醒路径的外部行为。

## Zephyr 原生启动

使用已登记的 `zephyr-stm32@4.2.0`、Arm GNU 工具和 Renode 1.17.1，从源码根目录执行。模型脚本只适用于这个示例。

```sh
work=$(mktemp -d)
cp -R examples/native/zephyr-stm32 "$work/consumer"
args=(--project "$work/consumer/project.json" --out-dir "$work/board")
python3 xplat.py configure "${args[@]}"
python3 xplat.py build --locked "${args[@]}"
python3 xplat.py verify "${args[@]}"
python3 engineering/ci/ci/replay-zephyr-stm32.py "$work/board/current"
```

复位时 CFGR 为 0x5，HSI 直连 16 MHz。模型按 G474 的 CR、PLLCFGR、CFGR 和就绪位模拟软件启动握手。Zephyr 使用板定义中的 24 MHz HSE，配置 PLL 和 AHB 分频后，模型从寄存器值计算 SysTick 输入。CI 核对该频率、固件 `SystemCoreClock` 与 ELF 中的 Zephyr 配置均为 170 MHz，检查 LPUART1 的 BRR 和实际控制台字节。模型在 Zephyr 调用 `main` 后的第一条指令读取 R0，要求仅一次正常返回且返回值为零。另一个独立消费者输出相同文字并返回 23，用于验证失败路径。

模型中的就绪位立即响应，Flash 延迟和电源配置寄存器仅保留读写值。模型观察覆盖启动和串口字节，未实测锁相稳定时间、时钟门控、板级走线、电气特性、实际波特率、超时或中断时延。

模型源材料为 Apache-2.0 的 Zephyr 板定义、ST 引脚描述和 Antmicro dts2repl。模型生成工具版权归 Antmicro 所有；相关 Zephyr 板文件标有 Copyright (c) 2019 STMicroelectronics。许可证全文随本目录提供。
