# 平台长期路线图

路线图决定能力的先后顺序。资源、硬件和上游可用性由每个迭代评估。完成以合并记录、可重放验收和版本门为准。v0.3.0 已交付可安装的 CLI、声明式目标、静态装配和软件验收记录。[v0.3.0 验收](v0.3/acceptance.md)

| 版本方向 | 交付对象 | 晋入下一阶段的依据 |
|---|---|---|
| v0.4 · Architecture & Universal SDK | 平台维护者、仓外 SDK 消费者 | 工程治理、规范、Host/Device 依赖、公共 C 契约与组件、文档和独立软件验收可在干净工程复跑。 |
| v0.5 · Package & Hardware Ecosystem | 组件、Provider 与板包作者 | 第三方可发布版本化包，新板由事实与 Provider 接入；锁定恢复、来源与许可有负向测试。 |
| v0.6 · Native SDK & Espressif Ecosystem | 使用 CLI 的固件团队 | 环境诊断、构建、工具链与已授权板的调试流程有端到端消费者验证。 |
| v0.7 · Product Engineering | 多板产品维护者 | 单板证据可追溯到产品，各成员的升级、恢复、诊断与实际试验有独立记录。 |
| v0.8 · Domain Platform | 机器人、物联网和工业领域团队 | 领域 SDK 可独立安装并消费稳定接口，领域策略和安全分析由产品负责。 |
| v0.9 · Stabilization | 长期维护与集成团队 | 核心契约、迁移和支持期明确，异构矩阵、故障回归、资源基线通过独立复查。 |
| v1.0 · Universal Embedded Development Platform | 承诺支持的具体产品与部署团队 | 按公布元组完成兼容性、交付、维护和资格验收，有足够证据支撑其支持等级。 |

## 当前迭代

当前是 [v0.6.0 工程候选](releases/0.6.0.md)。V06-M0 至 V06-M9 覆盖基线、原生 SDK、板包、工具链、组件、设备和服务、固件、开发体验与多板产品。独立审查、交付和资格核验仍在本次迭代内。

v0.4.1 的历史工程收敛记录如下。XP-050–XP-052 分别复核执行事务、构建输入闭包、物理资源与所有权。XP-053 管理供应链、授权和发布治理。XP-054 负责最终候选的完整验收、双重建和独立签收。前置条件、验收要求和状态由工程台账维护。[工作包与依赖](../engineering/governance/backlog.json) · [缺陷与验收](../engineering/governance/iteration.json) · [恢复 PR](https://github.com/X-Gen-Lab/xplat/pull/65)

XP-040–XP-049 属于公开 v0.4.0 的历史记录。已有上游接入、镜像和资格记录按原版本保留。HIL 由具备板卡、精确修订、测试范围和授权的产品工位验收。[历史发行](releases/0.4.0.md) · [资格验收](engineering/qualification.md)
