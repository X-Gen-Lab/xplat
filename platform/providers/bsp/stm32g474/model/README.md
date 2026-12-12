# G474 两份目标 ELF 的 USART2 逻辑仿真

在项目根目录使用 Python 3 和 Renode 1.17.1 运行。脚本直接加载 engineering/records/g474 下的交付 ELF。在同一启动会话中先注入 CRC 错帧并检查无输出，再依次送入合法的空帧与带有 0x7D、0x7E 负载的帧，分次记录并核对 USART2 输出。

```sh
python3 platform/providers/bsp/stm32g474/model/check_uart.py
```

模型起点为 Zephyr v4.2.0 的 NUCLEO-G474RE 板级 Devicetree。上游板描述默认将 LPUART1 用作 Zephyr 控制台。本固件使用独立的 USART2 PA2/PA3，仿真输入通过设备树附加 `&usart2 { status = "okay"; };` 启用同片外设。展平时使用 Zephyr 对应的 hal_stm32 引脚定义，Antmicro dts2repl 生成 Renode 模型，`--override-system-clock-frequency 16000000` 设置 SysTick，USART2 输入时钟按固件复位条件设为 16 MHz。交付模型去掉了远程 SVD 寄存器注释下载，以便离线复测。[Zephyr 板定义](https://github.com/zephyrproject-rtos/zephyr/blob/v4.2.0/boards/st/nucleo_g474re/nucleo_g474re.dts) · [hal_stm32](https://github.com/zephyrproject-rtos/hal_stm32/tree/1e753266ddfb4b07a8a0b1ec566e9637ea45d5ef) · [dts2repl](https://github.com/antmicro/dts2repl/tree/e0c6e26ef9251635405d61b1d878fb29f3acc0eb)

CPU 模型为 Cortex-M4F，Flash 起址 0x08000000，SRAM 起址 0x20000000。上游转换器将 USART2 映射为共享的 STM32F7_USART 寄存器模型，地址 0x40004400、中断号 38。记录覆盖裸机轮询和 FreeRTOS 中断唤醒路径的外部行为。RCC 仅使用可读写寄存器存储，CFGR 初值 0x5 表示 HSI 直连，未模拟 PLL 和时钟稳定延时，模拟器直接向外设注入 octet。板级引脚、电气、时钟树门控、波特率、超时和中断时延的签收仍须实板记录。

模型源材料为 Apache-2.0 的 Zephyr 板定义、ST 引脚描述和 Antmicro dts2repl。模型生成工具版权归 Antmicro 所有；相关 Zephyr 板文件标有 Copyright (c) 2019 STMicroelectronics。许可证全文随本目录提供。
