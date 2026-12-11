# 平台总体架构

业务需求落在产品或组件清单，物理事实落在硬件包，行为承诺落在公共契约。Host 从这三项输入决定哪些代码、设备实例和资源进入一个目标。设备的复位入口、调度器、外设寄存器与业务状态分别由被选实现负责。[术语](../specifications/terminology.md) · [系统不变量与验收](../specifications/system-invariants.md) · [v0.3 架构基线](../v0.3/architecture.md)

```mermaid
flowchart LR
  Product["产品与组件清单"] --> Engine["Host Engine"]
  Hardware["硬件包与执行域"] --> Engine
  Contracts["公共契约与 Provider"] --> Engine
  Engine --> Plan["冻结 IR 与锁"]
  Plan --> Build["工具链与构建后端"]
  Build --> Image["已链接镜像"]
  Image --> Run["Host、目标模型或实板"]
  Run --> Delivery["软件交付包与分级证据"]
```

### 六个子系统

| 子系统与所有者 | 输入 → 输出 | 生命周期及扩展方式 | 可执行验收与失败行为 |
|---|---|---|---|
| **Core**，公共契约维护者 | 目标 ABI、调用者缓冲、时间表示 → 类型、状态、存储或截止时间操作 | 在编译时检查位宽及地址空间。对象由调用者创建并保留到最后一次同步操作。新地址空间通过独立契约和适配器暴露。 | 8051 在 CODE、DATA、IDATA、XDATA 上运行，编译器实测的指针宽度与目标矛盾就拒绝配置。[Core 和 ROM 用例](../../examples/8051/README.md) |
| **Hardware**，芯片/BSP 与板包作者 | Architecture、Core、SoC、Part、Board、产品实例请求 → 设备绑定、资源分配、初始化顺序和 C 代码 | 芯片作者登记外设与路由选项，板作者选择可达连线，产品绑定逻辑口。构建时生成静态对象，驱动在所属域初始化和操作外设。新板可随仓外目标注册。 | 双 UART 重新路由可改变实际串口和 BRR。两个通道请求同一计数器的不同频率时报告申请者。DMA、ADC 路由预留另外验证实际驱动。[设备资源示例](../../examples/hardware/dual-uart/README.md) |
| **Runtime**，执行域 Provider 作者 | 有界工作函数、借用的上下文与时钟 → 调用工作函数、唤醒或终态 | 裸机主循环、POSIX 事件循环、FreeRTOS 任务分别持有调度。注册新执行能力要定义空闲、超时回绕、唤醒、ISR 上下文与终止行为。 | 同一 Link 组件在 Linux、AVR、G474 FreeRTOS 跑相同向量、丢弃和超时恢复。[执行契约](../../platform/contracts/execution/rt_execution.h) · [复跑](../../examples/communication/README.md) |
| **Components**，组件发布者 | 显式依赖、能力和版本、配置、调用者资源 → 独立算法、协议或系统服务 | 组件发布源和测试，实例状态归消费者；通过 `component.json` 提供依赖边和真实翻译单元。上游适配器声明来源和所需语言、ABI、许可。 | 切换 CRC Provider，验证同一业务值和不同链接映像；Nano 拒绝超出声明策略的实现。[组件消费](../../examples/composition/README.md) · [上游接入](../../examples/ecosystem/README.md) |
| **Engine**，Host 平台维护者 | 清单、硬件包、已安装后端和工具 → 可达依赖、Build IR、锁、映像、资源报告 | `resolve` 检查依赖与资源；`configure` 探测工具，冻结输入；后端按计划构建并检查输出。新目标经描述注册，新后端经受信的已安装插件进入。 | 仓外目标及后端可独立参与编译。未知能力、输入漂移或不兼容插件要给出诊断。[IR 回归](../../tests/test_engine_ir.py) · [注册后端](../../tests/test_registered_backend.py) |
| **Engineering**，工程工具及发布维护者 | 用户操作、冻结镜像、测试计划及通过回执 → 工程目录、产品包、证据、发行工件 | CLI 调用工程能力；测试执行器驱动适用的 Host、模型或工位，按元组记录结果。产品定义节点和镜像依赖。维护人按发布门复核，工位按授权操作。 | 重建四板的每个成员，将映像摘要和执行回执绑定进封包；拒绝被篡改或未通过的包。[四板产品](../../products/robot-lab/README.md) · [发布资格](../engineering/qualification.md) |

### 代码依赖与执行所有权

```mermaid
flowchart TD
  App["可移植应用与组件"] --> Contract["公开设备或执行契约"]
  Contract --> Core["Core 与内存契约"]
  Provider["选定的 Provider"] --> Contract
  Provider --> Native["本地寄存器、BSP 或原生 SDK"]
  Product["产品装配"] --> App
  Product --> Provider
```

箭头表示对接口或实现的依赖。Host 生成的 C 和板端程序使用相同公共头。裸机中可直接链接所选符号；有实时要求的硬件后端可直接访问寄存器，算法仍只依赖输入输出。Native-owned 工程由原生 SDK 管理启动、链接与调度时序，XPlat 锁定交给它的输入并检查结果。ESP-IDF 和 Zephyr 的原生模型范围由适配器回执限定。[原生适配](../../examples/native/README.md)

### 实际目录和事实归属

| 目录 | 读写边界 |
|---|---|
| `host/src/xplat_engine/` | 已安装 Python 包。清单、目标、依赖、资源、设备、后端和执行器构成 Host 代码；入口由包元数据声明。[安装入口](../../pyproject.toml) · [Host 迁移与职责](../development/host-migration.md) |
| `platform/contracts/`、`sdk/`、`platform/components/` | 版本化契约、可独立使用的头与实现、组件/上游适配清单。新公共能力先定义行为，再增加测试和真实实现。[技术规范](../specifications/README.md) · [Universal SDK 契约](../specifications/universal-sdk.md) |
| `platform/hardware/{architectures,cores,socs,parts,boards,targets}/`、`platform/profiles/` | 架构与板修订提供硬件事实；Target 选择 ABI、执行域、工具和后端；Profile 定义资源策略。引用关系随实际硬件组合，简单模拟目标可直接给出 SoC。[硬件格式](../../platform/schemas/hardware.schema.json) |
| `platform/providers/`、`platform/ports/`、`platform/runtime/` | 契约的具体实现、BSP 与原生工程、执行适配和有界服务。板级实现可依赖上游 SDK；可移植组件只依赖公开契约。[运行时](../../examples/communication/runtime.md) |
| `platform/schemas/`、`platform/dependencies/`、`host/packaging/` | 机器可读的字段定义、锁定的包缓存和分发清单。第三方包按来源与许可进入闭包。[分发边界](../../host/packaging/README.md) |
| `examples/`、`tests/system/models/fleet/`、`tests/system/models/update/` | 可复制的消费者产品、历史多板示范、故障和升级模型。产品特定拓扑不进入通用 Resolver。[产品清单](../../products/robot-lab/product.json) |
| `tests/`、`tools/`、`.github/workflows/` | 契约/集成回归、仓库级检查与历史交付工具、独立 CI。CLI 的最终参数以实际安装版本为准。[贡献入口](../../CONTRIBUTING.md) |
| `engineering/governance/`、`engineering/records/`、`docs/` | 分别拥有工作包、可复核的历史记录、长期文档。新可重建的大工件挂在 CI 或发行渠道。历史摘要仍用于重建比对。[任务图](../../engineering/governance/backlog.json) |

### 一次变更的边界检查

假定底盘又需要一路 UART。组件作者声明端口和帧格式要求，板作者提供可用外设与引脚，产品作者绑定逻辑名并设定波特率。Resolver 检查时钟、资源和初始化图，生成实例；后端实际编译绑定和所选驱动；测试读取串口输出及寄存器。若引脚冲突，在配置阶段修正绑定；若接线、电气或时延影响结果，记录对应板修订并转入实测。[两个串口的正反例和观测](../../examples/hardware/dual-uart/README.md)
