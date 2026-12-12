# STM32G474RE 双执行环境样机

两个目标均链接仓内同一份协议核心。示例使用固定主 Flash 映射 0x08000000、HSI16 复位时钟、USART2 PA2(TX)/PA3(RX) AF7、115200 8N1 和共地 3.3 V 串口。接线以实物板号及跳线为准，使用外部串口前核对板载调试器是否已接管线路。链路按请求/应答半双工节奏驱动，单帧有效载荷上限为 32 字节。

安装 Arm GNU 工具链、对应的 C 库头文件和 GNU Make 后，在项目根目录构建。

```sh
make -C examples/hardware/g474-link MODE=bare
sh examples/hardware/g474-link/restore-kernel.sh
make -C examples/hardware/g474-link MODE=freertos
```

FreeRTOS 归档缓存保持上游原样。恢复脚本检查 SHA-256 后解包到本地构建目录。上游 V11.1.0 对应提交为 dbf70559b27d39c1fdb68dfb9a32140b6a6777a0。[上游归档](https://codeload.github.com/FreeRTOS/FreeRTOS-Kernel/tar.gz/dbf70559b27d39c1fdb68dfb9a32140b6a6777a0)

裸机版本轮询串口。RTOS 版本静态分配应用任务和空闲任务，接收中断唤醒唯一消费者，任务上下文执行成帧和发送。寄存器地址与中断号按 ST 的 G474 定义核对。链接脚本选择 SRAM 起始 16 KiB 作为示例可用窗口，预留 1 KiB MSP 空间，任务栈另算；栈峰值需要台架测量。[芯片定义](https://github.com/STMicroelectronics/cmsis-device-g4/blob/v1.2.4/Include/stm32g474xx.h)

engineering/records/g474 包含两份 ELF、原始 bin、map、编译器版本及 size 结果。两份映像都是独占启动区的工程样机。已有 Boot 或校准区的产品必须先核对分区。实板验收需从复位启动，保存闭环回包、异常帧恢复、任务切换、堆栈余量、波特率和超限流量丢包记录。已有 Renode 逻辑仿真记录：裸机及 FreeRTOS 两份实际 ELF 均能丢弃错帧并响应后续有效帧；模型的 RCC 为占位，时钟树和芯片时序仍须上板。

首个请求向量为 `7E 03 61 62 63 82 CA 7E`，期望完整同帧回包。将 `82` 改为 `83` 后应无回包；接着送入有效帧以确认可恢复。未使用其余时钟、PWM、DMA、签名或 OTA 功能。

交付的两份 ELF 已在 NUCLEO-G474RE 设备树衍生的 Renode 模型上验证。USART2 的坏帧、恢复、空载荷和转义帧回包均符合预期。RCC 门控、实际引脚和时序仍须板测。[仿真命令与模型范围](../../../platform/providers/bsp/stm32g474/model/README.md) · [两份 ELF 的哈希及串口捕获](../../../engineering/records/g474/renode-uart.txt)
