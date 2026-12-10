# 平台术语

| 名称 | 唯一含义及区分依据 |
|---|---|
| Architecture | 指令与基础内存模型，包括 C 字节位数、端序、地址空间等。 |
| Core | 具体 CPU 核类型与执行能力。一颗 SoC 可含多核。 |
| SoC / Part | SoC 给出共享片上外设、时钟与路由；Part 选择特定器件、存储区、封装和引出的信号。 |
| Board / revision | PCB 连接与可用资源，以及对应修订。参考修订可能是工程约定，需要实物单独确认。 |
| Execution Domain / Runtime | Domain 标识核心、地址空间和执行所有权；Runtime 提供主循环、任务或事件循环的行为。 |
| Contract / Capability | Contract 是有版本和可观察行为的接口；Capability 是可声明、可匹配的需求或供给，包括可选参数。 |
| Component / Provider | Component 是可版本化复用的源码单元；Provider 实现特定契约。一个组件可依赖多个能力。 |
| Device / Resource | Device 是有独立身份、资源和状态的设备实例；Resource 是引脚、父计数器、DMA 请求、内存区等可分配事实。 |
| Profile | Nano、Tiny、Standard、Advanced、Host 等资源与功能策略。适用性由能力、ABI 和实际预算决定。 |
| Target / Image | Target 固定板、ABI、执行域、工具和后端等构建条件；Image 是在一个目标上独立链接的程序或固件。 |
| Node / Product | Node 是产品内的一块逻辑板或设备，标明板修订；Product 组合节点、镜像和依赖拓扑。 |
| Package / Registry | Package 是可按版本和摘要识别的分发单元；Registry 是发现或离线恢复这些单元的目录。 |
| Build IR / Lock | IR 为已经作出的装配决定；Lock 固定输入、工具、指纹和应重放的配置。 |
| Evidence / Qualification | Evidence 记录可追溯观测；Qualification 是责任方在指定产品、范围和版本上的验收结论。 |

字段拼写与可选项以对应格式为准。[清单与硬件规范](README.md)
