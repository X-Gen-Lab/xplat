# 系统不变量

此规范适用于 XPlat 的实现、公共契约和发布验收。每个新增目标、后端或插件都须声明它能验证的范围，提供同一入口的正例和拒绝用例，并保留可绑定到修订和工件的实际结果。表中的检查是每项不变量的自动验收入口，适用范围由实际工具和执行层级决定。[验证分级与签收](../development/governance.md#验证和证据)

| ID | 强制要求 | 责任和拒绝条件 | 自动验收 |
| --- | --- | --- | --- |
| INV-01 构建确定性 | 在声明的工具、ABI、宿主和环境范围内，相同冻结输入与锁须产生相同的有效构建和执行行为。每个影响编译、链接、生成或执行的输入须有身份。 | 构建编排与后端在输出晋级前拒绝有效输入漂移。有效重定位只可消去与行为无关的位置差异。 | 同锁异目录重建，输入漂移拒绝，两个构建器比较资产与锁。[构建回归](../../tests/integration/test_composition_build.py) · [双重建](../../.github/workflows/reproducibility.yml) |
| INV-02 输入闭包完整性 | 清单、Build IR、Lock 和真实消费输入须一致。装配决定、工具子程序、SDK、生成代码、插件及有效依赖须可追溯。 | Resolver 拥有装配选择。后端和执行器发现和核验实际输入，拒绝未声明依赖、未知选项或不能锁定的构建路径。 | 编译器依赖、GNU/SDCC/原生输入及插件漂移正反例。[GNU](../../tests/device/test_gnu_module_contracts.py) · [SDCC](../../tests/device/test_sdcc_backend.py) · [原生](../../tests/device/test_native_backend.py) · [插件](../../tests/host/test_plugin_inputs.py) |
| INV-03 资源所有权唯一性 | 硬件与系统资源的占用、写入、观测和共享须有明确所有者和合同。产品分配覆盖组件、Provider、Runtime、Target、BSP、启动、原生 SDK、执行器和夹具。 | 硬件包定义物理事实，Resolver 统一裁决。执行器在模型启动前核验资源、板修订及授权；遇到冲突、缺失或超范围访问时拒绝。 | 路由冲突、共享权限、IRQ 及对象范围用例。[硬件装配](../../tests/device/test_hardware_composition.py) · [夹具所有权](../../tests/device/test_fixture_ownership.py) |
| INV-04 物理资源真实性 | 已链接和保留的静态物理占用须落到明确存储区域。区分地址空间、银行、别名、VMA、LMA 和装载副本。区分静态占用、预留、栈预算及运行时峰值。 | 硬件包定义区间，后端核对 ELF、IHX 或 MAP。大小、归属或折叠结果无法解析时显式标明，涉及强制预算时拒绝。栈、堆和动态峰值需要独立运行观测。 | 多银行、别名、绝对地址、重叠和零预算回归。[GNU](../../tests/device/test_gnu_physical_memory.py) · [SDCC](../../tests/device/test_sdcc_backend.py) · [原生](../../tests/device/test_native_backend.py) |
| INV-05 执行结果真实性 | 成功须有与目标、输入和本次执行对应的明确状态及有效观测。中断、启动错误、信号、超时、非零退出、部分观测和历史成功均不能为本轮提供资格。 | 执行器拥有实际观察，测试编排管理当前资格及事务。报告缺失、冲突或与目标不符即拒绝。 | 从实际进程到产品的错误传播与恢复。[单镜像](../../tests/integration/test_composition_build.py) · [产品](../../tests/system/test_product_composition.py) |
| INV-06 工件身份一致性 | 构建、被测镜像、回执、独立签收和发行资产须绑定到可复核的同一身份。产品封包直接使用本轮测试通过的镜像。 | 镜像清单和产品回执绑定工件摘要。发行工具校验同修订记录、归档范围和摘要，拒绝缺件、替换或重新生成的未测工件。 | 归档替换、测试后漂移、发行矩阵及独立重建。[产品](../../tests/system/test_product_composition.py) · [矩阵](../../tests/qualification/test_release_matrix.py) · [发行](../../tests/qualification/test_software_release.py) |
| INV-07 资格与授权完整性 | 技术和模型证据只支持相应结论。许可、放行签收、发布权限、物理和生产资格分别遵守其适用条件。 | 治理门以受审树、授权记录、实际 CI 与工件为输入。必需依据缺失或过期即拒绝晋级。工位按已授权产品范围验收。 | 缺签收、错修订、缺权利依据、旧 CI 和摘要漂移。[治理](../../tests/qualification/test_governance.py) · [晋级](../../tests/qualification/test_release_staging.py) · [实物资格](../../tests/qualification/test_qualification.py) |
| INV-08 架构与知识一致性 | 公共术语、代码、输入格式、CLI、硬件事实、测试与发行说明须语义一致。重要事实各有一个权威来源，其他页面引用或生成。 | 接口维护者更新契约与用例，文档用实际入口和现行 Schema 生成参考。独立 QA 用正式安装包复跑消费者路径。 | 离线构建检查链接和帮助，仓外消费者核对实际接口与行为。[权威入口](README.md) · [离线文档](../../tests/qualification/test_docs.py) · [安装回归](../../tests/integration/test_installed_engine.py) |

## 有效输入身份

| 输入 | 权威来源和锁定依据 |
| --- | --- |
| 项目、硬件、平台与依赖包 | 解析清单选定的可达源码、头、测试向量、包内容和注册数据进入 IR，以范围相对路径和内容摘要锁定。源、包或配置漂移须重新 configure。 |
| 生成输入 | Resolver 输出静态资源绑定与初始化代码。后端按冻结配置生成编译输入，并核对实际编译依赖，不能自行选择另一组 Provider 或 ABI。 |
| 编译、汇编和链接 | GNU 发现实际驱动阶段、有效选项、宏、预处理输入、工具子程序、汇编依赖、链接脚本和运行库。SDCC 按 ABI、内存模型、地址空间及实际工具和库核验，记录预处理输入和链接输出。接口调用方须声明头文件与符号依赖。 |
| 宿主环境和工具 | 适用环境键取冻结值，编译器、解释器、本机辅助工具及被解析的库使用内容身份。受控构建须声明 OS、解释器和工具版本。没有内容依据的外部系统访问超出可复现范围。 |
| Native-owned SDK | 平台锁定 SDK 修订、已选 SDK 与 Python 输入和实际编译工具。SDK 拥有 CMake、Kconfig、生成、启动及调度，后端复核实际配置和编译输入。SDK 与工作目录可重定位，缓存只能使用与冻结输入相符的结果。 |
| Python 插件及外部命令 | 按入口、发行包、实际文件、传递依赖和声明的额外命令、环境或文件核验。Python 审计仅覆盖被检查的事件和阶段。使用已授权执行的代码，运行权限与文件、进程或网络隔离由操作系统提供。 |
| 执行器、模型与夹具 | 锁定执行入口、适用工具、模型与向量。模型实际观察、退出状态和工件摘要共同形成回执。第三方执行器对真实观测及其外部输入负责。 |

锁格式及后端的公开限制以对应实现和契约测试为准。锁定期间无法解释的实际依赖应当拒绝。缓存失效时重建或报错，并保留上一次已验证工件的历史身份。[CLI 与插件入口](cli.md) · [后端实现](../../host/src/xplat_engine/backends/) · [工具输入](../../host/src/xplat_engine/infrastructure/tool_inputs.py)
