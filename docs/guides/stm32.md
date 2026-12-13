# 从一个仓外工程接入 STM32

## 先选启动和中断的所有者

| 需要保留的工程入口 | 对应目标 | 启动、链接、时基和驱动由谁管理 |
|---|---|---|
| XPlat 工程与公共设备接口 | 六个系列的 `*-cube` 与 `*-cube-freertos` | XPlat 根据硬件包选择官方启动文件、SDK 驱动、运行时和存储布局 |
| 已有的原生 CMake 工程 | `g474-cube-project` | 原工程持有 HAL 初始化和链接脚本，消费导出的 XPlat 组件库 |
| Zephyr 工程 | `g474-zephyr` | Zephyr 持有设备树、内核、启动、中断和链接，XPlat 冻结并核对原生输入 |

后两条路径的仓外命令见 [SDK 安装和三方工程集成](sdk-install.md)。[版本与验证边界](../releases/0.7.0.md)列明每颗器件的可用路径。

## 构建第一份 C/C++ 镜像

按[安装指引](../../host/packaging/README.md)安装 wheel，将 Arm GNU Embedded、newlib 和 Renode 加入 PATH。从源码根目录执行。归档恢复时在 SDK 安装命令增加 `--offline` 并复用已有缓存。

```sh
set -eu
work=$(mktemp -d)
export XPLAT_SDK_HOME="$work/registry"
xplat sdk install stm32cube-g4@1.6.3 --cache "$work/cache"
xplat sdk verify stm32cube-g4@1.6.3
cp -R examples/stm32 "$work/consumer"
cd "$work/consumer"
xplat configure --project project.json --target g474-cube --out-dir image
xplat test --locked --project project.json --target g474-cube --out-dir image
xplat verify --require-test --project project.json --target g474-cube --out-dir image
xplat inspect --out-dir image --memory
xplat debug --out-dir image --target g474-cube --device nucleo-g474re \
    --probe renode --dry-run --export-dir debug
```

`image/current` 下的 `build-ir.json` 和 `platform.lock` 记录实际参与装配的输入。检查 `app.elf`、`link.map`、`app.hex`、`app.bin` 和 `resources.json`。在 Renode 中裸机程序从 C++ 构造后的 41 得到 42，FreeRTOS 示例记录 4。改用 `rtos-project.json` 和 `g474-cube-freertos` 时换新输出目录。没有模型的组合使用 `build --locked` 与 `verify`，只记链接证据。

`debug` 导出 ELF、模型和脚本。硬件适配器仅生成计划。使用 `--probe openocd` 或 `--probe jlink` 配合目标序列号检查调试和烧录方案，CubeProgrammer 仅有烧录计划。复核计划中的器件、板卡、角色、镜像起点、字节数和摘要。导出前若更改启动、模型或探针资料，需重新配置、构建和复测。设备操作另按工位权限执行。

## 增加芯片或板级修订

1. 在 [硬件目录](../../platform/hardware/stm32-packs.json)登记可复核的来源。对照厂商 DFP、SVD、CMSIS 和手册，核对封装、核修订、浮点规则、NVIC 位数、物理 bank、别名和 DMA 可达域。G071 的 SVD 和头文件对优先级位数有差异，当前采用 CMSIS 的两位。录入审查依据，避免从系列名推断。
2. 复用已有指令集和内核记录。分别增加 SoC、[Part](../../platform/hardware/parts/stm32g474ret6.json) 和 [Board 修订](../../platform/hardware/boards/nucleo-g474re/contract-v1.json)。外设实例、时钟树和触发选择属于芯片，封装和容量属于订货号，实际接线、晶振和保留资源属于板卡。未实测的参考布线保留 `contract-v1` 身份。
3. 在 [SDK 清单](../../platform/dependencies/sdk/releases.json)选择或登记可核验的 Core、Device 和 HAL/LL 组合，核对 C 宏与汇编启动文件、系统初始化、许可证和内容摘要。在 [探针表](../../platform/hardware/stm32-probes.json)登记受审映射。重新计算受影响的身份摘要并独立复查。禁止用同步更新摘要来解释不匹配的实际 ABI。
4. 参照 [G474 目标](../../platform/targets/g474-cube.json)选择执行域、镜像、SDK、HAL/LL 模块、主 RAM 和 Provider。按[硬件模型](../specifications/hardware-model.md)声明实际占用。已有外设代际能复用时仅修改描述。如果出现新的寄存器布局、端口或启动语义，在相应适配器和 [Provider](stm32-runtime-devices.md)补充实现及测试。
5. 用 `python3 engineering/quality/check_stm32_hardware.py --packs "$PACK_DIR"` 复查厂商输入。验证 [偏移向量](../../examples/stm32/offset.json)与 [H743 多区示例](../../examples/stm32/split-ram.json)中的栈堆、复制段、零初始化、保留段和 DMA 约束。加入相应模型与错误用例，再执行下述命令。新型号在取得相应证据前保留未验证状态。

```sh
out=$(mktemp -d)
python3 engineering/ci/stm32_matrix.py --models --out "$out/matrix"
python3 engineering/ci/gnu_incremental.py --report "$out/incremental.json"
python3 engineering/ci/ci/replay-cube-project.py
PYTHONPATH=host/src python3 tests/device/cortex/run.py
```

全矩阵需六套已安装的 Cube 源码、CMake、Ninja、Renode 和 QEMU Arm。矩阵逐目标检查锁与镜像、C++、启动、GPIO HAL/LL、向量和栈预留。参考[工作流](../development/ci-matrix.md)复用按输入分组的离线测试。
