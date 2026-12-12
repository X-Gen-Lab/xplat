# 原生 SDK 集成规范

## 装配所有权

Host 对声明、目标能力、源文件集合、资源申请和发布事务负责。ESP-IDF 与 Zephyr 各自决定启动、调度、底层驱动和链接布局。切换 SDK 时仍使用同一个 Resolver、Build IR v2、Lock v3、执行回执和产品事务。具体边界见 [ADR-0012](../decisions/0012-native-sdk-integration.md)。

| 输入 | 核验位置 | 拒绝条件举例 |
|---|---|---|
| Target 的 framework、SDK commit、board | [版本记录](../../host/src/xplat_engine/model/native_sdk.py)、[编译器探测](../../host/src/xplat_engine/backends/native/esp_idf.py) | 非正式目标、非主处理器前缀、SDK 不一致、错误 ISA 或 ELF 机器号 |
| 组件声明和工程清单 | [解析器](../../host/src/xplat_engine/resolver/esp_idf.py)、[Schema](../../platform/schemas/composition.schema.json) | 组件名冲突、缺失文件、重复依赖、错误的私有包含目录 |
| 板、模组、设备、控制台和工位 | [硬件规范](hardware-model.md)、[硬件包](../../platform/hardware/) | 总线、电源、时钟、路由和独占资源冲突，控制台实际管脚漂移 |
| 配置与原生构建 | [分层配置](../../host/src/xplat_engine/backends/native/configuration.py)、[编译审计](../../host/src/xplat_engine/backends/native/input_audit.py) | 未知配置、未声明编译单元、编译器变更、从冻结集合外引入项目头文件 |
| 链接与封包 | [工件收集](../../host/src/xplat_engine/backends/native/firmware.py)、[布局核对](../../host/src/xplat_engine/model/flash.py) | 芯片、角色、ELF 身份、分区、容量或文件摘要不符 |

配置时在私有目录重建 SDK 工程。CMake File API 提供实际配置输入，compile_commands 提供源文件和编译选项，Ninja 提供编译依赖，目标 nm 和 MAP 提供链接证据。锁中分别保存源码、工具和解释器身份、配置摘要、翻译单元、命令摘要与构建时间基准。构建后再检查同一组输入。变更 SDK、产品配置、组件缓存或工具后必须在新目录重新配置，保留旧代及其原始锁以供审计。

## ESP-IDF 组件映射

每个可达的非应用模块生成一个 `xp_` 组件，模块名的点和短横线替换为下划线。应用、板级源和生成的设备绑定属于 main。模块依赖映射为公开 REQUIRES。模块清单的 `esp_idf.requires` 与 `priv_requires` 分别追加原生公开和私有依赖。两者不能重叠。目标 `config.requires` 补充应用私有依赖。每个源文件只有一个所有者。

- `include_dirs` 列出本模块声明的目录。`esp_idf.priv_include_dirs` 是其中只允许本组件直接使用的子集。头文件同时进入 headers。
- `kconfig` 指向本模块 Kconfig，`ldfragments` 指向显式冻结的链接片段。SDK 接受组件注册后重新核对路径、源和依赖。未声明的间接文件不应依赖本机工作目录。
- 第三方依赖通过独立准备阶段求解。项目 `esp_idf.manifest` 默认取工程根下的 idf_component.yml，`managed_lock` 指向 本地依赖缓存的 managed.json。Host 校验清单、原生 dependencies.lock、来自注册中心的版本、组件内容哈希、CHECKSUMS.json 和许可文件。构建只从暂存区取文件，把已经求解的公开和私有依赖加入 IDF 的 CMake 需求收集阶段。运行阶段关闭解析器联网更新。接入说明见[仓外工程指南](../guides/esp-idf.md)。

## 配置层次

默认值依次取自 Target 的 kconfig、SoC 的 soc_defaults、板的 board_defaults、已选模块的 defaults 和工程的 defaults。每一层指向有摘要的文件。每个片段中同一个符号只能赋值一次。相同含义的数值可以使用十进制或十六进制，输出保留原始表示。带依赖的开关允许通过 `# CONFIG_NAME is not set` 请求禁用。

工程可以通过 `esp_idf.overrides` 精确列出要改变的功能默认值。缺少相应冲突、重复列出、覆盖物理约束或其他层间冲突都会失败。即使 SoC 或板约束恰好与 SDK 基线相同也保持约束。SDK 配置后通过 kconfig_menus.json 比对已知符号，再与实际 sdkconfig 逐个比较。符号从未定义和符号已定义但因依赖关闭而缺省分别处理。Zephyr 使用原生 Kconfig 文件及有效值核对，不借用 IDF 的菜单。

提供 `esp_idf.partitions` 时生成固定文件名 partitions.csv，同时要求自定义分区开关和文件名一致。固件起始地址、控制台、Flash 容量和已启用的 PSRAM 总线需与板级事实相符。在最小 IDF 组件集合中，使用 SPIRAM 前将 esp_psram 加入使用模块的 priv_requires，否则菜单中可能没有该符号。分区样例见[网关分区表](../../products/esp-robot-gateway/partitions.csv)。

## 固件工件与计量

| 文件 | 核验方式及限制 |
|---|---|
| app.elf、app.bin、bootloader.bin | ELF 机器号、镜像头及芯片标识、分段长度、校验和、追加的 SHA-256 以及应用描述符中的 ELF 摘要。标准收集路径拒绝未知签名尾部，签名升级走独立验证工程。 |
| partition-table.bin、可选的 otadata.bin 和数据镜像 | 二进制分区表、MD5 开关、对齐、范围、OTA 插槽和回滚空间。按 SDK 声明逐个匹配角色及偏移。 |
| sdkconfig、flasher_args.json、flash-plan.json | 有效配置、已重定位文件名的烧录参数、按物理地址排序的角色、长度、摘要及完整分区列表。 |
| link.map、resources.json | 链接输入与段、esp-idf-size 处理了别名的物理银行、镜像和分区预算。 |
| build-ir.json、platform.lock、manifest.json | 装配、配置和文件身份。执行成功后另有 test-result.json，纯编译不会生成模型回执。 |

`application_bytes` 为 app.bin 文件长度。`flash_bytes` 为计划中各烧录文件长度之和。保留空间和容量分别见 `partition_reserved_bytes` 与 `flash_capacity_bytes`。`banks` 使用实际 MAP 的 esp-idf-size 结果，不能将同一 DIRAM 的指令和数据窗口再次相加。RTC 各段、从 Flash 载入的 RAM 数据和指令另列，避免重复计入物理总量。堆和栈峰值必须另有运行观测。主任务的配置栈、PSRAM 安装容量、启用状态与实际用量属不同数据。缺少可靠物理映射时拒绝依赖该数字的硬预算。

原生报告依据 esp-idf-size 合并别名后的物理内存区统计。主核 `internal_ram_bytes` 包含 C5 的 HP SRAM 和 P4 的 HP core RAM，低功耗与 RTC 区单列 `retention_ram_bytes`，未报告的区类为 null。全部非 Flash 区均有已知归属时才出具 `static_ram_bytes` 并允许硬预算，含主核与低功耗区。`ram_load_bytes` 另计 ELF 加载段的文件载荷，含 P4 的 `.spm.text` 和 `.spm.data`，按指令和初始化数据分列，避免重复计入物理总量。[历史候选口径](../releases/0.6.0-delivery.md)仅适用于对应提交。

受测系统只覆盖 Linux x86-64。保留实际工具清单、SDK 和构建环境以复验。版本覆盖范围见[版本说明](../releases/0.6.0.md)。模型、实板、生产和公开发行分别定级。
