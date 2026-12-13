# 硬件模型与资源所有权

## 选择与装配

Architecture 登记 ISA、字节顺序、位宽和地址空间。Core 描述计算能力。SoC 登记片上能力、引脚、信号、中断、时钟和可分配资源。Part 将这些资源限制到具体芯片和封装。可选的 Module 记录所装 Part、天线、可见引脚、内部占用和存储。Board 记录 PCB 修订、连接器、板级外设与可用路由。直接安装芯片的板也可以在 Board 层声明存储。

Target 选择执行域、ABI、编译器、Backend、Provider 及模型执行器。Product 申请逻辑设备和共享资源。Resolver 跟踪参与解析的每一份输入，汇总各层标识和 ABI 能力。选用 ESP-IDF 时，SDK 的目标芯片必须与 SoC 一致。

同一板只引用 `module`、`part`、`soc` 之一。如果模组提供固定时钟，`module.clocks` 按 Hz 记录频率。板卡自动继承模组提供的时钟。如果保留旧板描述中的同名字段，频率必须相同。独立的板级振荡源由 Board 声明。两类时钟都受 SoC 频率上限约束。存储由最接近装配的单个层级声明，容量使用字节，`psram_bytes` 为正时需要 `psram_mode`。同一芯片可以配不同容量和走线。具体板型、资料出处、SDK 核对命令和仓外板示例见 [ESP 参考板指南](../guides/esp-hardware.md)。

## 信号、引脚与硬接线

- `gpio_matrix.function` 为矩阵功能号。外设 `matrix` 规定可用矩阵信号及 `in`、`out` 或 `inout` 方向。固定 IO MUX 的信号、物理脚和功能号由 `pinmux` 规定。矩阵型 SoC 的路由必须覆盖两者的信号并集。混合线路用 `matrix_signals` 指明走矩阵的信号，其余信号使用固定 `function`。矩阵型 SoC 由解析所得的 Provider 提供静态绑定。同一合约下的选择器必须唯一，切换驱动不改变外设所有权。直接 GPIO 路由只允许绑定自己。
- 引脚使用范围由芯片、封装、模组和实际连接器取交集。输入专用脚禁止输出。未引出、模组内部和板上预留的脚对普通设备、裸资源申请及测试夹具同样关闭。启动绑带默认保留，明确接到启动控制台或板载器件的绑带只允许该线路使用。
- `console` 命名一条 UART 路由，由 Target 持有。板卡 `onboard` 中的每条路由必须与同名 `reserved` 引脚集合完全一致，且不得覆盖模组或其他用途。未绑定时线路由板持有。只有请求板卡原有的指定路由时，线路才能交给该设备。板级扩展无权添加这类授权。

## 资源和计量

独占资源绑定唯一持有者。产品的逻辑设备与额外资源请求不能借用 Target、SDK、模组、板级预留或已申请资源的组件身份。控制器、外设、中断源和定时器可以显式申请。设备还会自动占用外设 `claims` 中的 IRQ 或整块计时器。直接登记在 `controllers` 的固定控制器只参与资源裁决。显式共享条件涵盖时钟、同一计数器的基频、通道、物理地址窗口和模型观测权限。冲突诊断包括板修订、资源和冲突双方。

`sdk_pools` 的所有者是原生 SDK。使用动态池的构建目标须选择 `native` 后端，并同时声明 `domain` 和 `owner` 为 `native-owned`。用 `requires.units` 申请正整数容量，解析器核对总量并记录请求方，运行时由驱动选择实际通道。动态池与预留线路没有可供夹具共享的业务端点。只有不开放静态通道的整块计时器可用 `divider_owner: sdk` 将分频交给原生驱动。按通道静态求解的定时器仍须给出合法分频范围。

计量依据已链接图像和物理区域区分 VMA、LMA、别名和不同 SRAM 银行。资源报告保留无法核验的范围。GNU 物理预算须有相应的物理银行和链接计量窗口。Flash 中的 VMA 需要只读节，已初始化数据的独立 Flash LMA 仍计入装载占用。只读 Flash 保留区应声明为只读节。原生 SDK 有权继续进行实际布局，未解析物理占用时拒绝强制预算。

[硬件 Schema](../../platform/schemas/hardware.schema.json)
· [硬件输入](../../platform/hardware/) · [所有权决定](../decisions/0008-provider-hardware-claims.md) · [原生集成决定](../decisions/0012-native-sdk-integration.md)

## STM32 板级扩展与来源核对

STM32 的复位时钟由 SoC 的 `clocks.<name>.reset_hz` 登记，频率不得超过 `max_hz`。六款已登记芯片的 Board 对 CPU 及已建模总线逐项声明复位输入。当前平台接管的 Cube 启动没有 PLL 配置步骤，声明和复位频率不同会在解析时拒绝。Resolver 把通过核对的频率写入 `xplat_cube.h`，启动代码在应用入口前读取 CMSIS 核心时钟和 HAL 总线时钟进行核对。原生 SDK 接管后的时钟由该 SDK 的有效配置与运行观察记录。

仓外板可以引用已安装的 Part，也可将内容相同的芯片描述随工程携带。硬件清单的 `abi_sha256` 绑定解析后的 Architecture、Core、SoC 和 Part，包括内存别名、引脚、复用、时钟、DMA、IRQ 和定时器，移除各层间的文件引用路径后按规范化 JSON 计算。板号、走线、预留和连接器由装配层提供。板载存储可通过 `storage` 声明，板上附加存储的地址窗口在 `memory` 中使用 `usage: other`，不能添加片内 Flash、SRAM 或芯片银行的别名。更改硅片事实需要同步复核目录、SDK 头文件与来源记录。

以 [G071RB 参考契约](../../platform/hardware/boards/stm32g071rb-ref/contract-v1.json) 为例，先为封装选择已登记的 Part，再为 PCB 修订指定复位时钟、实际可达线路和预留。后缀 `-ref` 的五个软件契约均限定于芯片焊盘。它们保留 PA13/PA14 供 SWD 使用，允许独占 PA5 作输出，未承诺连接到 LED、晶振型号、PCB 电源设计或特定 Nucleo 走线。G474 复用原有板包。产品移植到实际 PCB 须依据对应原理图记录板号、修订、供电与补焊状态，复核数据手册、参考手册和勘误，再登记可用资源。缺少相应证据的通道不能由原理图以外的资料推断。

| 芯片资料 | 工程契约 | 内存与运行约束 |
|---|---|---|
| [STM32G071RB](https://www.st.com/resource/en/datasheet/stm32g071rb.pdf) | `stm32g071rb-ref` | 128 KiB Flash，36 KiB SRAM；无 CAN FD 路由。 |
| [STM32F103RB](https://www.st.com/resource/en/datasheet/stm32f103rb.pdf) | `stm32f103rb-ref` | 128 KiB Flash，20 KiB SRAM；CMSIS 选择 `STM32F103xB`。 |
| [STM32F407VG](https://www.st.com/resource/en/datasheet/stm32f407vg.pdf) | `stm32f407vg-ref` | Flash 分成 4 个 16 KiB、1 个 64 KiB 和 7 个 128 KiB 扇区。CCM 仅用于 CPU 数据。 |
| [STM32G474RE](https://www.st.com/resource/en/datasheet/stm32g474re.pdf) | `nucleo-g474re` | 限定双 Bank 模式，页 2 KiB。DMA 使用 CCM 的总线别名，和原窗口共用物理容量。 |
| [STM32H743ZI](https://www.st.com/resource/en/datasheet/stm32h743zi.pdf) | `stm32h743zi-ref` | 2 MiB 双 Bank。按 H743 的总线矩阵区分 TCM、AXI、D2 和 D3，DMA1 不能访问 TCM，缓存行 32 B。 |
| [STM32U575ZI](https://www.st.com/resource/en/datasheet/stm32u575zi.pdf) | `stm32u575zi-ref` | 仅登记非安全地址图，未评估安全启动或安全分区转换。 |

更换芯片时，在 SoC 登记可用 IP、CMSIS 宏、有效优先级位、DMA 线路与选择号。Core 选择 CPU 和 FPU。Part 的每段 `erase` 按物理地址依次指定 Bank 编号、块数、每块字节数。运行时不得根据镜像大小推定双 Bank 选项。选择受锁定 SDK 支持的完整订货号，沿用对应 IP 的 Provider，再在目标构建中核对 ELF 与传输镜像。只开放目录中登记的子集。

先通过 SDK 注册表安装相应 STM32Cube 版本。在源检出根运行以下命令。省去 `--sdk` 会检查本版本所有系列。可选的 `--packs` 目录放置[版本清单](../../platform/hardware/stm32-packs.json)中 URL 对应的原名文件，归档由使用者按上游条件取得，平台包不含这些文件。

```sh
python3 engineering/quality/check_stm32_hardware.py --sdk stm32cube-g4@1.6.3
python3 engineering/quality/check_stm32_hardware.py --packs "$PACK_DIR" > hardware-review.json
```

[导入检查](../../engineering/quality/check_stm32_hardware.py)读取已校验 SDK 的 Device 头，对比处理器、明确声明的能力和已登记中断。可选的 CMSIS-Pack 核对默认 Flash 窗口、SVD 中同名向量及优先级位。输出含来源版本、提交和摘要。新增差异返回非零，由人查阅原文并经 Git 评审更新硬件描述。工具不会用上游输入覆盖目录。G071 的 DFP 2.1.0 中 SVD 2.8 报 4 个优先级位，锁定的 [ST 头文件](https://github.com/STMicroelectronics/cmsis-device-g0/blob/f576c24e123edf3332988ecd49512c0f35f85186/Include/stm32g071xx.h) 明确定义 2 位。仅接受这一组摘要和具体差异，数值变化或分歧消失均须重审。

## 资源申请

- `irq.*` 的 `requires.priority` 为未移位 NVIC 数值。调用内核的中断声明 `kernel: true`，数值不得低于 Target 声明的 `kernel_priority_min`。同一时间基准的计数器和中断不得分属不同所有者。
- G474 上 `adc.ADC1` 的 `requires.channel: 1` 同时独占 PA0。申请 `trigger.ADC1_INJECTED` 必须有有效触发源和已分配的计数器。DMA 申请继续使用 `request`，分配结果给出 mux 与 selector。
- 有独立链接布局的 SDK 目标仅由 `layout` 决定静态窗口。其他目标可用 `memory.<name>` 及 `requires` 的 `bank`、`offset`、`bytes` 预留物理范围；DMA 预留可再指定 `width`，可缓存区必须同时声明 `cache: "maintenance"` 并按完整缓存行分配。预留用于解析冲突，实际段地址仍需在链接后验证。缓存清理和失效由驱动在交接缓冲区时执行。

## 烧录与调试计划

在源码检出根，先为 G474 安装已登记的 SDK，再在新的临时目录准备可复核的计划。探针序号仅作格式示例。

```sh
work=$(mktemp -d)
python3 xplat.py build --project examples/stm32/project.json --target g474-cube --out-dir "$work/out"
python3 xplat.py flash --target g474-cube --out-dir "$work/out" --probe openocd \
    --device ABCD123400001234ABCD1234 --dry-run
python3 xplat.py debug --target g474-cube --out-dir "$work/out" --probe renode \
    --device nucleo-g474re --export-dir "$work/model" --dry-run
```

[探针表](../../platform/hardware/stm32-probes.json)按完整型号选择适配器。ST-LINK 的 24 位十六进制序号适用于 [OpenOCD](https://openocd.org/doc/html/Flash-Programming.html) 和 [STM32CubeProgrammer](https://www.st.com/resource/en/user_manual/dm00403500-stm32cubeprogrammer-stmicroelectronics.pdf)。[J-Link](https://kb.segger.com/J-Link_Commander) 使用十进制序号。前两种烧录工具分别选用 `openocd` 和 `cubeprogrammer`，J-Link 使用 `jlink`。OpenOCD 与 J-Link 也能导出 GDB 调试计划。模型调试使用 `renode` 以及板号，要求测试配置已锁定对应模型。

CLI 校验当前不可变镜像、配置锁、Target、芯片、分区表、向量和二进制摘要。默认角色是 `app`，其他镜像需显式提供 `--role`。输出中的擦除区间按物理块向上取整，右端不含。可选的 `--export-dir` 须是构建目录之外的新目录，含 `operation.json`、固件及对应脚本。调试目录也含 VS Code 的 cppdbg 配置，需先启动计划对应的 GDB Server。模型联调可从该目录在两个终端分别执行以下命令。按 [Renode GDB 文档](https://renode.readthedocs.io/en/latest/debugging/gdb.html)连接后，在 GDB 中用 `break main` 和 `continue` 观察固件。

```sh
renode --disable-gui --console -p debug.resc
arm-none-eabi-gdb -nx -iex 'set auto-load off' app.elf -ex 'target remote 127.0.0.1:3333'
```

所有 STM32 工位计划返回 `PLAN_ONLY` 并拒绝 `--execute`。生成计划不会打开端口，也不证明适配器版本、器件标识、保护状态、Bank 选项、读回或上板行为已通过。真实工位需独立核验这些条件并取得授权。
