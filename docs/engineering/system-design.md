# 系统工程设计与上游集成

**工程基线 · 2026-12-03。** XPlat 负责跨目标的选择、构建和产品交付。目标已有原生框架时，启动、驱动、中断和调度服从该框架的所有权。对于资源受限的目标，可以直接编译一份可测的 C99 组件。第一批工程同时保留 AVR 的直接调用、STM32 的裸机与 RTOS 两种执行方式，以及 ESP-IDF 的原生应用。跨平台能力通过同一协议输入和独立的行为证据核对。

## 1. 与 X-Gen-Lab 现有项目对齐

| 所有者 | 已核对的实现 | XPlat 的接入决策 |
|---|---|---|
| Nexus | C11 的 core、arch、io、os、soc、boards，schema-2 TOML + SoC/Board JSON 到静态 factory 的装配链。该修订公开声明的生产 SoC 包为 STM32F4 和 F1 | 后端接收精确 SDK 修订、assembly 文件及其摘要，调用上游 CMake。首先用上游 Native／F407 工程作消费试验。G474 单独审查、移植和验证，当前 G474 镜像由本仓 port 构建 |
| nexus-examples | apps、recipes、configs、templates 及独立的 Nexus 依赖锁 | 当作外部消费者，复用一个公开装配做烟雾测试，记录示例锁实际指向的 Nexus 提交。平台 API 的变更由这类仓外消费者检测 |
| xgen-link | C11 链路协议，自有配置、静态工作区、可靠发送及步进 API，安装包导出 xgl::xgl | 作为单独的通信组件接入。保持现有 frame.demo 线协议标识。加入新的静态工作区、两端互通、重发与时钟回绕契约测试之后再声明 xgen-link 能力 |
| xgen-crc、xgen-bytes、xgen-containers、xgen-memory、xgen-status | 独立基础库。xgen-crc 头文件的 CRC16 实现为 MODBUS | 只选择满足协议参数与许可的实现。当前 frame.demo 所用 IBM-3740 有不同的多项式、反射和输出编码。缺省的 crc.bitwise 继续对应本地 C99 实现 |
| universal-boot、universal-boot-tools、universal-boot-host | 分别拥有设备端升级引擎、主机镜像/发布工具、在线更新/机群编排。device 工程已有 F103RB 和 F407G-DISC1 参考配置 | 通过镜像工件与布局摘要交接，G474 的 Flash 后端、分区、入口和恢复需要独立适配。Host 打包器可收纳 UFI1 工件。S3 使用 ESP-IDF 对应的镜像和更新途径 |
| xgen-balancebot | 机器人产品仓拥有 firmware、hardware、protocol、host、ros2 | 由产品仓维护私有硬件、接线、控制参数、协议版本和装配。XPlat 只接收产品明确提供的资源与交付约束 |
| xgen-quality | 独立质量工具 | 作为有版本的主机工具接入，运行记录关联提交。质量工具不会成为目标固件的链接依赖 |

可公开读取的组织仓库及本次 Nexus 源码树均未发现独立 `X-Gen-Lab/nexus-hal`，该地址的公开 API 查询返回 404。工程索引使用当前可验证的 `nexus/io`、`nexus/soc`、`nexus/arch` 路径。新增独立仓的记录应附可访问的仓库身份、提交和接口清单。[Nexus 基线](https://github.com/X-Gen-Lab/nexus/tree/8b4f02e2148182da67cd1b037222ce8b9206484e) · [外部示例](https://github.com/X-Gen-Lab/nexus-examples/tree/1553ab15e86e16ddc865b33d156c62499b321f9b)

组件接入的审查材料应同时包括公开头文件、依赖锁、授权说明和对应行为测试。xgen-crc 的来源文件明确记载授权仍待确认。将某个仓加入候选清单只记录技术关联，对外分发另行核对许可。Nexus 顶层 MIT 与各子模块的许可证分别记录。[CRC 公共头](https://github.com/X-Gen-Lab/xgen-crc/blob/0d286f40899ba3479a9f0ae13e399d75dab331b3/include/xgen/crc/crc.h) · [CRC 来源及授权](https://github.com/X-Gen-Lab/xgen-crc/blob/0d286f40899ba3479a9f0ae13e399d75dab331b3/PROVENANCE.md) · [Nexus 许可证](https://github.com/X-Gen-Lab/nexus/blob/8b4f02e2148182da67cd1b037222ce8b9206484e/LICENSE)

## 2. 目录、依赖与数据所有权

下表右栏是拟演进的职责与路径。物理迁移按第 5 节分批执行。每个逻辑 ID 对应一个权威数据来源，派生视图携带其输入修订和摘要。

| 当前可用入口 | 目标职责与建议路径 | 迁移约束 |
|---|---|---|
| platform/contracts/host-v1.json | platform/contracts/ 保存标识、行为和契约主版本。候选实现和资源实例增多后分别迁往 platform/providers/、platform/hardware/ | 当前 catalog 集合同一 Host 的契约、provider 版本、源码绑定和独占资源，优先完成这条真实链路。旧 v1 输入作为兼容测试 |
| platform/components/frame.demo/component.json；platform/sdk/include、platform/sdk/src | platform/components/frame.demo/ 保存元数据，未来 portable 代码可移入组件自己的 include/、src/ | 现有 platform/sdk/Makefile、公共头及函数保留到迁移结束。对外公布的 include 路径可用转发头兼容，实现仅编译一次 |
| platform/ports/avr、platform/ports/g474、platform/ports/esp32s3 | platform/hardware/{socs,boards}/ 保存事实，platform/providers/{hardware,os,native}/ 保存实现，examples/ 保存可执行组合 | 板修订能限制芯片能力。IDF 目标继续由 CMake 组件向上游注册。本地 G474 启动文件只在其平台拥有的镜像编译 |
| examples/host.json、examples/product-three-node.json | projects/ 或产品仓保存产品目标、实例选择、预算和分区；examples/ 留可公开的具体组合 | 目标单元是“产品板实例、板修订、执行域、镜像角色”。同型号多个实例可以各自使用 USART2。发布清单锁定每个角色的实际文件 |
| xplat.py、tools/product.py、engineering/release/verify_release.py | tools/ 分出解析、后端、发布验证。xplat.py 提供稳定入口 | Host CLI 和已有项目 schema 1 在迁移中可用。产品清单 format 1 和项目 schema 1 独立演进 |
| platform/sdk/tests、tests、simulation、platform/ports/* 中的仿真夹具 | 原组件继续拥有契约测试，tests/ 负责跨组件和产品验证，板包拥有夹具 | 同一固定字节向量在 Host、模拟 CPU、实板重放，保留每一层的独立结果 |
| build/、platform/ports/*/build/；engineering/records/、platform/dependencies/cache/ | build/&lt;目标&gt;/&lt;镜像&gt;/ 放临时生成文件；engineering/records/ 放有意归档的制品与测量；缓存按摘要寻址 | 生成头、链接片段、依赖安装目录均可重建。发布时复制受审镜像和证据，禁止从可变构建目录推断版本 |
| engineering/governance/backlog.json | engineering/governance/ 维护工作分解、负责角色和阶段验收 | Issue 或项目视图引用工作项 ID，工程产物通过证据路径或提交与之关联 |

**编译依赖方向。** 产品装配选择组件与后端。业务组件只包含契约或基础库头；硬件后端可以包含供应商头；设备端的任何一层均不依赖 Python 工具。生成的绑定 C 程序可以同时引用组件和选中的后端，保持协议核心独立编译。升级 Boot 和 App 各自链接；它们用分区、镜像版本和状态记录交接。Host 工具消费产品与板元数据，构建原生后端，最后由产品包聚合。密钥标识可进入交付清单，私钥由签名服务持有。

## 3. 一次解析的输入、输出和失败行为

**已有 Host 入口。** examples/host.json 选择 frame.demo。组件清单声明 checksum.crc16 和 host.console 主版本 1，独占 stdio.stdout。platform/contracts/host-v1.json 为它们列出 crc.bitwise@1.0.0 与 libc.stdio@1.0.0 及绑定源文件。CLI 按项目、组件清单和 catalog 检查选择，构建 Host 应用并形成锁。这里的 crc.bitwise 名称描述已编入 SDK 的实现。要引入第二实现，还需实现源码绑定切换，并以相同向量验证两者的产物。[当前组件清单](../../tests/fixtures/history/frame-demo.json) · [当前 Host catalog](../../tests/fixtures/history/host-catalog.json) · [示例工程](../../tests/fixtures/history/host-project.json)

**下一批后端的目标流程。**

1. 固定索引摘要，校验 schema 及所有引用。每个组件带版本、接口主版本、源包身份，每个 provider 带可选目标、工具链、语义参数以及绑定来源。
2. 求解每张镜像的需求闭包和资源占用。如串口按 irq、引脚、时钟域归属一个所有者，并验证产品引脚可达。对多个可用 provider 要求可重放的选择依据。对不满足项返回组件、能力、完整目标、冲突资源及配置来源。
3. 将选中的上游 revision、toolchain、编译选项、组件/include 闭包、板型与分区摘要、生成器版本锁定。构建后端接收不可变的已解析输入；在 Nexus 路径，传给其源码 SDK 同一份 assembly，产出其静态 C 绑定；在 IDF 路径，记录 sdkconfig 和 flasher_args。
4. 对每个 ELF、HEX、bin 检查链接地址、槽容量和哈希，在产品包中按目标和角色保存。兼容元组至少包括板实例、板修订、镜像角色、线协议版本、Boot 最低版本。Host 验签使用独立配置的信任根。目标签名验证和安全计数器另挂设备测试记录。

**所有权例外要显式登记。** 普通构建依赖形成有向无环图，运行时收发消息可以互相回送。Nexus typed factory 取得已有、静态的设备接口，应用拥有任务与存储。项目只能有一个复位入口、向量表和底层调度器。S3 的 USART、FreeRTOS 和堆由 IDF 配置管理。AVR 的串口轮询无需创建动态设备表。共享时钟/定时器等资源可声明兼容的共享参数，通道号不能遮蔽父计数器冲突。

## 4. 关键接口与组件接入样例

| 契约入口 | 所有者与调度 | 接入判据 |
|---|---|---|
| xplat_link_init、xplat_link_feed、xplat_link_encode | 调用者提供状态及 payload，按 octet 喂入。产生 FRAME 后消费借用数据，再接收下一字节；编码到独立输出 | 测试分片、长度超限、错 CRC、过短输出缓冲及双实例交错。8 位 C 字节与确切 uint8_t、uint16_t 由编译器检查 |
| Nexus nx_uart_port_read_bytes、nx_uart_port_service、nx_uart_port_cancel | 适配器将实际已读长度和错误映射给协议执行者，需要应用服务才能推进的后端由同一执行者驱动 | 短读或超时保持未消费字节，DMA 等缓冲在完成定义的终态后才能归还。保留原生请求状态与可区分的错误码 |
| xgl_memory_requirements、xgl_init_static、xgl_step | XGen Link 按实例配置测量工作区大小/对齐，产品分配并绑定 PHY、时间源和工作预算。C11 目标分开构建 | 以原始 xgen-link 对端交互，额外检查不同工作区、可靠单播和复位。AVR 即使能交叉编译，仍须在可用 RAM 内运行并实测栈深 |
| uff_engine_open、uff_update_begin、uff_update_write、uff_update_end | Boot 拥有持久化事务状态、布局与安全计数器；App 仅通过其 SDK 报告确认 | 使用 upstream 的镜像工具/签名生成匹配 UFI1，意外复位后按持久化进度继续。主机上的产品 ZIP 验签与设备 Boot 验签各有证据 |
| find_package(Nexus CONFIG REQUIRED)、nexus_add_platform(ASSEMBLY …) | 作为独立构建后端消费上游 CMake SDK。外部产品决定采用 platform 或 runtime 导出 | 上游 C11 与本地受限 C99 可位于不同目标。跨边界用显式 C 接口和统一 ABI 选项，枚举宽度、结构对齐、浮点 ABI、内存模型有差异则从源码分别构建 |

接口定义及参数以相应修订的公开头为准。板级私有扩展可绑定到单个后端；跨进程、跨板和跨镜像接口序列化明确宽度、字节序、单位和错误值。首轮公开接口可以直接在下列源码及上游头中找到。[本地帧接口](../../platform/components/adapters/link-v1/include/xplat_link.h) · [Nexus UART](https://github.com/X-Gen-Lab/nexus/blob/8b4f02e2148182da67cd1b037222ce8b9206484e/io/include/nexus/io/uart.h) · [XGen Link](https://github.com/X-Gen-Lab/xgen-link/blob/a1ce1dfa72107274345722fa8aaafaf9fa8e0da4/include/xgl/xgl.h) · [UFF 更新引擎](https://github.com/X-Gen-Lab/universal-boot/blob/80816ea110b42855a0f8d4f79ba28f0a16803562/include/uff/update.h)

## 5. 迁移、兼容和供应链

M0–M4 表示代码迁移次序。立项资金与发布签收使用路线图的 G0–G5。先在 G0 完成 M0，G1/G2 完成 M1 并按实际目标选择 M2，G3 审核 M3 的实板恢复，G4/G5 执行 M4 的试产与独立接收。[里程碑与工作分解](roadmap.md) · [Host catalog 字段](catalog.md) · [上游工程约定](nexus-alignment.md)

| 顺序 | 工程动作 | 可以合并的证据与回退 |
|---|---|---|
| M0　固化行为 | 保留 Host 的 configure/build/test/package 和三个参考板的原生入口。把 Host catalog、组件 manifest 纳入锁定输入 | 旧 schema 1 项目通过，未知 provider、契约主版本不符及独占资源冲突失败。源或 catalog 变化使锁失配可见。回退使用原版本项目、工具和锁的完整快照 |
| M1　去重板事实 | 从 engineering/history/product.py 内当前已登记的三板角色/格式/地址迁到版本化板表。分别导入 AVR 的 HEX 地址、G4 map 与 IDF 分区表 | 双读迁移期间用旧/新解析比较三板五份工件。任一槽、映像范围或摘要不同则停止切换。保留独立的受信目标来源，防止随包提交清单自行扩大许可范围 |
| M2　复用原生 SDK | 从 Nexus Native 与 F407 开始，登记其可消费版本和已验接口。给 xgen-link 另设组件身份和线协议 | 保留 frame.demo 原向量、AVR 静态 RAM 和 Flash 基线。新后端须有独立构建与运行报告。需要协议升级的老产品继续固定旧依赖 |
| M3　设备升级 | G4 新建 Boot/App 两张 image，提供具体 Flash 后端并重新链接 App。S3 产品按原生 OTA 设计重新选择分区表。AVR 定义可复入救援方式 | 在每段擦写、试启动与确认窗口断电，检查是否回滚或可进入恢复。只有签名有效、版本策略允许、布局匹配的镜像才有安装资格 |
| M4　三板与交接 | 台架固化板号、供电、接线和工具链。将一次通过的证据包交给另一位操作者按文档重做 | 操作者离线重建、审核互操作版本、烧写、测量并复述恢复记录。产线替换板修订或依赖修订时回到受影响的门禁 |

**外部来源。** 需要保存上游组织与仓名、不可变提交、源码归档 SHA-256、补丁序列、许可证/NOTICE、依赖图、工具链身份以及结果 SBOM。使用组织镜像时记录镜像提交和原始上游的对应关系。许可证未定的候选包保持“待授权”状态。私钥按发布角色分离并向适当的验证端单独配置公钥；发布包包含可核验的签名和标识。升级 SemVer 涉及 C ABI、线协议和镜像格式三条独立兼容链，换版本前运行各自的互通/迁移矩阵。[设备端版本与范围](https://github.com/X-Gen-Lab/universal-boot/tree/80816ea110b42855a0f8d4f79ba28f0a16803562) · [镜像和发布工具](https://github.com/X-Gen-Lab/universal-boot-tools/tree/bfc284e86504d622b1dd57a3ebeae82936fca24b) · [在线编排](https://github.com/X-Gen-Lab/universal-boot-host/tree/de0c8ee024708287259ca5df3ac19eb99d1413b2)

## 6. 三板路径与端到端故障

**当前状态。** examples/product-three-node.json 将 sensor、controller、gateway 映射到 AVR App、G4 FreeRTOS App、S3 Bootloader／分区表／App。三个样例分别是串口回显设备；固件里尚无跨节点路由器。AVR 固件 9600 baud，限 16 octet。G4 USART2 和 S3 UART1 都是 115200 baud，限 32 octet。三板独立仿真与共同打包已有证据。物理网络的协议选择、布线和互操作仍需实测。[产品输入](../../examples/product-three-node.json) · [AVR 仿真](../../engineering/records/avr/measurement.txt) · [G4 仿真](../../engineering/records/g474/renode-uart.txt) · [S3 仿真](../../engineering/records/esp32s3/qemu.txt)

**建议的第一种产品连线。** 在 AVR→G4 的点到点链路保持 9600 baud，用第二个已核准并可引出的 G4 UART 对接 S3 UART1，115200 baud。G4 端使用两个独立接收上下文、有限队列和唯一 TX 消费者；S3 的 TX17/RX18 继续由 IDF 驱动持有。实施前分配 AVR/G4 与 G4/S3 两对交叉收发和共地，核对 AVR 实际 I/O 电源、电平转换、板载调试器连线与可用引脚。为请求定义 node ID、sequence、方向、重复投递及超时；现有回显帧同形，两个回显器直连会形成回送循环。网关向传感器方向约定 16 octet 的端到端上限或明确分片。

| 故障或变更 | 注入点与预期行为 | 交付记录 |
|---|---|---|
| AVR 慢链路塞满或持续发送 | G4 网关按队列余量准入，超限给出 BUSY 或确定丢弃策略。接收端遇断帧后在下一个合法边界恢复 | 两段 UART 的逻辑分析轨迹、序列号、峰值队列、丢弃数、恢复耗时 |
| 模组错配、过长帧或 CRC 错 | 产品清单检查精确板修订与容量；运行中坏帧不得驱动下游动作，重同步后下一合法帧只交付一次 | 逐节点发出/接收计数与字节记录。固定向量复用三种 CPU 模型和真实串口 |
| G4 转发时复位、S3 得到重复命令 | 重建已知会话边界，按节点与序号去重；需要至多一次语义的操作持久化幂等标识并定义保留窗口 | 与复位原因和事务日志对应，恢复后同一外部动作次数符合产品协议 |
| 升级期间某板失联或断电 | 网关先核实版本互通和设备已持久化的位置，旧设备继续可恢复；整套产品记录部分升级状态并阻止不兼容组合进入运行 | 每张板记录旧/新镜像哈希、确认、回滚或救援结果。当前 AVR/G4 全区 App、S3 factory 示例的适用边界写入台账 |
| G4 控制期限被通信抢占 | 采样、PWM 和硬件保护保留高优先级；测量通信风暴下 ISR 抖动、任务栈峰和保护触发时间 | 结合控制器约束、示波器测量和工况保存实际最大值，超过产品限值即阻断发布 |

端到端签收需要产品包、三块板的身份、真实布线图、同一测试用例的每跳观测和失败后的可恢复状态。既有二进制的尺寸统计仅针对该构建及其静态段；新增第二串口、路由协议或 Boot 分区后重新测量。
