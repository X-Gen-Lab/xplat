# 依赖规则和质量门

Host 的装配方向是 `CLI → 产品或单目标服务 → Resolver → Catalog 和 Model`。Build 将冻结计划交给 Backend，Verification 读取和验证工件及执行回执。Platform 以数据和设备实现供 Host 装配。Engineering 调用工程入口并记录资格证据。

| 所有者 | 主要输入及相邻依赖 |
| --- | --- |
| `cli` | 解析命令并调用 workspace、product、build、resolver、catalog、verification 等服务。 |
| `workspace` | 生成或检查消费者工程，调用 Catalog、Resolver、Product 及插件入口。 |
| `product` | 冻结节点及其关系，复用 Build 和 Verification。 |
| `build` | 消费 Resolver 的计划、Model、Backend、Verification、插件和系统基础能力。 |
| `resolver` | 使用 Catalog 的声明、Model 的规则和基础 I/O 完成装配。 |
| `catalog` | 读取、验证和定位声明，依赖 Model 和基础 I/O。 |
| `backends` | 执行冻结模型，通过插件契约和基础 I/O 调用工具。 |
| `verification` | 根据 Model、执行器和输入身份读取实际执行证据。 |
| `plugins` | 从声明的入口获取内容闭包，使用基础 I/O。 |
| `model` | 保存领域契约、输入表示和校验规则，使用通用基础能力。 |
| `infrastructure` | 处理文件、进程、环境和归档等非业务能力。 |

精确允许关系由检查器中的 `LAYERS` 定义。Python 检查解析绝对、相对和函数内导入，检查非法跨层引用以及循环。批准的动态入口及内容身份绑定有独立规则和运行测试。运行时导入、编译与链接验证由各自生命周期消费实际输入。[Host 导入门](../../engineering/quality/host_dependencies.py)

设备契约可以使用明确声明的契约头。组件通过声明依赖取得其他组件的公开头，通过能力选择取得 Provider。Provider 可以使用受目标或原生环境控制的依赖。静态门检查跟踪文件、组件归属、硬件和 Schema 引用及可识别的 C 包含关系。真实编译器依赖文件和符号表负责断言选定目标下实际生效的边。[Platform 依赖门](../../engineering/quality/platform_dependencies.py) · [系统不变量](../specifications/system-invariants.md)

| 门 | 执行与证据 |
| --- | --- |
| G01 仓库布局 | 在干净检出运行 `python3 engineering/quality/check_architecture.py`。输出含跟踪文件数及违规路径，失败退出非零。 |
| G02 架构依赖 | 同一命令报告 Host 导入图和循环，核心调用外部工程代码时失败。 |
| G03 C 依赖 | 静态门确认公共契约及可识别的平台头，完整检查运行编译与链接依赖测试并保留诊断。 |
| G04 Schema 与清单 | 静态门用 Draft 2020-12 元模式检查公开 Schema，再校验检出的声明、身份、引用和跟踪输入。Resolver 回归验证实际消费语义。 |
| G05 契约兼容 | `bash engineering/ci/check.sh` 运行主机和适用的器件测试，合同差异导致非零退出。 |
| G06 ABI 与存储 | 固定交叉工具链执行 ABI、内存银行、别名和预算的测试，产物目录保留真实链接镜像、计量与工具身份。 |
| G07 资源所有权 | 解析和执行夹具测试验证资源申请者、冲突诊断及模型权限。 |
| G08 构建闭包 | 冻结和漂移测试以实际工具、SDK、头、库和插件输入验证拒绝路径。 |
| G09 失败传播 | 事务与产品测试检查退出、超时、尝试身份、工件替换及旧资格撤销。 |
| G10 八目标执行 | 固定环境由发布矩阵运行适用模型，两个原生 SDK 发出各自执行回执。日志及工件应归属候选提交。 |
| G11 仓外消费 | 独立消费者工作流使用已安装 Host 和外部清单，输出实际构建、执行和拒绝结果。 |
| G12 发行闭包 | 分发回归从 sdist 复建 wheel 并验证清单。软件组装与核验还检查 SDK、产品、SBOM 及摘要。 |
| G13 独立重建 | 双重建工作流在隔离作业中生成同修订的锁和工件清单，比较摘要不同则失败。 |
| G14 文档一致 | 离线文档工作流读取实际命令帮助、Schema 和 Git 跟踪源，验证文件路径和锚点。 |
| G15 授权与签收 | 资格门读取适用权利记录、精确候选证据和独立签收。缺失条件阻止正式晋级。 |

G01 至 G09 和 G11 至 G14 提供合并审查证据。G10 与 G13 要求完整固定环境。G15 决定正式晋级。分支规则的远端生效状态由维护者按实际配置和读取结果确认。[Host 与产品检查](../../.github/workflows/ci.yml) · [八目标组装](../../engineering/release/release_matrix.py) · [独立双重建](../../.github/workflows/reproducibility.yml) · [文档工作流](../../.github/workflows/docs.yml)
