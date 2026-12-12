# XPlat v0.4 工程交付与验收入口

本版服务于在仓库外编写组件、适配硬件、生成多板固件和验证交付包的开发者。平台从已发行的 v0.3.0 演进，改动集中在已安装的 Host Engine、可独立消费的设备 SDK、工程知识库和发行验收。版本实际放行由标签、三份独立回执、对应提交的 CI 和公开资产共同确定。[v0.3 实测基线](../../engineering/records/v0.4/baseline.md) · [发行记录](https://github.com/X-Gen-Lab/xplat/releases)

## 从工程输入到发行

```mermaid
flowchart LR
  A["仓外组件、板级声明与产品描述"] --> B["Host 解析能力和资源"]
  B --> C["锁定 Build IR 及静态绑定"]
  C --> D["选中的后端、契约和设备代码"]
  D --> E["宿主或 MCU 模型观测"]
  E --> F["独立 QA、Review 和发行判定"]
  F --> G["SDK、产品与可核验的软件发行"]
```

| 工作包 | 原来的约束 | 本版可观察结果 |
|---|---|---|
| M0–M2 | 设计信息散落在聊天、旧计划和工具说明中 | 仓内总指令连接愿景、术语、长期路线、规范、ADR 和可执行任务图。CLI 参考及 Schema 表从实际源码生成，离线知识库能搜索中文并校验链接。[工程入口](../../AGENTS.md) · [资料导航](../README.md) |
| M3 | 安装入口向 SDK 数据目录查找 Python。历史参考脚本和正式构建共用内部实现 | 安装包拥有 CLI、工程装配和冻结计划的执行权，用户工程和 SDK 数据目录可以独立移动。7 种历史配置有独立锁回放入口。[迁移地图](../development/host-migration.md) |
| M4–M8 | 设备公开类型固定为 UART。业务需要自行处理分段 I/O 的进度和存储所有权 | 产品可指定仓外新设备契约和多个实例，板级扩展能补充既有硬件。实际 C 源使用静态初始化数据。C99 流组件支持调用方缓冲区、有界工作、回绕时钟及取消。[设备 SDK 规范](../specifications/universal-sdk.md) · [独立消费者](../../tests/independent/field_meter_qa.py) |
| M9 | 参考产品和平台共用发行版本。原生产门也输出容易误读的软件状态 | 平台、参考产品独立版本化。软件门绑定受审 Git 内容、不同角色的观测与重建工件。两名隔离构建执行者各自生成完整资产；发布另行核验 main 上的 CI、文档、原生 SDK 和工件。[发布门](../development/governance.md) · [发行工具](../../engineering/release/software_release.py) |

实际目录与依赖方向、六个子系统、主机和设备两个平面的技术选型见[总体架构](../architecture/overview.md)。C99 公共子集、Python 3.10+、JSON/YAML 边界、GNU/SDCC 与原生后端的适用条件见[工程规范](../specifications/standards.md)。当前工作包使用 XP-040–XP-049；长期里程碑与审批边界见[路线图](../roadmap.md)和[任务依赖](../../engineering/governance/backlog.json)。

## 支持、资源与证据

| 执行环境 | 执行证据与解释 |
|---|---|
| Linux x86-64 / POSIX | 从 wheel 建立仓外工程并运行实际进程，检验读写、部分进度、错误及安装包边界。 |
| ATmega328P 裸机 | AVR-GCC 生成固件，simavr 观察串口及数字输出。板级附加描述能改变输出，引脚重定义在解析阶段报错。 |
| STM32G474 裸机 / FreeRTOS | GNU Arm 分别生成两种执行域的固件。Renode 检验双 UART 或调度器驱动的通信。 |
| AT89S52 / SDCC | C52 模型执行固件，观察不同地址空间、校验、拒绝和恢复。 |
| CH32V203 | RISC-V 编译和 CPU/内存模型执行，对应已测 ISA、ABI 和存储配置。 |
| ESP32-S3 / ESP-IDF；Zephyr native_sim | 两个原生 SDK 各自构建仓外工程，借助 QEMU 或 native_sim 观察实际软件输出。 |

发行中的 `support-matrix.json` 按上述八个元组列出板修订、域、编译器、SDK 来源、静态资源与测试记录。资源值以每个后端的测量范围为准。覆盖门逐文件测量五个 Python 装配模块的分支、五个可移植 C 源文件的可执行行，门槛均为 90%。未列入分母的文件包括构建后端、产品封包器、头文件形式的基础组件和各板 Provider。复跑命令为 `python3 engineering/release/release_coverage.py --output /tmp/xplat-core-coverage.json`。运行时栈峰值、最坏中断延迟、板级电气时序、断电及长期可靠性须在具体工位测量。[矩阵实现和原始字段](../../engineering/release/release_matrix.py) · [独立 QA](../../engineering/records/v0.4/independent-qa/README.md) · [物理资格](../engineering/qualification.md)

在同一 stream-transfer 业务源、五步输入向量和给定工具链下，AVR 裸机完整示例的 Flash 为 1550 B、静态 SRAM 为 35 B；G474 FreeRTOS 完整示例为 4405 B 和 1920 B。两者均有真实编译、链接、芯片模型输出及锁摘要，数值不含运行栈。GPIO 示例在 simavr 的第 10001 个模拟周期读取寄存器。用于复核各次开发观测的原始 Git 修订由 `engineering/records/v0.4-preflight` 分支保留。[SDK 实测输入与结果](../../engineering/records/v0.4/sdk-model-results.json)

## 安装、复建及交接

下载签收版本的 wheel、SDK 或产品包，以及同一发行的 SHA256SUMS，按发行说明在仓外安装并执行 configure、build、test、package、verify。SDK 源包含独立的 Make 测试和安装入口。发行共十件，含源分发、验证包、支持矩阵、资格声明、SPDX 和迁移说明。形式化的软件验收使用 Git 历史、两次重建回执和本次资产。公开 Release 正文保留构建器回执和原 CI 链接，供 Actions 工件到期后继续核验。[安装与迁移命令](../releases/0.4.0.md) · [从零建项](../guides/developer.md) · [独立发布渠道核验](../../engineering/records/v0.4/independent-release/README.md)

旧版没有部署历史协议或镜像，依据已经记录的新品基线进行软件验证。实物工位尚未提供，生产台账中的 17 个原始工作项另行跟进。对于 XPlat 自有代码和未提供许可证的上游，按 SPDX 中记录的范围处理授权；已识别的第三方组件保留来源、许可证和补丁记录。[资格台账](../../engineering/governance/qualification.json) · [上游来源](../../engineering/governance/upstream-assets.json) · [后续版本](../roadmap.md)
