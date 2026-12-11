# XPlat v0.3.0 软件发布验收

本次交付从公开主线 `56fe8d9775854b52f575f6dcadadecec013ed5d0` 起步。M0–M7 的 44 个工作项归属于八个 GitHub 工作包。软件交付包含安装包、源码分发、四板固件、测试证据、SPDX 2.3 和逐件 SHA-256。归档的 `revision.json` 和 SPDX 指向生成这些工件的 Git 提交。[架构与迁移](architecture.md) · [任务与发布清单](../../engineering/governance/v0.3.json) · [GitHub 发布](https://github.com/X-Gen-Lab/xplat/releases/tag/v0.3.0)

## 使用与复验

Linux x86-64 为本次实际运行的开发宿主。在独立 Python 3.10+ 环境安装发布页的 wheel。基础 JSON 清单支持离线使用；YAML 读取需要 PyYAML。安装宿主 GCC/binutils 后，以下命令可以完成首个仓外产品组件的真实构建。

```sh
python -m pip install --no-index ./xplat_engine-0.3.0-py3-none-any.whl
xplat init instrument
cd instrument
xplat resolve
xplat configure --target host
xplat build --target host --locked
xplat test --target host --locked
xplat inspect --target host --memory
```

下载全部发布资产到同一目录，执行 `sha256sum -c SHA256SUMS`。离线检查机器人固件时，从可信发布记录取 ZIP 的 SHA-256。

```sh
unzip -p robot-lab-0.3.0.zip product.json > product.json
xplat verify --product product.json --archive robot-lab-0.3.0.zip --sha256 "$TRUSTED_SHA256"
```

## 实际执行范围

| 目标 | 工具和所有者 | 最强实测及其范围 |
|---|---|---|
| Linux x86-64 | GNU、POSIX | 仓外 ELF 进程，Link 向量、超时、恢复 |
| ATmega328P | AVR-GCC、裸机 | simavr 执行实际 ELF，读取串口和 GPIO；示例 Link 为 2226 B Flash、101 B 静态 SRAM |
| STM32G474 裸机 | Arm GNU、XPlat BSP | Renode 观测双 UART 输出与分频，交换板级路由后结果对调；示例 988 B Flash、0 B 静态 RAM |
| STM32G474 FreeRTOS | Arm GNU、FreeRTOS V11.1.0 | Renode 执行真正的内核、任务以及 IRQ；同源 Link 示例 4997 B Flash、1984 B 静态 RAM |
| AT89S52 | SDCC 4.2/4.5，small 模型 | uCsim C52 回放正确、损坏及边界输入；CODE/IRAM/XRAM 分列，实编译核对端序和五种指针宽度 |
| CH32V203C8T6 扩展 | GNU RISC-V、RV32IMAC | Renode 执行 CPU/内存测试并校验 CRC 和完成标志；片上 PFIC 和外设另行验收 |
| ESP32-S3 扩展 | ESP-IDF 5.4.2 | 原生链接和 Espressif QEMU 回放，比较两份仓外工程的 ELF/Flash、锁和观测 |
| Zephyr 扩展 | Zephyr 4.2.0 | 原生 native_sim/64 可执行文件与内核行为、仓外双建及未声明头文件拒绝 |

静态量按示例的工具链、编译选项和输入测得。栈、最坏响应时间、物理总线和功耗待实板测量。[通信执行](../../engineering/records/xp030-link/) · [硬件路由](../../engineering/records/v03/m3/) · [8051](../../engineering/records/v0.3/xp032/) · [原生模型](../../engineering/records/v03-native/)

## 十二项软件发布条件

| 发布项 | 可复验的交付与失败条件 |
|---|---|
| 仓外组件 | 安装 wheel 后，`xplat init` 产生仓外 C 工程。测试另外编写新的能力与应用，链接、执行并核对 ELF。[用例](../../tests/integration/test_composition_examples.py) |
| 仓外 Target | 外部硬件和目标描述直接注册；架构、实例或银行不匹配时配置或链接检查失败。[用例](../../tests/host/test_engine_ir.py) |
| 可扩展后端 | 外部 Python 后端通过 `xplat.backends` 注册，实际编译使用冻结 IR；缺失插件或重复注册有诊断。[用例](../../tests/integration/test_registered_backend.py) |
| 同源业务 | Linux、AVR、G474 FreeRTOS 共用同一应用源摘要和协议向量。矩阵比较实际编译输入和执行结果。[入口](../../engineering/history/v03_matrix.py) |
| 能力拒绝 | 缺少契约、主版本不兼容、类型/数值不符、ABI 谎报在配置阶段拒绝。[Resolver](../../tests/host/test_composition.py) · [SDCC](../../tests/device/test_sdcc_backend.py) |
| 资源申请者 | 给出冲突引脚/AF、DMA、父计数器、时钟、触发链和具体申请者。实际 UART 交换有寄存器与通信证据。[资源用例](../../tests/device/test_hardware_composition.py) |
| 源码可达性 | 已解析图决定源和库；替换 CRC 改变 ELF，未选 Provider 不参与链接。链接后复核物理运行和装载地址及预算。[链接检查](../../tests/device/test_gnu_physical_memory.py) |
| 锁漂移 | 源、头文件、工具、选定 SDK、生成输入及插件均追溯。变动时终止锁定构建，保留最近成功产物。[用例](../../tests/integration/test_composition_build.py) |
| 工件追溯 | 每个产品成员带板/修订、IR、锁、映像、map、测量与通过回执。完整 ZIP 支持无源码离线验证。[参考产品](../../products/robot-lab/) |
| 证据分级 | 回执给出 Host、模型或物理级别；发布包的 `revision.json` 记录实物执行数。生产资格有独立台账。[资格记录](../../engineering/governance/qualification.json) |
| 独立重建 | 两个 GitHub 作业分别安装固定快照的编译工具、重建历史七种配置、六种静态组合及新目标矩阵并比较摘要。发行包由干净 Git 检出生成。[工作流](../../.github/workflows/reproducibility.yml) |
| 发布阻塞与回归 | 覆盖 pinmux、DMA、段越界、错误 ABI、失败复测、旧回执、替换 ZIP 和篡改外部依赖；复测失败保留上次发布。每个核心 Python/C 文件单独达到 90% 门槛。[产品负例](../../tests/system/test_product_composition.py) · [覆盖率](coverage.md) |

Nexus CRC、XLink Compact 与 Universal Boot 镜像的外部消费在独立工程中复核。随包给出各上游的使用范围与许可记录。固定 XLink 源码提交没有顶层许可声明，XPlat 分发相应适配器与锁。[生态消费](../../examples/ecosystem/) · [核验回执](../../engineering/records/v03-ecosystem/)

## 重建发布工件

在 Linux 准备上述五个必需目标和 CH32 的编译器/模型，以及 Python 的 build、pip、setuptools、wheel、coverage 和 GCC/gcov。用与参考锁匹配的工具预置环境，运行以下命令。发布工具从指定 Git 提交创建干净检出，安装真实 wheel 后执行四板产品，再生成证据、SPDX 及摘要表。两个新目录可逐件比较。可选原生 SDK 的实际复跑步骤见对应工作流。

```sh
python3 engineering/history/v03_release.py --revision v0.3.0 --out /tmp/xplat-release-a
python3 engineering/history/v03_release.py --revision v0.3.0 --out /tmp/xplat-release-b
diff -rq /tmp/xplat-release-a /tmp/xplat-release-b
python3 engineering/quality/check_gates.py
```

本次软件资格不含台架 HIL、量产授权、生产密钥、功能安全认证或产品级实时保证。产品已经明确没有历史协议/镜像基线，已有软件向量按本项目冻结的新基线解释。生产放行继续使用单独的 [资格门槛](../engineering/qualification.md)。
