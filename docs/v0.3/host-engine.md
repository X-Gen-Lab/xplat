# 安装、扩展和复核 Host Engine

XPlat 的 Python wheel 自带相对路径布局完整的参考 SDK、硬件和 Profile 清单、C 源码、构建适配器及离线依赖包。要复查历史资格记录和发布工件，可使用对应版本的完整 Git 检出。Python 3.10 及以上可读取 JSON，安装额外依赖 `PyYAML` 可读 YAML。目标所需的编译器和指令模型由运行环境提供。[平台结构](../engineering/platform-blueprint.md)

从平台检出建立 wheel，再切换到消费者目录。默认平台使用安装包自带的数据。若明确选择一个平台检出，可设置 `XPLAT_ROOT=/absolute/path/to/xplat`。

```sh
python3 -m pip wheel --no-deps . -w /tmp/xplat-wheels
python3 -m venv /tmp/xplat-env
/tmp/xplat-env/bin/pip install --no-deps /tmp/xplat-wheels/xplat_engine-0.3.0-py3-none-any.whl
export PATH="/tmp/xplat-env/bin:$PATH"
cd /tmp
xplat init instrument
cd instrument
xplat hardware list
xplat component list
xplat resolve --output resolved.json
xplat graph
xplat configure
xplat test --locked
xplat inspect --memory
xplat package --locked
xplat verify
```

安装后的 `xplat init NAME` 默认创建 schema 2 仓外组件工程。显式传入 `--template host` 可以重放 schema 1 Host 参考工程。历史仓库脚本 `python3 xplat.py init` 的缺省模板保持原约定，使用该脚本创建新组件项目时可传 `--template component`。

`resolve` 从产品、目标、模块及 Profile 生成 `xplat-build-ir-v1`，无需编译器。输出记载执行域、镜像、选中模块、依赖边、Provider、源文件、公共 include 根目录、目标构建策略、测试执行器和每份实际输入的 SHA-256。所有项目或 SDK 输入都有 `project/` 或 `platform/` 命名空间，生成源码和锁定的归档成员另行列出。`configure` 对真实工具链和头文件进行探测，发布 `build-ir.json` 和 `platform.lock`。在已配置输出目录运行 `build` 或 `test --locked` 时，构建器使用已发布 IR，并再次校验所有锁定输入。更换 Provider、工具链或源文件后须重新 configure。

`inspect --out-dir DIR --memory` 从已发布镜像读取并核对实际资源报告。`verify --out-dir DIR` 检查镜像各成员与锁、IR 和清单的摘要关系。此项是本地完整性检查，供应方身份、签发政策及生产资格依据单独记录。

## 消费者目标与编译器

平台的目标注册位置为 `hardware/targets/<id>.json`。产品可用 `target_manifests` 整合仓外目标清单。以下命令在**仓外工程**中将现有 GNU Host 工具链配置用于新的产品目标；将 `SDK` 指向刚构建 wheel 的平台源码检出。

```sh
export SDK=/absolute/path/to/xplat
mkdir -p boards
python3 - <<'PY'
import json
import os
from pathlib import Path
target = json.loads((Path(os.environ["SDK"]) / "hardware/targets/host.json").read_text())
target.update(id="lab-sensor", board="lab-sensor", domain="posix")
Path("boards/lab-sensor.json").write_text(json.dumps(target))
p = Path("project.json")
project = json.loads(p.read_text())
project["target_manifests"] = ["boards/lab-sensor.json"]
p.write_text(json.dumps(project))
PY
xplat resolve --target lab-sensor --output lab.ir.json
xplat configure --target lab-sensor
xplat test --target lab-sensor --locked
```

目标通过 ID 选择受信任的构建与测试插件。随平台提供的实现位于 `xplat_engine.backends` 和 `xplat_engine.executors`。独立 wheel 可用 Python 入口组 `xplat.backends` 或 `xplat.executors` 注册。目标文件的 `config` 由选中插件按自身字段验证。GNU 插件按 IR 的目标三元组、编译及链接参数、输出类型和文件角色实际执行。已安装插件的身份进入工程锁。[后端接口](../../xplat_engine/backends/__init__.py) · [外部插件与预算回归](../../tests/test_registered_backend.py)

目标和产品都能声明候选组件、Provider 选择及测试。产品显式 Provider 选择优先，目标仅为可达能力提供默认实现。模块 `abi` 要求可以表达字节位宽、固定端序或地址空间集合，硬件和具体编译器须能共同满足它。模块可通过 `include_dirs` 导出有命名空间的头，如 `weather/status.h` 和 `bus/status.h` 可共存，重复导出同一逻辑名的不同头会报错。声明的 `flash_bytes`、`static_ram_bytes` 预算取 Profile、目标和产品各层上限的最小值。编译后超预算会拒绝发布本次镜像。[清单 Schema](../../schemas/composition.schema.json) · [隔离安装测试](../../tests/test_installed_engine.py)


## 查询、烧录和调试

在平台或普通目录下，`xplat component list` 列出装在 SDK 内的 schema 2 组件和 Provider，并检查列出的源文件、头文件在发布包内可读。在产品目录或指定 `--project` 时，该命令列出已选组件及其实际输入。头文件组件可以独立导出实现。`xplat hardware list` 提供架构、内核、SoC、Part、板卡的清单位置和已注册的构建目标。`xplat target list --project project.json` 同时列出消费者随工程提供的目标，`xplat doctor --project project.json --target ID` 会加载该目标配置并探测真实工具链。

`xplat flash` 适用于旧参考构建目标和已记录的板卡修订。默认只输出烧录计划。真正操作需要明确选择该 API 支持的探针和设备、给出产物目录与 `--execute`。v0.3 静态组合产物的调试入口依目标使用调试器、探针和 ELF；G474 的 ST-LINK/OpenOCD 与 GDB 操作见工程指南。当前 CLI 提供模型执行 `simulate`，尚无统一 `debug` 命令。硬件工位的真实烧录、时序和 HIL 结果按独立记录签收。[既有烧录规范](../engineering/locked-targets.md) · [调试命令和连线](../engineering/workspace.md)

### GNU 链接地址与硬件容量

有物理存储定义的 GNU 目标会逐段检查已链接 ELF。每个已分配段的运行地址（VMA）和每个可加载段的装载地址（LMA）都须落在选中的 SoC、Part 或板载存储区内。相邻且用途与地址空间相同的存储区可连续使用。该检查可拒绝链接脚本位置正确但板卡容量不足的镜像，也可以定位总量未超预算、装载地址却落在空洞的段。栈峰值与动态分配另行测量。[链接后检查](../../xplat_engine/backends/gnu.py) · [仓外工程回归](../../tests/test_gnu_physical_memory.py)

使用多个地址空间的 GNU 目标在后端配置的 `bfd_offsets` 中为每个物理地址空间声明 ELF/BFD 编址偏移。ATmega328P 的代码空间使用零偏移，数据与 EEPROM 空间分别使用 `0x800000`、`0x810000`。芯片的地址起点与容量取自硬件包。单一地址空间默认使用零偏移。[AVR 工具链配置](../../hardware/targets/avr.json) · [AVR 硬件容量](../../hardware/socs/atmega328p.json)
