# ADR-0008 执行器的硬件所有权和 UART 契约

状态为 Proposed，2026-12-10。来源为 v0.4.0 独立终审。实施涉及 AVR 裸机、STM32G474 FreeRTOS 和 Host Resolver。[回归用例](../../tests/device/test_hardware_composition.py)

## 决策依据

AVR 执行器进入主循环前就改写 USART0、Timer0 和 PB5。G474 执行器及其调度器会使用 USART2、PA5 和 SysTick。产品清单只需引用执行能力就会发生这些写入。v0.4.0 的资源报告曾将同一引脚单独分给产品。给每个产品手工补一份清单会让执行器实现和占用声明分别维护。在 Resolver 里按芯片名称分配会要求移植新执行器时修改核心。

## 决定与代价

由具体 Provider 在 `hardware_claims` 声明自身的固定占用。条目的资源及参数沿用产品 `hardware.claims` 格式，所有者取该 Provider 的 ID。实例、所有可达 Provider 和产品在同一次资源分配中检查。独占外设、引脚和整个定时器会产生冲突；共享时钟须满足所有申请者的频率。没有比较通道的定时器可以声明空 `channels`，由驱动申请整个定时器。参与配置的仓外硬件包须描述这些事实。[数据格式](../../platform/schemas/composition.schema.json) · [硬件资源格式](../../platform/schemas/hardware.schema.json) · [FreeRTOS Provider](../../platform/providers/runtime/freertos/provider.json)

静态 UART 实例继续使用 `device.uart@1` 和 `xp_uart_binding`。执行器的行配置使用 `device.uart-line@1` 和 `rt_uart_configure`。两套 C 函数签名和数据布局沿用原定义。`runtime.avr` 与 `runtime.freertos` 的 Provider 版本升至 2.0.0，以标识清单契约的变化。在 G474 上，产品可以把 USART1 分给静态实例，USART2 归 FreeRTOS 工作任务使用。[静态实例契约](../../platform/contracts/device/uart/xp_uart_binding.h) · [行配置契约](../../platform/contracts/device/rt_uart.h)

## 迁移与验证

仅请求 `execution.work`、`transport.stream` 等能力的仓外业务可直接重新 configure。旧工程若把 `device.uart` 显式绑定到这两个 runtime Provider 中的一个，需将使用 `rt_uart_configure` 的组件 `requires` 和产品 `providers` 中对应键改为 `device.uart-line`。旧声明在 resolve 阶段报错。使用 `xp_uart_*` 的静态实例保留原键并选择具体板级 Provider。新硬件包须填入执行器所需的定时器、引脚和时钟；参考 G474 的 `clock.cpu` 与 `clock.apb1` 均为 16 MHz。硬件配置或 Provider 清单变化后重新生成锁、构建并按目标复测。[参考板时钟](../../platform/hardware/boards/nucleo-g474re/contract-v1.json) · [USART 实例示例](../../examples/hardware/dual-uart/README.md)

## 夹具、启动向量与原生 SDK

所选 Target 与可达组件也可声明 `hardware_claims`。所有者分别为 `target.<目标 ID>` 和组件 ID。SoC 的可选 `interrupts` 将 `irq.<名称>` 对应到唯一的实际编号。AVR 使用芯片中断向量号，G474 使用含 16 个系统向量的向量表下标，ESP32-S3 使用中断矩阵源号。G474 FreeRTOS 的启动表固定 SVC、PendSV、SysTick，USART2 的强处理函数由执行器提供。裸机启动表把这些入口固定到 halt，因此保留对应向量。单独申请资源表示预留；DMA 路由、PWM 通道和 ADC 触发的预留不提供设备驱动。[硬件事实](../../platform/hardware/socs/stm32g474.json) · [向量表](../../platform/providers/bsp/stm32g474/src/startup.c)

ESP32-S3 原生目标使用既有参考板接线 `esp32-s3-devkitc-1@contract-v1`，资源报告标记为 `native-owned`。原 `native-v1` 的锁需要重新 configure。默认 IDF 启动控制台使用 UART0、GPIO43/44；网关使用 UART1、GPIO17/18 和中断矩阵的 UART1 源。IDF 选择具体 CPU 中断线。QEMU 在临时闪存镜像启动，以 UART0 日志观测 app_main 开始，并在 UART1 两端收发。其他启动接线与 SDK 配置须用相应的 Target 和夹具。[原生目标](../../platform/targets/esp32s3-idf.json) · [QEMU 探针](../../platform/providers/native/esp-idf/tests/qemu_probe.py)

使用内置硬件模型的仓外测例须在 `tests.<目标>.fixture` 声明 `scope: "model"`。`shared` 逐资源列出 `observe` 或 `uart-peer`，后者只授予模拟串口的收发对端。共享须有独立产品所有者；`claims` 沿用资源申请格式，把尚未使用的资源专属分给 `fixture.<executor>`，与固件申请一起求解。生成 IR 的 `verification` 记录执行者、范围、生产方所有者、共享方式和夹具专属资源。执行器身份、探针文件与模型分别绑定于锁。AVR 的端口断言仅比较获准观察的引脚位。硬件模型检查参考板修订及模型固定的时钟。开发者通过仓外组件和硬件包声明新资源；当前观测方式不涉及实板写入或物理调试。[GPIO 夹具](../../examples/hardware/pin-output/project.json) · [串口夹具](../../examples/stream-transfer/project.json)

8051 固件组件用 `fixture_inputs` 导出可写 XDATA 符号、地址空间与字节数。测试的 `fixture.write_buffers` 仅能收窄已有授权。执行器将固件模块、其汇编对象实际 `.ds` 长度、链接地址及板级 XRAM 容量一并复核，先检查整套向量才启动指令模型；观察点不能与可写输入重叠。`ready` 和 `stop` 仍只用于断点。RV32 `probes` 是只读对象观测，每一项均核对最终链接 RAM 对象及其宽度。POSIX 的进程私有管道与 Zephyr native_sim 的标准输出由宿主观察，不取得 MCU 设备权限。[8051 固件声明](../../examples/8051/component.json) · [8051 夹具](../../examples/8051/project.json) · [RV32 观测](../../examples/riscv/project.json)
