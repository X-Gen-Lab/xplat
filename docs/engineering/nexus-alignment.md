# Nexus 工程规则与 XPlat 实施边界

2026-12-03 通过 GitHub REST API 读取默认分支、提交、完整 Git tree 和选定原文。Nexus 默认分支为 `main`，本次核对的提交为 `8b4f02e2148182da67cd1b037222ce8b9206484e`，提交日期 2026-12-01，README 标注源码版本 0.2.1。下文链接固定到查阅版本。上游 CI、实体设备、分支保护和发行签名均须另取运行或服务端证据。[提交](https://github.com/X-Gen-Lab/nexus/commit/8b4f02e2148182da67cd1b037222ce8b9206484e) · [上游总览](https://github.com/X-Gen-Lab/nexus/blob/8b4f02e2148182da67cd1b037222ce8b9206484e/README.md)

## 核心判断

Nexus 已有平台核心、SoC/Board 事实、静态资源规划、装配工具、独立源码 SDK 与测试合同。XPlat 同时面向 AVR、G4、ESP-IDF 和 Linux，当前工程验证的是异构产品如何组装、构建与交付。将 Nexus 视为合适目标上的候选运行时和工程治理参照，能够保留 8 位资源预算与 ESP-IDF 的原生所有权。引入任何上游运行时代码前，要有精确消费者构建、契约结果、许可核对和资源差额。[平台所有权](https://github.com/X-Gen-Lab/nexus/blob/8b4f02e2148182da67cd1b037222ce8b9206484e/docs/explanation/ownership.md) · [支持矩阵](https://github.com/X-Gen-Lab/nexus/blob/8b4f02e2148182da67cd1b037222ce8b9206484e/docs/reference/platforms/support.md)

### 多仓边界在上游已实际运行

| 仓库／位置 | 当前责任与证据 | 对 XPlat 的处理 |
|---|---|---|
| Nexus 主仓 | Core、Arch、I/O、可选 OS、公共组件、硬件事实、源码 SDK 共存一仓。第三方通用库在 ext，硬件依赖在 vendors，精确 gitlink 配合 dependencies 的来源锁。 | 借用精确依赖与关闭未选代码的规则。需要平台公共行为时，用已发布接口或固定源提交作为输入。 [维护规则](https://github.com/X-Gen-Lab/nexus/blob/8b4f02e2148182da67cd1b037222ce8b9206484e/AGENTS.md) · [gitlinks 定义](https://github.com/X-Gen-Lab/nexus/blob/8b4f02e2148182da67cd1b037222ce8b9206484e/.gitmodules) |
| nexus-examples | 默认分支快照 `1553ab15e86e16ddc865b33d156c62499b321f9b`，其中 external/nexus 与 dependencies/nexus.lock.json 共同固定 **795d8009310e705ddb643f7fad6e790992db26e2**，其源码 tree 为 9bd4aae3dd3c3d04cb792c2b1a23eef1a80100cb。这个提交和本次 Nexus main 快照不同。 | 同一安装包可由独立工程在干净目录消费。升级所选 SDK 时重新构建示例，重新执行 ABI、功能与资源检查，保留原有锁定组合。 [示例说明](https://github.com/X-Gen-Lab/nexus-examples/blob/1553ab15e86e16ddc865b33d156c62499b321f9b/README.md) · [消费者锁](https://github.com/X-Gen-Lab/nexus-examples/blob/1553ab15e86e16ddc865b33d156c62499b321f9b/dependencies/nexus.lock.json) |
| 产品工程 | Nexus 将执行者、私有 PCB、产品协议策略、分区、认证和恢复留给产品；示例仓将演示应用、recipes、模板与私有材料区分。 | 无需为实现该边界立即迁移仓库。XPlat 仓可保留公开参考板与合成台架数据，真实产品清单、设备身份及工厂配置由相应产品维护。 [平台约束](https://github.com/X-Gen-Lab/nexus/blob/8b4f02e2148182da67cd1b037222ce8b9206484e/AGENTS.md) · [示例责任](https://github.com/X-Gen-Lab/nexus-examples/blob/1553ab15e86e16ddc865b33d156c62499b321f9b/README.md) |

### 仓内真实入口和可执行规则

| 主题 | 核查到的上游规则 | XPlat 采用范围 |
|---|---|---|
| 代码和文本 | C/C++、CMake 四空格、80 列目标、同行左花括号、星号靠类型；YAML 两空格，Makefile 用 tab。公共声明用反斜杠 Doxygen 描述上下文、deadline、所有权与失败；实现说明硬件顺序。两类文件头有不同元数据要求。 | 新增接口说明缓冲区何时可释放，驱动说明 IRQ 停止和错误后恢复；多语言文件遵守各自语法。 [编码规范](https://github.com/X-Gen-Lab/nexus/blob/8b4f02e2148182da67cd1b037222ce8b9206484e/docs/development/coding-standards.md) · [EditorConfig](https://github.com/X-Gen-Lab/nexus/blob/8b4f02e2148182da67cd1b037222ce8b9206484e/.editorconfig) |
| 暂存区与提交 | pre-commit 4.3.0、clang-format 14.0.6、gersemi 0.29.2；hook 涵盖 staged 风格、离线文档、按变更执行 workflow lint、TDD 与 commit-msg。提交头类型限定 feat/fix/docs/style/refactor/perf/test/build/ci/chore/revert，scope 与 ! 可选，Git 自动生成的部分 merge/revert 标题有专门规则。 | 使用本仓实际存在的测试和工具。XPlat 自建门禁应表明所查范围；同名命令需要独立实现和实测。 [hook 配置](https://github.com/X-Gen-Lab/nexus/blob/8b4f02e2148182da67cd1b037222ce8b9206484e/.pre-commit-config.yaml) · [提交头检查器](https://github.com/X-Gen-Lab/nexus/blob/8b4f02e2148182da67cd1b037222ce8b9206484e/scripts/ci/check_commit_message.py) |
| TDD 与评审 | 行为变更及修复先执行可解释的 RED，再以最小变更取得 GREEN，记录回归。纯文档及等价整理运行相应检查。公共接口、IRQ、并发、持久化和恢复的改动由独立审查者复核；PR 记录触发、契约、目标及原始证据。 | 新改动按真实顺序保存测试结果。遗留实现首次补覆盖时记录当前状态，不得事后重构历史失败。 [开发流程](https://github.com/X-Gen-Lab/nexus/blob/8b4f02e2148182da67cd1b037222ce8b9206484e/docs/development/workflow.md) · [PR 模板](https://github.com/X-Gen-Lab/nexus/blob/8b4f02e2148182da67cd1b037222ce8b9206484e/.github/PULL_REQUEST_TEMPLATE.md) |
| 工程与交付证据 | 上游提交阶段报告 commit-tools、qualification=false；完整验证分 Native Debug/Release/ASan/TSan、独立工具域、ARM 链接、SDK 消费及实板结果。命令、退出码、源/config/工具/镜像身份及新鲜报告关联。 | 建立 XPlat 自己的证据层级。Host、simavr、ESP32-S3 QEMU、MCU ELF 和板上 HIL 分别陈述；支持声明按完整目标元组核对。 [工程合同](https://github.com/X-Gen-Lab/nexus/blob/8b4f02e2148182da67cd1b037222ce8b9206484e/docs/reference/contracts/engineering.md) · [CI 定义](https://github.com/X-Gen-Lab/nexus/blob/8b4f02e2148182da67cd1b037222ce8b9206484e/.github/workflows/ci.yml) |
| 配置与构建 | TOML schema 2 是装配权威，SoC/Board 使用 JSON，解析为不可变 typed IR 后生成静态 C；拒绝未知字段、冲突与旧配置。CMake target 是软件依赖权威。外部先 find_package(Nexus CONFIG REQUIRED)，再互斥选 nexus_add_platform 或 nexus_add_runtime；每个构建目录一套工具链、装配。 | 产品级清单负责 target/image 关系；接入 Nexus 时保留该目标的原生装配，避免在 XPlat 再维护一份 pin/DMA 映射。AVR 和 ESP-IDF 继续使用已验证入口。 [构建合同](https://github.com/X-Gen-Lab/nexus/blob/8b4f02e2148182da67cd1b037222ce8b9206484e/docs/reference/contracts/build-system.md) · [CMake 消费指南](https://github.com/X-Gen-Lab/nexus/blob/8b4f02e2148182da67cd1b037222ce8b9206484e/docs/guides/cmake-consumption.md) |
| 生命周期 | 同一控制器只有一个活跃 owner；typed factory 返回已有只读视图。ACCEPTED 借用请求，直到 acquire 观察到 SETTLED；发布前撤回 IRQ、队列与硬件引用，排空失败隔离存储。应用负责执行者和退出。 | 拟接入的异步 Provider 测取消与真实完成的竞争、调用者存储及重复使用。当前同步 C 帧核心仅声明已满足的同步语义。 [所有权合同](https://github.com/X-Gen-Lab/nexus/blob/8b4f02e2148182da67cd1b037222ce8b9206484e/docs/explanation/ownership.md) · [维护规则](https://github.com/X-Gen-Lab/nexus/blob/8b4f02e2148182da67cd1b037222ce8b9206484e/AGENTS.md) |

Nexus 的维护规范还明确 KISS、YAGNI、DRY 和 SOLID 的嵌入式含义。对 XPlat 评审时，可以检查一个实在的变化是否需要新间接层、事实是否只有一处权威、Provider 更换后 deadline/借用/完成语义是否保持、调用简单 GPIO 是否额外引入异步状态或堆。处理同名硬件前须核对勘误、共享资源、终态与回收顺序。间接调用增加的 Flash 和每实例 RAM 可用相同目标和优化配置的 map 量化。[上游编程原则](https://github.com/X-Gen-Lab/nexus/blob/8b4f02e2148182da67cd1b037222ce8b9206484e/AGENTS.md#3-编程原则执行)

Nexus 固件 C11、必要汇编及主机测试 C++17 的规定作用于 Nexus 代码。其生产 SoC 有 STM32F4 和 STM32F1 的限定器件与模式；vendors 中确有 G4 厂商依赖，但树中相应生产包没有 G4。其 Native 模型是显式测试入口，维护方标注物理 HIL 为 not_executed。XPlat 的 C99 帧组件、AVR 实现、G474 工程和 ESP-IDF 原生端口继续按自身证据签收。[构建入口](https://github.com/X-Gen-Lab/nexus/blob/8b4f02e2148182da67cd1b037222ce8b9206484e/CMakeLists.txt) · [SoC 目录](https://github.com/X-Gen-Lab/nexus/tree/8b4f02e2148182da67cd1b037222ce8b9206484e/soc/stm32) · [G4 依赖锁](https://github.com/X-Gen-Lab/nexus/blob/8b4f02e2148182da67cd1b037222ce8b9206484e/dependencies/stm32g4-hal.lock.json) · [资格说明](https://github.com/X-Gen-Lab/nexus/blob/8b4f02e2148182da67cd1b037222ce8b9206484e/docs/reference/platforms/qualification.md)

## 避免重复开发的功能清单

上游 components 已有 COBS framing、XMODEM、Modbus、CANopen、MCUboot scratch swap、静态运行时、控制算法、FlashDB/LittleFS、设备驱动等。应按具体算法、线格式、硬件需求和恢复语义评估。COBS 与当前 XPlat 的 0x7e 分隔转义帧互不兼容；即使两者都实现 framing，也不可直接替换线上协议。[组件索引](https://github.com/X-Gen-Lab/nexus/blob/8b4f02e2148182da67cd1b037222ce8b9206484e/components/README.md) · [COBS 组件](https://github.com/X-Gen-Lab/nexus/tree/8b4f02e2148182da67cd1b037222ce8b9206484e/components/protocols/framing)

在同一组织的公开仓库中，还核对到下列独立项目。链接均指向读取到的具体提交。发现代码与声明仅作为接入评估依据，许可、上架发布状态、当前实板资格以及授权需按具体包确认。

| XPlat 工作项 | 已有实现与应采用的边界 |
|---|---|
| Link | xgen-link 是 C11 协议栈，已有组帧、路由、可靠单播和调用方提供 PHY/时间/工作区的合同。当前 C99 回显帧只作为互通验收样本。未来引入真实协议，需要版本协商、公开线向量、Host 交叉对端与小 MCU 空间实测。 [xgen-link](https://github.com/X-Gen-Lab/xgen-link/blob/a1ce1dfa72107274345722fa8aaafaf9fa8e0da4/README.md) |
| Boot、Update、多板发行 | universal-boot 负责设备端签名验证、下载、安装和试运行，universal-boot-tools 生成 UFI1/UFR1，universal-boot-host 协调传输和多板确认。若采用这条路径，产品清单适配已定义的封装并交叉验签。XPlat 研发包的签名、ESP-IDF 原生 Bootloader 与现场设备的安全启动分别签收。 [设备核心](https://github.com/X-Gen-Lab/universal-boot/blob/80816ea110b42855a0f8d4f79ba28f0a16803562/README.md) · [离线制品工具](https://github.com/X-Gen-Lab/universal-boot-tools/blob/bfc284e86504d622b1dd57a3ebeae82936fca24b/README.md) · [主机协调](https://github.com/X-Gen-Lab/universal-boot-host/blob/de0c8ee024708287259ca5df3ac19eb99d1413b2/README.md) |
| 基础组件 | 已有 xgen-bytes、xgen-crc、xgen-containers、xgen-memory、xgen-status。逐包评估 C11 能力、ABI、来源、存储和测试。CRC 现有 CRC16 MODBUS 与本帧的 CRC16/CCITT-FALSE 参数不同，两者需要独立能力 ID 或显式参数。 [Bytes](https://github.com/X-Gen-Lab/xgen-bytes/blob/76b8cca9418d9f16914c61f95e34d6c48ae46c56/README.md) · [CRC](https://github.com/X-Gen-Lab/xgen-crc/blob/0d286f40899ba3479a9f0ae13e399d75dab331b3/README.md) · [Containers](https://github.com/X-Gen-Lab/xgen-containers/blob/f727a11304786a1bf7be1a57ec5dafca16f0cfb2/README.md) · [Memory](https://github.com/X-Gen-Lab/xgen-memory/blob/353e4b4f66316bb55a1ef2b52ad64e5e64aa3d9d/README.md) · [Status](https://github.com/X-Gen-Lab/xgen-status/blob/58919927dfb5aedd305cc972485e126a7cdb17c5/README.md) |
| 工程质量与机器人产品 | xgen-quality 为独立 Python 主机工具；引入前核对版本、许可和命令覆盖。xgen-balancebot 是独立机器人项目。将其作为未来产品消费者候选需使用其实际板修订和项目接口，不能继承演示三板的兼容结论。 [质量工具](https://github.com/X-Gen-Lab/xgen-quality/blob/ddd42d4b7eb8c8b744a019015d6ad412f78c10fe/README.md) · [机器人项目](https://github.com/X-Gen-Lab/xgen-balancebot/blob/2b8c5b6c7a211c1853554b928996b7c4d295e29f/README.md) |

## 接入决策与验收

1. **治理先行。** 仓库维护人落地本仓可运行的最小质量门禁与 PR 证据模板。禁止把 Nexus CI 文件、仓库保护设置或上游测试结果直接计作本项目通过。
2. **Nexus 适配试点。** 若成品需要上游已维护的 F1/F4，选一条确切板与后端，锁 commit/tree，独立消费者先编译与链接，再用现有协议向量检验适配器；记录增加的 Flash、静态 RAM、栈余量和唯一硬件 owner。未选该组合时无需引入整套上游依赖。
3. **协议与更新采用独立消费试验。** 先对齐上游格式和恢复语义，再建立跨实现向量、升级失败恢复与版本兼容表。若上游 C11 或存储约束超过 AVR 预算，应保留小型可配置实现及独立资格结果。
4. **产品与许可由实际责任方决定。** 改动公共库通过对应仓库的变更流程交付，产品独有策略留给产品。此核查仅有公开资料读取与本地文档写入，无上游修改或远端设置变更。
