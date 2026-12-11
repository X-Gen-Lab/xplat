# 技术、命名与版本约定

## 实现基线

| 层 | 基线与选择条件 |
|---|---|
| Device SDK | 公共组件以受限 C99 为目标。逐组件声明所需整数类型、C 字节位数、地址空间、对齐、工具和库；硬件浮点、原子、线程、堆和 64 位运算均为按需能力。 |
| Host Engine | Python 3.10+。JSON 可离线读取；YAML 使用选装解析器。JSON Schema 管字段，Resolver/后端负责语义和真实 ABI、链接检查。CLI 和未来 IDE 共享 Host API。 |
| 构建与执行 | GNU Host/AVR/Arm/RISC-V、SDCC 或固定版本的原生 SDK 按注册目标选择。Make、CMake、Ninja 是适用工程的工具。simavr、Renode、uCsim、Espressif QEMU 与 native_sim 各有观测边界。 |
| 工程资料 | UTF-8、LF、Markdown、Mermaid、机器可读 JSON 证据。C 接口在头文件使用 Doxygen 兼容注释。仓库样式检查和 clang-format 版本由贡献规范锁定。[工程规范](../../CONTRIBUTING.md) |

编写可移植数据格式时，定义线上的 octet 顺序、长度与校验。用显式编码和解码访问字段；Harvard/分离地址空间用目标 ROM 引用。组件需要 8 位 octet 或 `uint8_t` 时声明 ABI，无法提供该语义的目标在解析或编译中拒绝该组件。[组件 SDK](link-v1.md) · [8051 ROM Provider 接口](../../platform/providers/bsp/mcs51-rom/include/xp_mcs51_rom.h)

## 标识和文件名

| 对象 | 规则及实例 |
|---|---|
| 新公开 C API | 函数 `xp_<module>_<action>`，类型 `xp_<name>_t`，宏与枚举值 `XP_<MODULE>_<NAME>`；模块私有函数用 `static`。已有公开 `xplat_*`、`rt_*` 在其已发布契约下维护。 |
| Python | 包和函数 `snake_case`、类型 `PascalCase`，面向消费者的入口在包元数据或公开模块声明。 |
| 能力 / Provider / 硬件 | 能力用可解释的点分领域名（如 `checksum.crc16`）；Provider 标示实现（如 `crc.bitwise`）；硬件和修订使用小写稳定 ID。准确字符集合由各自 Schema 和解析器控制。 |
| 文档 | 新文档文件名用英文 kebab-case，中文正文，英文标识符与可复制命令。每一页写清读者、适用版本或用途，引用契约、代码或证据。历史路径保留原有链接。 |

## 接口与版本变更

1. 接口所有者记录输入范围、空输入/错误、状态转换、资源与缓冲区归属和生命周期、并发和 ISR、阻塞/超时/取消、恢复和 ABI 约束。对同步函数说明返回时资源何时可复用；对异步函数须定义终态竞争和最后访问时机。[现有单字节流契约](../../platform/contracts/io/rt_stream.h)
2. 能力的契约主版本、组件或 Provider 的发布版本、输入 Schema 版本、平台发行版本及产品版本分别管理。组件清单选择能力和契约主版本。功能或 ABI 不相容时引入新契约主版本，说明迁移和旧消费者复验；单纯更改函数前缀也会影响链接。
3. 已签收的格式保留原测试向量和历史工件。改字段或默认值时同时提交读取新旧输入的决定、错误诊断及回归；构建输入变化须重新 configure。发布前检查交付清单、实际公共符号、锁和旧产品的离线核验。[历史矩阵](../v0.3/acceptance.md) · [分发边界](../../host/packaging/README.md)
4. Profile 定义默认资源策略，具体产品按链接后 Flash/静态 RAM 设预算。栈、并发、ISR 响应、功耗和长期运行要求单独测量并说明条件。样例或板模型的结果只登记到它执行过的范围。[实际测量样例](../../examples/composition/README.md)

### 各版本号的发布者和迁移触发条件

| 对象 | 身份及变化的处理 |
|---|---|
| 平台发行 | 维护者按 SemVer 发布 X.Y.Z，安装包元数据、Git 标签和发行清单应指向同一软件版本。在承诺稳定的接口上作兼容修复升 patch，兼容扩展升 minor，破坏兼容性升 major。0.x 的兼容窗口和迁移逐次在版本说明公布。[平台版本](../../VERSION) · [安装元数据](../../pyproject.toml) |
| 软件组件与 Provider | 各自的 `id + version` 标识不可变发布，修复也产生新版本与摘要。离线注册表支持三段稳定版本和 caret：`^1.2.3` 允许到下个主版本之前，`^0.2.3` 允许到 0.3.0 之前，`^0.0.3` 仅选 0.0.3。变更约束后重新求解并生成包锁。[离线求解和恢复](../engineering/registry.md) · [版本约束回归](../../tests/host/test_registry.py) |
| 公共 C API / ABI | 能力由 ID 和契约主版本选择。函数签名、类型布局、返回/所有权/并发语义、不兼容的 ABI 变化须登记新契约及消费者迁移范围，分别编译链接运行旧/新契约。[CRC v1](../../platform/contracts/service/crc16/xplat_checksum_crc16.h) |
| Manifest | 每类文件的 `schema` 选择数据格式。更改必填项、字段含义或默认行为时，记录旧输入可重放或被明确拒绝的条件。[组合](../../platform/schemas/composition.schema.json) · [产品](../../platform/schemas/product.schema.json) |
| Build IR / Lock | IR 的 `format` 标识装配数据表示，锁的 `format` 标识重放规则；工具链指纹和源摘要另行锁定。未知格式要求迁移或重新 configure；已知格式的工具或输入漂移会让锁定构建失败。[构建锁回归](../../tests/integration/test_composition_build.py) |
| Hardware Package | 当前嵌入平台或工程的硬件描述按文件路径、Schema、内容摘要进入工程锁。变更路由事实、内存或时钟时重新 configure 并做目标回归。单独发布的硬件包版本由发布者管理；本基线的硬件 Schema 未要求独立 SemVer 字段。[硬件 Schema](../../platform/schemas/hardware.schema.json) |
| Board | `Board.id + revision` 标记 PCB 或工程修订。一个硬件包可描述不同修订。改实际布线须另给修订与相应测量；工程修订只能继承相符范围内的软件证据。[具体修订](../../platform/hardware/boards/nucleo-g474re/contract-v1.json) |
| Product | 产品所有者给出独立的 `id + version`。成员镜像、工具或锁变化按候选重新验证并核对工件摘要，平台升级可继续消费同一产品版本。[四板清单](../../products/robot-lab/product.json) |
| Firmware Image | `image` 名区分 Boot/App 等独立链接目标，实际映像有内容摘要。支持带版本的更新封装时，固件版本、镜像格式和安全计数分别由选中格式及更新策略管理。普通 ELF/HEX 身份可由锁与摘要确定。G474 更新示例分别设置应用版本、计数及最小 Boot 版本，原生 ESP-IDF 用自己的元数据验证。[镜像生成](../../examples/hardware/g474-boot/build.py) · [更新策略](../engineering/update-layouts.md) |
