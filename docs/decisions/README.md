# 架构决策记录

ADR 说明两个以上合理选择之间的长期取舍。API、数据模型或其所有权、依赖方向、目标支持、发布或证据信任边界发生变化时，作者随对应 Issue 和实现 PR 提交决策。仅修正已约定行为时，用回归测试及变更说明记录。

| ID | 状态 | 决策与适用范围 |
|---|---|---|
| v0.3 ADR-01–05 | Accepted，v0.3 | 归档原文涵盖可扩展目标、锁与 IR、静态绑定、执行域和证据门。[原始决策](../v0.3/architecture.md) |
| ADR-0006 | Accepted | 权威事实、六子系统、公共知识与版本化证据的边界。[决策](0006-authority-and-boundaries.md) |
| ADR-0007 | Accepted | 可断网阅读、搜索和复核的文档构建。[决策](0007-offline-documentation.md) |
| ADR-0008 | Proposed | 可达 Provider 的固定资源申请及两种 UART 契约的迁移。[决策](0008-provider-hardware-claims.md) |
| ADR-0009 | Proposed | 执行镜像、产品测试与公开发行证据的事务边界。[决策](0009-execution-and-release-evidence.md) |

| ADR-0010 | Proposed | 收敛工作区、历史入口隔离和构建身份变更。[决策](0010-consolidated-workspace.md) |
| ADR-0011 | Proposed | 实施依赖门和版本化证据边界。[决策](0011-architecture-gates-and-evidence.md) |
| ADR-0012 | Proposed | 原生 SDK、板级装配与固件身份。[决策](0012-native-sdk-integration.md) |
| ADR-0013 | Proposed | 软件验收、双侧重建和模型证据的适用范围。[决策](0013-software-qualification.md) |
| ADR-0014 | Proposed | 源码 SDK、Cortex-M 启动与交付边界。[决策](0014-source-sdk.md) |
| ADR-0015 | Proposed | 硬件事实、装载、状态、执行与恢复。[决策](0015-software-recovery.md) |

每项决策使用 `NNNN-kebab-case.md`。标题给出 ID 和主题，正文依次写状态、日期、关联 Issue/PR、背景、候选选择、决定、收益与代价、验证和后续条件。提案状态为 Proposed，合并的独立评审确认后为 Accepted，放弃为 Rejected。替代旧决定时，写新 ADR，将旧条目标为 Superseded 并双向链接。已发布版本的原始理由由相应标签保留。

同一技术决定在架构总览和 API 文档中只保留引用。申请重大边界变化时，PR 同时列出受到影响的 ABI、消费者、迁移和回归路径。[维护流程](../../AGENTS.md)
