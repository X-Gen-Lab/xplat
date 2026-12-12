# 硬件模型与资源所有权

## 选择与装配

Architecture 登记 ISA、字节顺序、位宽和地址空间。Core 描述计算能力。SoC 登记片上能力、引脚、信号、中断、时钟和可分配资源。Part 将这些资源限制到具体芯片和封装。可选的 Module 记录所装 Part、天线、可见引脚、内部占用和存储。Board 记录 PCB 修订、连接器、板级外设与可用路由。直接安装芯片的板也可以在 Board 层声明存储。

Target 选择执行域、ABI、编译器、Backend、Provider 及模型执行器。Product 申请逻辑设备和共享资源。Resolver 跟踪参与解析的每一份输入，汇总各层标识和 ABI 能力。选用 ESP-IDF 时，SDK 的目标芯片必须与 SoC 一致。

同一板只引用 `module`、`part`、`soc` 之一。存储由最接近装配的单个层级声明，容量使用字节，`psram_bytes` 为正时需要 `psram_mode`。同一芯片可以配不同容量和走线。具体板型、资料出处、SDK 核对命令和仓外板示例见 [ESP 参考板指南](../guides/esp-hardware.md)。

## 信号、引脚与硬接线

- `gpio_matrix.function` 为矩阵功能号。外设 `matrix` 规定可用矩阵信号及 `in`、`out` 或 `inout` 方向。固定 IO MUX 的信号、物理脚和功能号由 `pinmux` 规定。矩阵型 SoC 的路由必须覆盖两者的信号并集。混合线路用 `matrix_signals` 指明走矩阵的信号，其余信号使用固定 `function`。直接 GPIO 路由只允许绑定自己。
- 引脚使用范围由芯片、封装、模组和实际连接器取交集。输入专用脚禁止输出。未引出、模组内部和板上预留的脚对普通设备、裸资源申请及测试夹具同样关闭。启动绑带默认保留，明确接到启动控制台或板载器件的绑带只允许该线路使用。
- `console` 命名一条 UART 路由，由 Target 持有。板卡 `onboard` 中的每条路由必须与同名 `reserved` 引脚集合完全一致，且不得覆盖模组或其他用途。未绑定时线路由板持有。只有请求板卡原有的指定路由时，线路才能交给该设备。板级扩展无权添加这类授权。

## 资源和计量

独占资源绑定唯一持有者。控制器、外设、中断源和定时器可以显式申请。设备还会自动占用外设 `claims` 中的 IRQ 或整块计时器。直接登记在 `controllers` 的固定控制器只参与资源裁决。显式共享条件涵盖时钟、同一计数器的基频、通道、物理地址窗口和模型观测权限。冲突诊断包括板修订、资源和冲突双方。

`sdk_pools` 的所有者是原生 SDK。用 `requires.units` 申请正整数容量，解析器核对总量并记录请求方，运行时由驱动选择实际通道。动态池与预留线路没有可供夹具共享的业务端点。只有不开放静态通道的整块计时器可用 `divider_owner: sdk` 将分频交给原生驱动。按通道静态求解的定时器仍须给出合法分频范围。

计量依据已链接图像和物理区域区分 VMA、LMA、别名和不同 SRAM 银行。资源报告保留无法核验的范围。GNU 物理预算须有相应的物理银行和链接计量窗口。Flash 中的 VMA 需要只读节，已初始化数据的独立 Flash LMA 仍计入装载占用。只读 Flash 保留区应声明为只读节。原生 SDK 有权继续进行实际布局，未解析物理占用时拒绝强制预算。

[硬件 Schema](../../platform/schemas/hardware.schema.json)
· [硬件输入](../../platform/hardware/) · [所有权决定](../decisions/0008-provider-hardware-claims.md) · [原生集成决定](../decisions/0012-native-sdk-integration.md)
