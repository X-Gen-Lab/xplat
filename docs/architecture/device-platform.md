# Device Platform

设备端由公共行为契约、可移植组件、目标实现和启动支持组成。Host 在配置阶段选择实现、校验 ABI、裁决资源并生成静态绑定。执行时，产品把状态和调用者提供的缓冲传给已链接的实现。设备代码与硬件事实共用 `platform/` 下的版本化输入，构建与执行记录绑定到各自镜像。[总体架构](overview.md) · [系统不变量](../specifications/system-invariants.md)

## 代码与清单归属

| 目录 | 归属与实际消费者 |
| --- | --- |
| `platform/contracts/` | 行为和 C 接口。Core、时间、流、执行和设备头文件分别定义数据宽度、缓冲借用、调度与错误。Link 会话与流传输使用同一套公共状态语义。 |
| `platform/components/` | 可移植实现、schema 2 元数据和直接测试。基础 CRC、Codec、FIFO、FSM 与日志从各自模块导出头文件。Link 编码依赖 CRC 与包接口，Link 会话在其上实现有界应答。 |
| `platform/providers/` | 已有契约的实际实现。POSIX、AVR 和 FreeRTOS 的声明与 C 代码共同维护。设备 Provider 描述外设资源，服务 Provider 实现 CRC 或接入锁定的上游，BSP 持有链接布局与启动输入。 |
| `platform/hardware/`、`platform/targets/` | Architecture、Core、SoC、Part、Board 及 Target 共同约束实际装配。硬件包记载物理资源与板级可达性，Target 选择工具链、ABI、启动、Provider 和执行环境。 |
| `examples/`、`products/` 与 `tests/` | 示例展示一个可执行能力。Robot Lab 通过产品清单编排多个固件。跨模块运行套件和黄金向量面向实际输出，MCU 模型包含观察行为及允许的资源访问。 |

接口由模块声明的 `headers` 导出，实际编译单元由 `sources` 声明。引用其他模块时，应声明其 ID 和所需契约版本。模块清单、实际头文件、编译闭包和链接符号共同决定依赖关系。上游适配执行已审阅的版本与文件清单，获取及授权记录归依赖所有者。[Composition Schema](../../platform/schemas/composition.schema.json) · [Link 组件](../../platform/components/adapters/link-v1/component.json) · [上游锁](../../platform/dependencies/upstream.lock.json)

## 硬件与 ABI

同步 UART 实例的 `device.uart@1` 绑定显式选择器、引脚、路由和时钟。执行域端口的 `device.uart-line@1` 描述行配置，其 ABI 和硬件申请随执行 Provider。模型夹具在冻结计划中的授权范围内观察或驱动外设。例如，G474 Link 模型观察 GPIOA5 并作为 USART2 对端收发。[UART 绑定](../../platform/contracts/device/uart/xp_uart_binding.h) · [执行域所有权](../decisions/0008-provider-hardware-claims.md) · [板级双 UART](../../examples/hardware/dual-uart/README.md)

资源受限目标保留静态链接、调用者所有内存和有界步进。MCS-51 使用专用 ROM Provider 读取 CODE 数据。AVR 的执行器在主循环推进会话，FreeRTOS 的执行器使用中断通知静态任务，POSIX 的执行器通过非阻塞描述符收发。契约各自约定超时、回绕和终态，产品按其部署域选择可用的 ABI。[设备与流契约](../specifications/universal-sdk.md) · [MCS-51 ROM](../../platform/providers/bsp/mcs51-rom/include/xp_mcs51_rom.h) · [协议运行适配](../../examples/communication/runtime.md)

ESP-IDF 与 Zephyr 的原生构建系统持有启动、链接和调度。ESP 的应用声明与 C 代码属于 Gateway 示例，平台 Target 提供原生配置与 QEMU 夹具。冻结计划记录有效 SDK、工具与配置，模型回执附在实际镜像上。Native 的段报告和适用物理预算按原生 Target 的能力分别判断。[ESP-IDF 示例](../../examples/native/esp32s3/project.json) · [Zephyr 示例](../../examples/native/zephyr/project.json) · [原生适配](../../examples/native/README.md)

## 验证和消费

从源码检出可运行直接运行时套件。随后用同一修订编出独立 C SDK 归档，在干净目录运行基础组件、Link 和流传输测试。SDK 归档中的 `sdk/include`、`sdk/src` 和 `sdk/tests` 由平台各模块映射生成。安装前缀提供公共头和静态 Link 库，第三方消费者可仅用标准 C 工具链。旧锁与旧工件应在对应源码修订复验。[独立 SDK 指南](../../host/packaging/sdk-README.md)

```sh
make -C tests/device/runtime test
python3 engineering/release/c_sdk.py --revision HEAD --output /tmp/xplat-sdk.tar.gz
```

多架构验证以真实编译链接的镜像、工具身份、输入锁、执行回执和资源报告为准。Host POSIX、simavr、Renode、uCsim、QEMU 和 Zephyr 原生程序的观测各自保留范围。量产与物理 HIL 使用单独的工位、设备及授权记录。[验证矩阵入口](../../engineering/release/release_matrix.py) · [多节点产品](../../products/robot-lab/README.md)
