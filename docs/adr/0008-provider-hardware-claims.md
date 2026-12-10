# ADR-0008 执行器的硬件所有权和 UART 契约

状态为 Proposed，2026-12-10。来源为 v0.4.0 独立终审。实施涉及 AVR 裸机、STM32G474 FreeRTOS 和 Host Resolver。[回归用例](../../tests/test_hardware_composition.py)

## 决策依据

AVR 执行器进入主循环前就改写 USART0、Timer0 和 PB5。G474 执行器及其调度器会使用 USART2、PA5 和 SysTick。产品清单只需引用执行能力就会发生这些写入。v0.4.0 的资源报告曾将同一引脚单独分给产品。给每个产品手工补一份清单会让执行器实现和占用声明分别维护。在 Resolver 里按芯片名称分配会要求移植新执行器时修改核心。

## 决定与代价

由具体 Provider 在 `hardware_claims` 声明自身的固定占用。条目的资源及参数沿用产品 `hardware.claims` 格式，所有者取该 Provider 的 ID。实例、所有可达 Provider 和产品在同一次资源分配中检查。独占外设、引脚和整个定时器会产生冲突；共享时钟须满足所有申请者的频率。没有比较通道的定时器可以声明空 `channels`，由驱动申请整个定时器。参与配置的仓外硬件包须描述这些事实。[数据格式](../../schemas/composition.schema.json) · [硬件资源格式](../../schemas/hardware.schema.json) · [FreeRTOS Provider](../../providers/runtime/freertos/provider.json)

静态 UART 实例继续使用 `device.uart@1` 和 `xp_uart_binding`。执行器的行配置使用 `device.uart-line@1` 和 `rt_uart_configure`。两套 C 函数签名和数据布局沿用原定义。`runtime.avr` 与 `runtime.freertos` 的 Provider 版本升至 2.0.0，以标识清单契约的变化。在 G474 上，产品可以把 USART1 分给静态实例，USART2 归 FreeRTOS 工作任务使用。[静态实例契约](../../contracts/device/uart/xp_uart_binding.h) · [行配置契约](../../contracts/device/rt_uart.h)

## 迁移与验证

仅请求 `execution.work`、`transport.stream` 等能力的仓外业务可直接重新 configure。旧工程若把 `device.uart` 显式绑定到这两个 runtime Provider 中的一个，需将使用 `rt_uart_configure` 的组件 `requires` 和产品 `providers` 中对应键改为 `device.uart-line`。旧声明在 resolve 阶段报错。使用 `xp_uart_*` 的静态实例保留原键并选择具体板级 Provider。新硬件包须填入执行器所需的定时器、引脚和时钟；参考 G474 的 `clock.cpu` 与 `clock.apb1` 均为 16 MHz。硬件配置或 Provider 清单变化后重新生成锁、构建并按目标复测。[参考板时钟](../../hardware/boards/nucleo-g474re/contract-v1.json) · [USART 实例示例](../../examples/hardware/dual-uart/README.md)
