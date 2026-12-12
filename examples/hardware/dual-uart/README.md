# 由产品清单绑定两路 USART

仓外应用 `product.diagnostics` 有两个逻辑口 `debug` 和 `motor`，各自声明同步 UART v1 的参数。应用通过生成的头文件使用这两个名称。G474 平台 Provider 实际设置 RCC、GPIO 复用、USART BRR 与 CR1，并向已选串口写入一个 ASCII 字节。[产品清单](project.json) · [业务组件](app/component.json) · [G474 Provider](../../../platform/providers/device/stm32g4-uart/src/uart.c)

| 逻辑口 | 产品实例 | 板路由 | 引脚 | 输入时钟与目标波特率 | 模型观测 |
|---|---|---|---|---|---|
| debug | console | link，USART2 | TX PA2，RX PA3，AF7 | 16 MHz，115200 | D，BRR=139 |
| motor | drive | extension，USART1 | TX PA9，RX PA10，AF7 | 16 MHz，57600 | M，BRR=278 |

在检出目录中运行。GNU Arm Embedded 工具链需在 PATH 中，Renode 可通过环境变量 `RENODE` 指定。默认产物在仓外工程的 `build/g474-bare/current/`。

```sh
platform_dir=$(pwd)
work_dir=$(mktemp -d)
cp -R examples/hardware/dual-uart "$work_dir/consumer"
cd "$work_dir/consumer"
python3 "$platform_dir/xplat.py" resolve
python3 "$platform_dir/xplat.py" configure
python3 "$platform_dir/xplat.py" build --locked
python3 "$platform_dir/xplat.py" simulate --locked
cat build/g474-bare/current/test-result.json
```

交换产品配置中两路 `route` 值，再重新 configure 和 simulate。应用仍把 D 写入 debug，将 M 写入 motor。测试执行器从冻结的实例绑定推导物理端口和 BRR 期望值，在 Renode 上读寄存器并分别捕获两路 UART。[两种固件的摘要与执行回执](../../../engineering/records/v03/m3/README.md)

## 清单和生成物

`platform/hardware/boards/<board>/<revision>.json` 由目标声明的 ID 和修订定位。工程可用 `hardware.board` 选择仓外板清单。其 ID 和修订须与目标一致。每层的路径均相对声明文件，`@xplat/` 可以引用平台内的公共描述。G474 的 PCB 路由引用 LQFP64 Part，Part 给出具体存储区和引出的管脚，SoC 提供外设、时钟和路由能力，Core 关联 Architecture。板包、各上游清单及产品清单的原始字节摘要都进入计划和锁。[硬件 Schema](../../../platform/schemas/hardware.schema.json) · [板](../../../platform/hardware/boards/nucleo-g474re/contract-v1.json) · [Part](../../../platform/hardware/parts/stm32g474ret6.json) · [SoC](../../../platform/hardware/socs/stm32g474.json)

组件在 `device_requires` 中声明端口名、`device.uart@1` 和所需参数，产品把它们绑定到逻辑实例。布尔与整数分别比较，需求可声明具体值、数值上下界或同类型候选值。实例必须对应所选的 Provider。当前 UART 装配 ABI 为非阻塞写入、8 数据位、无校验、1 停止位，显式配置实际 baudrate。求解器检查时钟和整数分频的可实现性。两个实例由不同的不可变 C 对象表示，生成的初始化函数按依赖顺序调用 Provider。工程预算为 2048 字节 Flash 与 16 字节静态 RAM，适用于此演示。

`build-ir.json` 的 `device_bindings` 和 `resource_assignments` 分别列出组件端口绑定和引脚、外设、时钟的申请者。`initialization` 与 `generated` 给出实际初始化顺序、编入 ELF 的 C 和头文件。重复实例、重名 C 标识符、缺失或环状初始化依赖均会在解析时报告。

SoC 包按外设信号登记可选引脚与 AF，Board 从这些候选中选择。求解器会拒绝同一驱动登记的两个物理名使用相同 selector，以及将已从 Part 排除的外设接入 DMA。一个 DMA 请求在当前所有权契约下仅由一个通道消费。

产品也可以显式保留 DMA 请求路由、定时器通道及 ADC 触发源。定时器检查共享计数器频率和可产生该频率的实际预分频与计数周期。触发源须出现在该 SoC 的可达边上并有已分配的定时器。该范围提供配置和所有权检查。PWM 输出、ADC 采样和 DMA 传输需要各自的驱动实现及运行证据。[正反例数据](../../../tests/fixtures/hardware/control-reservations.json) · [资源与实例测试](../../../tests/device/test_hardware_composition.py)

本演示的 `contract-v1` 使用工程连线约定。Renode 的寄存器和字节结果用于功能验证。真实线速、电气复用、跳线、时序和实物修订留给 HIL 测量。板级事实依据包括既有 G474 端口、ST 的定时器/ADC/DMAMUX 路由和该具体封装的复用表。[ST RM0440](https://www.st.com/resource/en/reference_manual/rm0440-stm32g4-series-advanced-armbased-32bit-mcus-stmicroelectronics.pdf) · [STM32G474RE 数据手册](https://www.st.com/resource/en/datasheet/stm32g474re.pdf) · [现有板级模型](../../../platform/providers/bsp/stm32g474/model/nucleo-g474re.repl)
