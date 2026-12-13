# 安装、锁定和核验原生 SDK

以下流程面向 Linux x86-64。先按[安装说明](../../README.md)安装与源码同版本的 XPlat wheel。源码检出中的 `python3 xplat.py` 和安装后的 `xplat` 使用同一入口。准备工具需要 CPython 3.12、venv、Git、curl、unzip、GNU tar、xz、gzip 和基础编译工具。Zephyr 的 native_sim 还使用宿主 GCC、G++ 和 Make。工具归档和已解压的 SDK 需要数 GB 的独立磁盘空间。

## 选择版本

|注册名|SDK 提交|项目目标|
|---|---|---|
|esp-idf@5.4.2|`f5c3654a1c2d2a01f7f67def7a0dc48e691f63c0`|`esp32s3-idf`|
|esp-idf@5.5.6|`880a203ae603d08a94d06aa01e0d6761958e5e9e`|`esp32-idf`、`esp32s2-idf`、`esp32s3-idf55`、`esp32c2-idf`、`esp32c3-idf`、`esp32c5-idf`、`esp32c6-idf`、`esp32h2-idf`、`esp32p4-idf`|
|zephyr@4.2.0|`413b789deb391d3a37d06b463288a5fe765ee57e`|`zephyr-native`|

运行 `xplat sdk list` 查看固定版本、官方来源及本机注册状态。`absent` 表示未注册，`invalid` 会附上登记损坏、路径漂移或必要文件缺失的错误，`registered` 表示登记可读且存在运行目录。该命令不会启动工具，实际环境复核使用 `sdk inspect`。目标清单的 framework 与 sdk_commit 共同选择版本。ESP-IDF 适配器核对 SDK 的正式目标列表、CMake 主处理器工具前缀、tools.json 推荐版本、GNU 目标元组、C 与 C++ 的 ABI 以及最终 ELF。S2 和 S3 的 ULP 工具不会替换主处理器编译器。

## STM32Cube 源码安装

[平台 SDK 清单](../../platform/dependencies/sdk/releases.json)为每个发行版记录官方提交、兼容 Part 和依赖图。
Cube 组合包的 Device、HAL 与 LL 来自对应 ST 发布提交中的 Git 子模块，CMSIS Core 独立锁定为 Arm CMSIS 5.9.0。
同一个 Core 归档由六个系列共用。G4 的来源可对照 [ST 的子模块记录](https://github.com/STMicroelectronics/STM32CubeG4/tree/d11b194a9f05d1b143d154771f3dbc282c8052a5/Drivers) 和 [Arm 的 Core](https://github.com/ARM-software/CMSIS_5/tree/2b7495b8535bdcb306dac29b9ded4cfb679d7e5c/CMSIS/Core)。

| SDK | 适用 Part | CMSIS Device | HAL 与 LL |
|---|---|---|---|
| stm32cube-g0@1.6.3 | STM32G071RBT6 | 1.4.5 | 1.4.7 |
| stm32cube-f1@1.8.7 | STM32F103RBT6 | 4.3.5 | 1.1.10 |
| stm32cube-f4@1.29.0 | STM32F407VGT6 | 2.6.12 | 1.8.6 |
| stm32cube-g4@1.6.3 | STM32G474RET6 | 1.2.6 | 1.2.7 |
| stm32cube-h7@1.13.1 | STM32H743ZIT6 | 1.10.8 | 1.11.7 |
| stm32cube-u5@1.9.0 | STM32U575ZIT6Q | 1.4.3 | 1.6.3 |

使用明确的版本号。首次联网安装需要 curl。将缓存复制到离线环境后，用相同版本的 XPlat 重新注册。

```sh
export SDK_WORK="$(mktemp -d)"
export XPLAT_SDK_HOME="$SDK_WORK/online"
xplat sdk install stm32cube-g4@1.6.3 --cache "$SDK_WORK/archives"
xplat sdk verify stm32cube-g4@1.6.3

export XPLAT_SDK_HOME="$SDK_WORK/offline"
xplat sdk install stm32cube-g4@1.6.3 --cache "$SDK_WORK/archives" --offline
xplat sdk verify stm32cube-g4@1.6.3
```

每次安装按归档 SHA-256 取包，只展开清单选定的目录和许可文件。每次使用重算组件内所有文件的相对路径及内容摘要，
与清单中的树摘要比对。两个位置的安装身份 `sha256` 应相同，`root` 和 `location_sha256` 随机器而异。
`sdk verify` 与旧拼写 `sdk inspect` 调用同一个复验入口。未声明的文件、缺失上游许可、链接文件以及内容漂移都会失败。
安装成功只表示源码来源和内容已核验。交叉编译器身份、实际选中的源码和头文件仍要通过目标构建锁和工件检查。

若缓存损坏，先保留原登记，用同一命令加 `--repair` 联网重新下载损坏的归档。
已准备好正确缓存时也可用 `--offline --repair` 重建安装。修复先写新目录，所有检查成功才替换本地登记。
旧目录可能正被其他构建使用，因此保留在原处。恢复之前发布的固件时，使用该固件的 XPlat 修订和相应的 SDK 清单。
更新版本需增加带完整提交、归档摘要、提取范围、许可和树摘要的新清单项，验证新组合，重新配置目标并审核构建锁变化。

源码包只记录获取与校验方法。使用 ST 和 Arm 核心代码的下游产品需保留对应许可与归属，实际再分发仍由产品权利人审核。
CMSIS Core 和 Device 的上游许可文件为 Apache-2.0，HAL 和 LL 的上游许可文件为 BSD-3-Clause。
`sdk verify` 的每个组件都含对应文件名、SHA-256 和来源。

## 原生运行时的联网收集与离线还原

在对应发行的仓库根目录运行以下命令。这里把恢复材料与 SDK 注册目录分开。请在使用 CLI 的每个终端设置相同的绝对路径。

```sh
export SDK_WORK="$(mktemp -d)"
export XPLAT_SDK_HOME="$SDK_WORK/registry"
python3 -I engineering/ci/ci/prepare-idf55.py fetch --cache "$SDK_WORK/cache55"
```

`fetch` 以[发行清单](../../platform/dependencies/sdk/releases.json)中的 SHA-256 核验 ESP-IDF ZIP 和官方约束，用 ZIP 内的工具清单核验两套编译器、两套 QEMU、两套 GDB、OpenOCD 与 ROM ELF。Python 依赖来自[构建工具锁](../../engineering/ci/ci/wheel-build-python312-ubuntu24.txt)、[基础输入锁](../../engineering/ci/ci/esp-idf-python312-ubuntu24.txt)和[5.5 增量锁](../../engineering/ci/ci/esp-idf55-extra-python312-linux.txt)。保留整个缓存、这三份锁、同版本工具脚本和 XPlat 安装包，转移到离线主机后重新设置上述变量。

```sh
PIP_NO_INDEX=1 python3 -I engineering/ci/ci/prepare-idf55.py restore \
    --cache "$SDK_WORK/cache55" --runtime "$SDK_WORK/idf55"
xplat sdk install esp-idf@5.5.6 --from "$SDK_WORK/idf55" --in-place
xplat sdk inspect esp-idf@5.5.6 > "$SDK_WORK/verified-idf55.json"
xplat doctor --target esp32c3-idf
```

`restore` 要求一个新目录。缺失归档或摘要不符时会拒绝解压。隔离的构建环境从本地输入生成 wheel，在目标 venv 中验证完整包集合、`pip check` 与官方 SDK 核心依赖。保留 `wheel-sha256.json` 和 `python-inputs.txt` 以便比对冷重建。官方约束文件的上游 URL 可以变化，缓存已核验的字节可避免这种变化导致恢复失败。遇到摘要变化需先审阅新输入，再更新固定清单。

### ESP-IDF 5.4.2 与 Zephyr 4.2.0

同一准备脚本通过 `--sdk` 选择版本，省略时为 ESP-IDF 5.5.6。在联网准备主机收集两个基线的独立缓存。

```sh
python3 -I engineering/ci/ci/prepare-idf55.py fetch \
    --sdk esp-idf@5.4.2 --cache "$SDK_WORK/cache54"
python3 -I engineering/ci/ci/prepare-idf55.py fetch \
    --sdk zephyr@4.2.0 --cache "$SDK_WORK/cache-zephyr"
```

5.4.2 使用对应 ZIP、约束、[Xtensa 编译器与 QEMU](../../engineering/ci/ci/esp-idf-tools.json)，并核对 SDK 内的工具清单。Zephyr 使用固定提交的浅 Git 仓库及[Python 输入锁](../../engineering/ci/ci/zephyr-python312-ubuntu24.txt)，需要完整保留 `zephyr.git`。恢复时先校验对象完整性及 Git tar 摘要，再经本地文件协议恢复到新仓库。检查固定 Python 集合和 Zephyr 的 `requirements-base.txt`。两套环境均可在离线主机独立安装。

```sh
PIP_NO_INDEX=1 GIT_ALLOW_PROTOCOL='' python3 -I engineering/ci/ci/prepare-idf55.py restore \
    --sdk esp-idf@5.4.2 --cache "$SDK_WORK/cache54" --runtime "$SDK_WORK/idf54"
PIP_NO_INDEX=1 GIT_ALLOW_PROTOCOL='' python3 -I engineering/ci/ci/prepare-idf55.py restore \
    --sdk zephyr@4.2.0 --cache "$SDK_WORK/cache-zephyr" --runtime "$SDK_WORK/zephyr42"
xplat sdk install esp-idf@5.4.2 --from "$SDK_WORK/idf54" --in-place
xplat sdk install zephyr@4.2.0 --from "$SDK_WORK/zephyr42" --in-place
xplat sdk inspect esp-idf@5.4.2
xplat sdk inspect zephyr@4.2.0
xplat sdk list
```

恢复使用 Linux x86-64 与 CPython 3.12，安装的 Python 仍依赖宿主解释器。保留缓存及同版本源码，换机优先在最终路径重新恢复，以免 venv 内的入口仍引用原路径。中断恢复后先确认失败原因。如有残留目录，使用新的目标目录重试。恢复脚本拒绝覆盖既有目录。

### 独立供给核验

在干净检出下，使用装有 packaging 的 Python 执行以下命令。每条命令在独立的空注册目录重新安装并检查 SDK，保留 `install.json`、`inspect.json`、`list.json`、`doctor.log` 和 `result.json`。结果将实际 Python 分发文件、离线源归档、构建出的 wheel、编译器和支持工具与官方约束关联。检查应用所用的实际解释器及工具后，再将这份记录用于同一环境的交付清单。

```sh
python3 -I engineering/quality/check_sdk_supply.py --revision HEAD --sdk esp-idf@5.5.6 \
    --cache "$SDK_WORK/cache55" --runtime "$SDK_WORK/idf55" --out "$SDK_WORK/supply55"
python3 -I engineering/quality/check_sdk_supply.py --revision HEAD --sdk esp-idf@5.4.2 \
    --cache "$SDK_WORK/cache54" --runtime "$SDK_WORK/idf54" --out "$SDK_WORK/supply54"
python3 -I engineering/quality/check_sdk_supply.py --revision HEAD --sdk zephyr@4.2.0 \
    --cache "$SDK_WORK/cache-zephyr" --runtime "$SDK_WORK/zephyr42" --out "$SDK_WORK/supply-zephyr"
```

## 注册与复核的边界

- `--from` 只接受受信任的本地准备目录，安装会实际启动其中的 Python 和工具。默认复制到注册目录，`--in-place` 直接引用原位置，需长期保留原目录。安装使用独占锁，所有验证完成后原子发布记录。同一注册目录拒绝覆盖同名版本，要试验另一个运行环境可另设 `XPLAT_SDK_HOME`。
- 显式设置 `XPLAT_SDK_HOME` 后，缺少目标版本就报错。未设置时默认读取 `$XDG_DATA_HOME/xplat/sdks`，未设 XDG 时读取 `~/.local/share/xplat/sdks`。仅在默认目录没有对应版本时，允许使用显式激活的供应商环境。
- 第 2 版登记分别计算可移植的工具身份和本机绝对路径摘要。路径变化会在探测前报错。第 1 版记录需在新 `XPLAT_SDK_HOME` 下从受信目录重新注册。这些摘要用于发现漂移，登记目录本身仍需限制写权限。
- `sdk inspect` 重算 Git 提交、工作树、子模块、主仓 Git tar 摘要、编译器和宿主依赖、Python 包文件、已安装的官方辅助工具版本、相关 ROM、GDB 启动文件与 OpenOCD 脚本。注册中的官方 ZIP 和工具包 SHA-256 是来源约束，实际本地安装身份由观测文件与探测结果生成。检查注册记录与清洁源码需要读取大量文件。安装记录含本地路径，公开前检查内容。
- 许可字段保留 SDK 许可、工具清单的声明、Python 包元数据中的表达式、分类及许可文件名。空字段表示上游未提供相应声明。分发前仍需审查第三方文件与许可范围。
- 两份固定官方约束在 Python 3.12 下都将 cryptography、ecdsa、urllib3 分别限制在 44.0.3、0.19.2 和 1.26.20 及以下。当前锁取这些上限。升级到 IDF 5.5.6 仍受同一约束，已知依赖风险继续保留，隔离构建环境并限制输入来源。升级须重新验证上游兼容性和供应链审计。官方 6.0 系列约束已变化，迁移还涉及组件、工具链和全部目标的重新验证。这里的依赖相容性结论限于受控软件环境，不授予发布或生产许可。

## 从空目录创建 ESP-IDF 工程

下列命令在仓外执行，保留前面的注册路径。模板包含可移植链路帧业务、C 与 C++ 编译单元，默认目标为 ESP32-C3。

```sh
xplat init instrument --template esp-idf
cd instrument
xplat resolve --target esp32c3-idf --output resolved.json
xplat configure --target esp32c3-idf
xplat build --target esp32c3-idf --locked
xplat test --target esp32c3-idf --locked
xplat verify --target esp32c3-idf --require-test
xplat package --target esp32c3-idf --locked
```

检查 `build/esp32c3-idf/platform.lock`、`build-ir.json` 和 `current/` 下的产物。原生配置记录固定的 `SOURCE_DATE_EPOCH=315532800`，锁定构建禁止 IDF Component Manager 联网解析，复核配置和实际编译、链接输入。切换目标时对新目标再次执行 configure。变更工具、依赖、目标、板配置或工程后先复核差异，再更新锁。

ESP32、ESP32-C3 与 ESP32-S3 的 QEMU 执行会核对机器和 ROM、启动固件并观察控制台业务输出。模型结果只覆盖对应的模拟行为。其他目标可执行 configure 和锁定 build，例如 `esp32p4-idf`。缺少执行器时 test 会拒绝，不能取得要求测试证据的交付包。注册、构建、模型观测和实板验收分别记录。

## Zephyr 持有 STM32 启动、驱动和调度

`g474-zephyr` 使用同一份 NUCLEO-G474RE 与 STM32G474RET6 硬件描述。
Zephyr 4.2.0 的 [west 清单](https://github.com/zephyrproject-rtos/zephyr/blob/413b789deb391d3a37d06b463288a5fe765ee57e/west.yml)确定 CMSIS_6 和 hal_stm32 的提交。
这条路径只安装模块中的 Core、G4 驱动、相关 Devicetree 与许可，保留 Zephyr 针对 CubeG4 1.6.1 的适配。
独立的 `stm32cube-g4@1.6.3` 不参与此目标。板级描述的 16 MHz 为裸机复位时钟，Zephyr 自行配置 PLL，构建时复核 Kconfig 系统时钟不超过 SoC 上限。

在 Linux x86-64 准备 CPython 3.12、dtc 和 GNU Arm Embedded C/C++ 工具链。以下示例从仓库根目录联网收集，再在仓外恢复并编译。
`--from` 指向恢复出来的原生运行时，`--cache` 另提供模块归档。注册时还会核验 GNU 工具、实际 multilib、Python 依赖和工作树。

```sh
work="$(mktemp -d)"
export XPLAT_SDK_HOME="$work/registry"
python3.12 -I engineering/ci/ci/prepare-idf55.py fetch --sdk zephyr-stm32@4.2.0 --cache "$work/cache"
python3.12 -I engineering/ci/ci/prepare-idf55.py restore --sdk zephyr-stm32@4.2.0 \
    --cache "$work/cache" --runtime "$work/runtime"
xplat sdk install zephyr-stm32@4.2.0 --from "$work/runtime" --offline --cache "$work/cache"
xplat sdk verify zephyr-stm32@4.2.0
cp -R examples/native/zephyr-stm32 "$work/consumer"
xplat build --project "$work/consumer/project.json" --out-dir "$work/board"
xplat verify --project "$work/consumer/project.json" --out-dir "$work/board"
xplat inspect --memory --out-dir "$work/board"
```

[组件消费者](../../examples/native/zephyr-stm32/application.c)调用 XPlat 的 Link 解帧和 CRC 实现。
此目标只接受可移植组件，禁止并入 XPlat 设备 Provider、外设申请或 native_sim 执行器。
构建要通过实际 CMake 输入、Kconfig、Devicetree、编译器选项、GNU MAP、物理内存、ELF 与 BIN/HEX 比对。
`verify` 验证构建结果，不会启动 MCU。模型执行仅适用于另一个目标 `zephyr-native`。

## 由 Cube 工程维护启动、初始化和链接

`g474-cube-project` 适用于保留原生 CMake 入口的工程。
示例在原工程中选择官方 G474 启动文件、SystemInit 与 HAL，维护 main、SysTick 初始化与中断、HAL 配置头和链接脚本。
XPlat 导出 `xplat_components` 静态库的 CMake 描述和实际可达源文件。
导出物不含启动文件、驱动实现、链接脚本和整个 SDK。
`xplat-components.json` 绑定组件关系、资源归属、芯片与 ABI、源文件摘要、SDK 身份和工程解析结果。

先按上文安装 `stm32cube-g4@1.6.3` 并准备 GNU Arm Embedded、newlib、CMake 与 Ninja。
下面在仓库外分别用工程原生入口和 XPlat 的 native 后端构建同一个工程。

```sh
work="$(mktemp -d)"
cd "$work"
xplat init consumer --template cube-project
project="$work/consumer/project.json"
xplat doctor --project "$project"
xplat component export --project "$project" --out-dir "$work/export"
sdk="$(xplat sdk verify stm32cube-g4@1.6.3 | python3 -c 'import json,sys;print(json.load(sys.stdin)["root"])')"
cmake -S consumer -B native -GNinja -DCMAKE_SYSTEM_NAME=Generic \
    -DCMAKE_TRY_COMPILE_TARGET_TYPE=STATIC_LIBRARY -DCMAKE_EXPORT_COMPILE_COMMANDS=ON \
    -DCMAKE_C_COMPILER=arm-none-eabi-gcc -DCMAKE_ASM_COMPILER=arm-none-eabi-gcc \
    -DXPLAT_EXPORT="$work/export" -DSTM32CUBE_ROOT="$sdk"
cmake --build native
xplat configure --project "$project" --out-dir image
xplat build --project "$project" --out-dir image --locked
xplat verify --project "$project" --out-dir image
xplat component verify --project "$project" --out-dir export --native-build native --image-dir image
xplat inspect --out-dir image --memory
```

接入已有项目时，在[工程描述](../../examples/native/cube-project/project.json)的 `cube` 中列出工程文件、官方 SDK 编译单元、需要实际消费的组件符号和用于核算的内存区域名。
工程的 [CMakeLists.txt](../../examples/native/cube-project/CMakeLists.txt) 通过 `add_subdirectory("${XPLAT_EXPORT}" xplat)` 和 `target_link_libraries(app.elf PRIVATE xplat_components)` 消费导出库。
目标描述用 `hardware_claims` 声明由原生工程持有的资源。
XPlat 组件不能额外声明设备或占用引脚、中断，也不能提供 main、HAL、MX 初始化或启动符号。

当前适配范围为 GNU Arm C/ASM、Ninja、单个在构建根目录生成的 `app.elf` 和 `link.map`、官方 CMSIS GCC 启动及系统初始化文件。
现有 CubeMX 或 CubeIDE 项目可通过该 CMake 边界接入，工程继续自行管理生成的初始化代码。
不读取或改写 IDE 工程文件及 `.ioc`。
`component verify` 单独运行时复验导出树，附加两个构建目录时还要求两次链接的 ELF 字节、路径规范化后的编译命令和 GNU MAP 一致。
XPlat 构建另外核对模块依赖、实际头文件、链接对象、向量地址、初始栈指针与存储范围。
链接检查没有测量运行时栈峰值或实际中断时序。
修改原工程、目标、SDK 或依赖后，复核变动，再导出到新目录并重新配置。

仓内可用 `python3 engineering/ci/ci/replay-cube-project.py` 在临时仓外目录重放两条入口。
加 `--installed` 时使用已安装的 xplat。
重放还逐个检查被改动的 ELF、编译命令、MAP、锁定源码及不匹配的芯片宏，最后恢复并复验。
