# 硬件装配与异构编译的独立复核

2026-12-10 在 Linux x86-64 上从干净检出构建。G474 和 AT89S52 的产品文件放在 SDK 目录外。构建经 `configure` 冻结，再经 `simulate --locked` 编译、链接和执行。此记录覆盖交叉编译、链接后资源和指令模型。实板电气特性、栈峰值及产线资格单独登记。

| 固件 | 工具与执行环境 | 实测 Flash / 静态 RAM | 终态与可重建载荷 SHA-256 |
| --- | --- | --- | --- |
| G474 双串口 | GNU Arm 12.2.1，Renode 1.17.1 | 988 / 0 B | USART1/2 发出 `4D/44`、BRR 为 `278/139`。ELF `e0808b8c4f85351abb121b3986adc8e45a9adaca96237aab4ea27aa35ff45d4b` |
| 同一 G474 程序，互换产品的两条路由 | 同上 | 988 / 0 B | USART1/2 发出 `44/4D`、BRR 为 `139/278`。ELF `bc70a984c176c4a13914335e3de3e6fb17e8734dd3379e53ba535d2bf51aa5fa` |
| AT89S52 small | SDCC 4.2.0，uCsim C52 | 811 / 46 B | 5 条向量均到达指定断点并读回预期值。Intel HEX `10dd529845b4da4485cc400cc23eab10d0c6946746178e8df8233a39b3a67b37` |
| 同一 AT89S52 程序 | SDCC 4.5.0，uCsim C52 | 829 / 46 B | 同样的五条向量。Intel HEX `6d0c6f3f76371bb204d302a8bb5a4c0c2cc8df5cb0794100cbceec840198d732` |
| CH32V203C8T6 | GNU RISC-V 14.2.0，Renode 1.17.1 | 282 / 4 B | 观测 SRAM 符号 `complete=1`、CRC 为 `0xE3B3`。ELF `95dab4c89ef4871078ecf5308d7a1c38d820276e253a5785c5d3ae069531ad63` |

G474 的 ELF 链接图保留了两份设备绑定和初始化函数。C8 的链接范围与 CPU 模型覆盖同一 64 KiB Flash、20 KiB SRAM。8051 链接报告的静态分配为 26 B IRAM、20 B XDATA；通用指针为 24 位、CODE/XDATA 专用指针为 16 位、DATA/IDATA 专用指针为 8 位。标准向量在 DATA/IDATA 分别读回 `0x29` 和 `0xB1`，损坏校验返回 `0x5A`，长度 17 超过容量时返回 `0xE1`。[G474 板与双实例](../../../examples/hardware/dual-uart/README.md) · [8051 向量](../../../examples/8051/vectors.json) · [C8 机型与参考窗口](../../../examples/riscv/README.md)

### 审查中发现并复现的失败路径

| 独立修改 | 修复前的观测 | 修复后的拒绝证据 |
| --- | --- | --- |
| G474 的 USART2_TX 设成 AF6，或把 TX 引脚改成 PA5 | 配置通过且 Renode 仍读出串口字节 | 配置报出 USART2.tx、具体引脚和不匹配的 AF。额外的 AF255 同样在配置阶段拒绝 |
| 把 USART2 的 Provider selector 改成 USART1 的值 | 两份逻辑实例成功配置 | 错误列出 selector 1 及冲突的两个外设 |
| 从器件选项移除 USART1 后申请该外设的 DMA 请求 | 仍能保留 DMA1_CH1 | 错误标注资源、申请者与不可达的 `uart.USART1.rx` |
| 缩小器件 Flash 至 800 B，项目预算保留 2048 B | 发布了 Flash 实占 988 B 的 ELF | 链接检查拒绝越界段。同样拒绝物理起址错误、仅 `.data` 的 LMA 越界 |
| 8051 目标和业务同时声明 32 位通用指针或大端 | 两份工程均通过模型测试，程序实际观察到 24 位指针、小端 | SDCC 4.2 和 4.5 的配置都报告声明值与编译探针实测值。未知编译器配置 `float_abi` 也在配置阶段拒绝 |

复核覆盖 24 个硬件装配用例、3 个 GNU 物理容量用例、两个 SDCC 版本各 7 个用例、2 个 RV32 用例及安装后从仓外建立并执行默认工程。[硬件与路由](../../../tests/test_hardware_composition.py) · [GNU 物理布局](../../../tests/test_gnu_physical_memory.py) · [SDCC 编译与模型](../../../tests/test_sdcc_backend.py) · [RV32](../../../tests/test_rv32.py) · [安装后使用](../../../tests/test_installed_engine.py)

### 重放

将对应 GNU、SDCC、uCsim、Renode 放入 PATH，在检出根目录运行。运行时要核对测试汇总中的跳过数量。

```sh
python3 -m unittest discover -s tests -p test_hardware_composition.py -v
python3 -m unittest discover -s tests -p test_gnu_physical_memory.py -v
python3 -m unittest discover -s tests -p test_sdcc_backend.py -v
python3 -m unittest discover -s tests -p test_rv32.py -v
python3 -m unittest discover -s tests -p test_installed_engine.py -v
```

在各示例目录使用各自 README 中的 CLI 命令可取得 `current/build-ir.json`、`current/resources.json`、链接图、测试结果与实际固件。复现双串口交换实验时，只需在产品清单的 `hardware.devices` 中互换 `console.route`、`drive.route` 并重新配置。
