# XPlat 原始平台架构与实现进度

原始目标是让产品开发者在仓库外写一份业务组件，声明所需的能力，在不同板卡和执行环境上选择满足契约的实现，最后从同一工程入口取得可追溯的产物。衡量软件平台的一个直接问题是，接入新组件或更换外设实例时，产品开发者需要改哪些文件。

## 平台如何组成一个产品

| 层次 | 维护的事实与边界 | 产出 |
|---|---|---|
| 硬件与产品描述 | Architecture、Core、SoC Family、Part、Board、Product Target 可组合。一板可有多 SoC，一颗 SoC 可有异构核，一个 Target 可产 Boot 和 App 两个镜像。Board 给出连线和可用实例，产品负责引脚、分区、组件和实例的具体选择 | SoC 硬件事实、板级资源图、每核每镜像的产品需求 |
| Contracts | 编译器与存储空间、PAL、可选 OSAL、Device、Service。接口写明上下文、阻塞、超时、并发、缓冲区归属、取消和最终完成的关系 | 能被不同 Provider 重跑的一组契约用例 |
| Providers 与执行环境 | 可由寄存器、厂商 SDK、RTOS、Host 模型实现。裸机主循环和 RTOS 任务都可驱动同一状态机。G4 的定时器触发 ADC 等实时通路可使用厂商接口。Platform-owned 与 Native-owned 下启动、调度和外设各只有一个所有者 | 按目标选择的源码、静态绑定或有必要的动态设备实例 |
| Components | Link、Boot、Update、Control、存储、算法可分别构建、独立测试。普通组件声明能力及契约版本，由调用者提供上下文和缓冲。Boot 独立于 App 构建，共享已定义的镜像及存储契约 | 可供 MCU 与宿主应用直接使用的版本化组件 |
| Resolver 与 Host Tools | 读取产品、Profile、硬件和组件清单，选择 Provider，检查能力参数、资源占用、初始化依赖和预算。分别调用适合目标的工具链或原生构建，再执行测试、打包、烧录与调试 | 解析图、选中源码、确定的初始化次序、链接配置、锁文件、固件与证据 |

设备端以受限 C99 为基线。Nano、Tiny、Standard、Advanced、Host 表达资源策略，组件以具体能力作依赖。比如 Nano 可以静态链接逐位 CRC；板上有 CRC 单元时，只有多项式、初值、反射和输出规则都满足，才能替代软件实现。经典 AVR 的程序空间、8051 的不同指针类型、C28x 的非 8 位 C 字节都有独立验收意义。[原始契约与内存约束](../%E6%9E%B6%E6%9E%84%E5%9F%BA%E7%BA%BF.md)

## 原定的五阶段与验收

| 阶段 | 开发内容 | 可以复核的完成条件 |
|---|---|---|
| 一　最小架构闭环 | AVR ATmega328P 裸机、STM32G4 + FreeRTOS、Linux POSIX，共用 GPIO/UART/Time 契约及 RingBuffer、CRC、Codec、FSM、Logger | 一个仓外工程通过统一 CLI 把同一份通信组件分别编入三个后端，用同一组帧和超时向量检验结果；每种环境分别记录执行证据 |
| 二　验证异构性 | 8051 + SDCC 验证地址空间和 ABI，CH32 验证 RISC-V；ESP-IDF 与 Zephyr 保留原生启动、驱动及构建所有权 | 对每个元组分别记录编译器、内存模型、链接结果和实际运行层级，能新增目标而无需在业务层加入型号条件 |
| 三　形成组件生态 | 设备模型、带参数的能力与资源解析、Boot、OTA、通信、存储、包管理 | 独立消费者可安装、替换实现和离线重建；冲突可定位到实例和申请者；Boot 与协议可独立使用 |
| 四　工业级工程能力 | 多板多镜像、HIL、故障注入、签发、诊断、量产和可复现发布 | 由同一产品清单取得各镜像，独立重建并验签；在指定板卡修订下演练断电、回滚或救援，并保留工位记录 |
| 五　领域 SDK | Robot、IoT、工业控制、消费电子各自组合平台能力 | 以机器人为例，控制板、网关和遥控节点共享通信契约，可在 Host 运行联调；领域依赖只进入选用它们的产品 |

G0–G5 是第一款三板参考产品的发布资格门，覆盖单板、协议互通、更新、试产和签收。该台账最初有 28 项。平台通用程度由上表的消费者场景单独判定。第 1 阶段已有软件可以在没有实板的条件下开发和测试，物理时序、断电及产线指标需在对应设备上签收。[产品发布门与时间窗口](roadmap.md) · [支持等级及实物证据要求](qualification.md)

## v0.3 可组合平台的软件交付

当前宿主引擎、原生 SDK 和已测目标以 v0.3 的矩阵为准。统一 IR 已覆盖仓外组件与目标、五个必需执行元组、两个原生 SDK 及 CH32 的 CPU/内存模型。实例和资源在配置阶段求解，四板产品逐镜像通过执行方可封包。[十二项验收](../v0.3/acceptance.md) · [模块职责和历史迁移](../v0.3/architecture.md)

## PR #36 时的源码与变更

| 范围 | 可复核的实现 | 尚需交付 |
|---|---|---|
| 工程预览 v0.2.0-preview.1 | C99 帧编解码和五个基础组件、Linux/AVR/G4 工程、G4 的裸机与 FreeRTOS 路径、ESP32-S3 原生工程、离线工具与资源冲突检查、G4 Boot/App、S3 OTA 参考实现 | 原 Host 配置只接受预设应用。AVR、G4 有固定配方。引用一个新组件不会自动改变这些工程的链接输入 |
| XP-029 的静态组合 | 仓外项目拥有应用和组件清单，Resolver 遍历声明依赖，按契约主版本、资源策略及显式 Provider 选择 C 源码，生成可查看的图与锁。相同的遥测组件可在 Linux、ATmega328P 裸机、G474 裸机换用逐位或四位查表 CRC | XP-030 已接入原 Link 与 G4 FreeRTOS。实例级硬件绑定、参数化约束及自动初始化排序由 XP-031 跟踪。现有支持矩阵另记物理结果 |
| 后续平台范围 | 工程预览已有资源文件、参考板、原生端口和故障模型可复用 | 8051/CH32/Zephyr 的通用端口、多架构内存模型、完整 PAL/OSAL、硬件描述导入、领域 SDK 和生产验收 |

原预览的 Host Resolver 对应用名单的限制可在旧提交中复核，Makefile 的输入也固定。XP-029 的验收从仓外新建应用开始，经两个真实实现的链接结果检查，再到 MCU 固件。[预览版本的 Resolver](https://github.com/X-Gen-Lab/xplat/blob/eb84c9567d6860cfe307f2ce32d70328ef2cbc21/xplat.py#L157) · [预览版本的构建输入](https://github.com/X-Gen-Lab/xplat/blob/eb84c9567d6860cfe307f2ce32d70328ef2cbc21/sdk/Makefile) · [XP-029](https://github.com/X-Gen-Lab/xplat/issues/32)

## 从仓外复核静态组合

在平台检出目录运行以下命令。将最后两条分别用于已经安装 AVR-GCC 和 Arm GNU 工具链的环境。

```sh
XPLAT="$(pwd)/xplat.py"
python3 "$XPLAT" init /tmp/xplat-instrument --template component
cd /tmp/xplat-instrument
python3 "$XPLAT" configure
python3 "$XPLAT" test --locked
python3 "$XPLAT" package --locked
python3 "$XPLAT" build --target avr --profile nano
python3 "$XPLAT" build --target g474-bare --profile standard
```

`project.json` 选择应用 `example.telemetry`。应用依赖外部组件 `telemetry.reading`，组件使用 `checksum.crc16` 契约。把 `providers` 中的 `crc.bitwise` 改为 `crc.nibble` 后重新 configure 并 test，可对照 `build/host/current/composition.json` 和 `link.map`。选用查表实现再指定 Nano 会在 configure 阶段报出 `lookup_table` 策略冲突。各目标的编译产物、Host 进程退出码和两个芯片模型读出的 CRC 各自核验。[输入清单、向量与模型复跑命令](../../examples/composition/README.md)

`project.json` 及组件清单也可采用 YAML（扩展名 `.yaml` 或 `.yml`，需要 PyYAML）。这里的能力匹配到契约主版本，`uses` 声明和 Profile 只检查模块声明的策略。真实峰值内存、RTOS 服务可用性、ISR 延迟需分别测量或验证。原方案的 SemVer 范围求解、SoC/Board 编译、外设实例与参数求解仍分别列入后续交付。

清单中的路径以声明文件所在目录为基准。选中模块导出的头文件目录加入编译器搜索路径，来自不同文件的同名公共头会在配置时报出双方路径。可以使用带组件前缀的头文件名。多个候选满足同一主版本和自身 Profile 声明时，产品指定 Provider；选中项的依赖随即单独验证。编译器和目标文件约束、跨模块查找及依赖环由 Resolver/构建器检查。[清单 JSON Schema](../../platform/schemas/composition.schema.json) · [实测记录](../../engineering/records/xp029-composition/)

XP-030 已将同一仓外 Link 产品的传输、时钟和执行器接入 Host、AVR 裸机与 G4 FreeRTOS。三端经统一 CLI 回放冻结向量、部分帧超时与恢复。两颗 MCU 的 UART 与 GPIO 观测来自指令模型，实板检查在 XP-013 单独登记。[三端执行记录](../../engineering/records/xp030-link/README.md) · [XP-030](https://github.com/X-Gen-Lab/xplat/issues/33) · [XP-031 板级资源组合](https://github.com/X-Gen-Lab/xplat/issues/34) · [XP-032 8051 与 SDCC](https://github.com/X-Gen-Lab/xplat/issues/35)
