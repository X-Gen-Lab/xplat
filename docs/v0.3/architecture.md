# v0.3 可组合平台架构冻结

基准为 2026-12-10 的公开主线 `56fe8d9775854b52f575f6dcadadecec013ed5d0`。初次签收场景是一个仓外通信产品，仅通过清单选择板卡和执行器，在 Linux、ATmega328P、STM32G474 FreeRTOS 重放相同的线路和超时用例。8051 验证分离地址空间，G474 裸机验证设备实例与资源。软件发布和实板产品签收分开记账。[既有平台蓝图](../engineering/platform-blueprint.md) · [任务与判据](../../engineering/governance/v0.3.json)

## 所有权与依赖方向

| 边界 | 权威事实 | 使用方向 |
|---|---|---|
| 消费者工程 | 产品实例、镜像、业务依赖、逻辑设备名、资源和预算；可以新增组件与目标清单 | 声明需要的能力、实例、版本与资源 |
| 硬件包 | Architecture 给出端序、C 字节宽度与地址空间，Core 给出执行能力，SoC/Part 给出外设和存储，Board 给出可用路由、板号和修订；执行域给出启动和调度的所有者 | Resolver 只读取选中的事实和出处 |
| Host Engine | 解析、能力和资源检查、静态装配、构建 IR、可信构建及测试后端、包和证据 | Resolver 可读取模型；Backend 只消费已经作出的决策；CLI 调用公共引擎 |
| Device Contracts | 调用者提供的内存和生命周期、非阻塞 IO、时间与回绕、执行预算、错误和 ISR 语义 | 业务依赖契约。Provider 可调用厂商 SDK 或直接访问硬件 |

对象名固定。Component 是可复用源码单元，Provider 是契约实现，Device Instance 是一份有独立资源和状态的配置，Product Instance 是产品中的一块逻辑板。Target 绑定 ABI、工具链与执行域，Image 是独立链接和打包的结果。一颗芯片与一个镜像分别建模。L1 实物、L2 硬件模型、L3 Provider/原生 SDK、L4 执行环境、L5 契约与设备、L6 可移植组件、L7 领域 SDK、L8 产品表达职责。高频 PWM 和 ADC 通路可由产品选定的硬件 Provider 静态调用。

## 已接受的架构决定

1. **ADR-01　声明式目标与可信扩展**。内置目标按 `platform/targets/<id>.json` 发现，产品可在 `target_manifests` 引用仓外描述。目标定义 board、domain、image、backend、config、test，可提供默认能力绑定与 ABI 事实。包内引用以描述文件所在目录为准，`@xplat/` 以平台根为准。仅安装的代码或随平台分发的后端和执行器可以执行。产品清单指定后端标识。拒绝未知标识、路径越界、冲突身份和不满足的 ABI。
2. **ADR-02　工程输入在 configure 冻结**。resolve 生成可读的依赖图和绑定；configure 生成规范化 Build IR 和与字节摘要绑定的锁；build --locked 读取冻结结果并校验来源、生成输入及工具指纹。后端负责 probe、prepare、build、inspect 和可选的执行器，不能二次选择组件。安装的后端由 `xplat.backends` 等入口发现。IR 保留 target、profile、modules、providers、sources、headers、inputs，补充 build、board/domain/image、依赖、设备、资源、初始化、生成源码与测试计划。输入按工程根或平台根命名，可搬移。输出整组原子发布，失败后可继续使用上次成功的产物。
3. **ADR-03　显式资源规则与静态绑定**。先检查显式实例、类型、属性、路线和父资源的约束。计时器两个通道占用同一计数器时核对共享频率。合法共享要求参数相容，诊断要提供板修订和具体申请者。生成的静态对象和有序初始化进入真正的翻译单元，由消费者调用。Profile 启用某种策略，ABI 和硬件声明决定该策略能否实现。Flash 与静态 RAM 预算用链接结果执行，栈与实时性按测量条件另记。
4. **ADR-04　可移植执行与原生所有权**。裸机主循环、POSIX 和 FreeRTOS 可驱动同一 Link 状态机，每次推进有界，缓冲区与上下文由调用者持有。非阻塞同步 IO 与异步 DMA 有独立的所有权契约。ESP-IDF/Zephyr 等 Native-owned 目标沿用原生启动、调度和构建。Nexus、XLink、Universal Boot 由上游维护，适配器锁上游身份、许可证和工件，XPlat 归档自己的消费证据。工程参考 link-v1 的线路语义已冻结。
5. **ADR-05　验证层级与发布**。每份结果标记宿主进程、交叉链接、指令/外设模型或物理板，附输入版本和复跑入口。软件发布以五个 P0 元组、负向用例、独立重建和十二条门槛为准。生产签发、实板时序、断电和试产需要各自的实物及授权记录。

## 两条构建路径的迁移

| 56fe8d9 入口 | 本版迁移目标 | 正常入口的验收 |
|---|---|---|
| `xplat.py`、`engineering/scripts/workspace.py` 与旧 Host schema 1 | 可安装的 Host Engine，保留可执行的仓库入口和有明确迁移边界的历史工程 | 仓外新建、安装后运行、旧配置/锁拒绝或重放均有测试 |
| `engineering/scripts/composition.py` 及三目标枚举 | 目标包、模块模型、参数匹配和确定依赖顺序 | 增加仓外硬件描述无须编辑 Resolver；新源码确实参与链接 |
| `engineering/scripts/composition_build.py` 的 ABI 分支与启动文件 | 统一 IR、数据驱动 GNU 和 SDCC 插件、独立模型运行器 | map、机器类型、实际执行和锁定输入可核对 |
| `engineering/history/locked_targets.py`、各端 Makefile 与 FreeRTOS 原生归档 | 既有产品和旧锁作为兼容夹具；新工程复用 BSP/内核源码与新装配 | 旧七组配置和产品黄金包继续重建；同源 Link 经过新入口 |
| `engineering/scripts/resources.py`、`platform/hardware/reference-boards.json` | 新硬件包成为实例与约束的权威来源；历史资源格式可投影 | 兼容性测试和两个 UART 实例的真实编译用例 |
| `engineering/scripts/registry.py`、`engineering/history/product.py` 与旧产品证据 | 固定外部依赖、声明式产品镜像、验证与溯源 | 新产品包可干净重建；归档包保持其历史散列 |

## 分期与验收

M0 → M1。M1 的 IR 是 M2 通信、M3 设备、M4 异构和 M5 生态的共同接口。M6 消费这四项已验证能力，M7 复核 M6 和全部证据。实施先验证 M2，再验收 M3、M4，并把五个既有/新增目标逐步迁入相同入口。八周为原估算；进度通过可重放的变更验收。XP3 编号标识任务内工作包，同一软件能力只有一个 GitHub Issue。[完整工作包、依赖与十二项门槛](../../engineering/governance/v0.3.json)

| 阶段 | 验收证据 | GitHub |
|---|---|---|
| M0 | 当前基线、术语、五项 ADR、目录迁移和门槛 | [#37](https://github.com/X-Gen-Lab/xplat/issues/37) |
| M1 | 已安装 CLI、仓外目标和后端、可读 IR、输入变化拒绝 | [#38](https://github.com/X-Gen-Lab/xplat/issues/38) |
| M2 | 同一份业务源、三组运行记录、五条冻结线路向量和超时 | [#33](https://github.com/X-Gen-Lab/xplat/issues/33) |
| M3 | 双 UART 绑定和正向共享；引脚、DMA、父计数器、触发链等负例 | [#34](https://github.com/X-Gen-Lab/xplat/issues/34) |
| M4 | 五个 P0 元组实编和执行；单列 CH32、ESP-IDF、Zephyr 扩展的最高证据 | [#35](https://github.com/X-Gen-Lab/xplat/issues/35) |
| M5 | 固定上游来源、外部消费者真实链接或工件交互、离线及损坏拒绝 | [#39](https://github.com/X-Gen-Lab/xplat/issues/39) |
| M6 | 仓外机器人多板产品、成员镜像及资源/锁追溯、原子出包和完整性检查 | [#40](https://github.com/X-Gen-Lab/xplat/issues/40) |
| M7 | 从干净检出复跑、逐项软件资格记录、公开源与版本化产物 | [#41](https://github.com/X-Gen-Lab/xplat/issues/41) |

## 基线实测与发布约束

在新检出的 Linux x86-64 上，以 Host GCC 14.2、AVR-GCC 14.2、Arm GNU 12.2 重跑 `bash engineering/ci/check.sh`。162 项工程测试及 7 项升级模型测试通过。基准提交的两个隔离构建器也通过。原三板黄金包 SHA-256 为 `1e2ae944b90105969f0102b59f572c39557b36aa09458856d4333a4799ba4039`。AVR 遥测示例逐位 CRC 的 Flash/静态 SRAM 为 350/3 B，查表为 466/35 B，栈单列。[基准 CI](https://github.com/X-Gen-Lab/xplat/actions/runs/47067376960) · [AVR ELF 与复跑方法](../../engineering/records/xp029-composition/README.md)

M0 的定点覆盖测量以 `coverage run --branch` 分别运行 `test_composition.py`、`test_resources.py`。已有组件 Resolver 覆盖 95/110 分支，资源规则 33/34。使用 GCC `--coverage` 编译 `platform/sdk/src/xplat_link.c` 与 `platform/sdk/tests/link_contracts.c`，公共协议核心达到 98/100 行，71 个分支中 95.77% 两向计数的边至少被采用一次。发布目标按核心模块计，Resolver 与资源规则各至少 90% 分支、便携 C 契约核心至少 90% 行，关键拒绝行为逐条有断言。设备默认 Nano 路径检查最终符号的堆依赖。时延、栈和功耗随具体板修订和负载记录。

缺失执行器、未知硬件能力、超预算、旧锁格式不兼容、上游使用权未确定均要给出可操作的诊断。HIL 当前未签收；既有 28 项产品资格由原台账继续判定。扩展目标的进度分项展示。已声明支持范围中的 P0/P1 阻塞缺陷必须在发版前关闭。
