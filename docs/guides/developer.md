# 开发者的九条操作路径

这些步骤使用 Linux x86-64 和新安装的 CLI。路径 6、7 从同一版本的 XPlat 源码检出复制硬件和 Provider 示例，先在检出根目录运行 `export XPLAT_SOURCE="$PWD"`。每个示例在自己的工程目录生成文件。[软件验收环境](../v0.3/acceptance.md)

## 1. 安装 XPlat

在干净目录下载同一发行的 wheel 和 SHA-256 记录，核对摘要。创建 venv，激活后安装本地 wheel，运行 `xplat --help` 查看入口，`xplat doctor --target host` 检查 Host 工具。缺少 GCC 或 Binutils 时先安装诊断中标出的本机开发工具。Python 依赖和安装命令见仓库首页。[完整命令](../../README.md) · [分发内容](../../host/packaging/README.md)

## 2. 创建仓外工程

```sh
xplat init instrument --template component
cd instrument
xplat resolve --output resolved.json
```

`project.json` 属于产品，`@xplat/` 指向已安装 SDK。查看解析结果的 `modules`、`providers` 和 `sources`，确认业务和被选实现同在计划中。一个工作目录有多个候选清单时用 `--project` 显式选择。[可复制的工程](../../examples/composition/project.json)

## 3. 选择硬件与执行域

在工程中运行 `xplat hardware list`、`xplat target list`，对照板、修订、执行域、后端和工具。使用 `xplat doctor --target avr` 取得交叉构建条件。复用 `link` 模板选择 `host`、`avr` 或 `g474-freertos` 时显式传入同一 `--target` 完成 configure/build/test。一次构建对应一个目标和镜像。[三端工具与观测](../../examples/communication/README.md)

## 4. 开发组件

从 `examples/composition/telemetry/` 开始。为新组件取稳定 ID，在 `component.json` 的 `sources`、`headers` 登记源和头，用 `requires` 声明能力主版本，`dependencies` 列出直接依赖。把清单路径加入消费者的 `manifests`，把新组件 ID 加入应用的直接依赖。给接口写独立测试，检查 `xplat component list` 和 `xplat graph` 可看见依赖，再执行路径 5。可先改变读取值和对应预期，核对实际 ELF 结果。[组件清单](../../examples/composition/telemetry/component.json) · [产品清单](../../examples/composition/project.json) · [被链接的应用](../../examples/composition/app/component.json)

## 5. 构建与测试

```sh
xplat configure --target host
xplat build --target host --locked
xplat test --target host --locked
xplat inspect --target host --memory
xplat verify --target host --require-test
```

读取 `build/host/current/build-ir.json`、`resources.json` 和 `test-result.json`。可在临时工程修改一个已经选中的 C 源字节，再执行 `build --locked`，应看到输入漂移失败。重新 configure 后再构建、执行和验收。交叉目标还需相应工具与执行器。[锁与 IR](../v0.3/host-engine.md) · [锁定回归](../../tests/integration/test_composition_build.py)

## 6. 移植一个板级硬件包

下面建立独立的 G474 板修订和 Target，复用现有 SoC、Part、GNU Arm 与 BSP。新板把两个连接器的逻辑路由对调；示例中原有两组引脚仍由同一模型支持。新硅片需要另外提供具体指令集、地址空间、启动代码、链接布局和适用的 Provider。先从工程/原理图确认信号、电源和时钟，再验证相应实物修订。

```sh
board_work=$(mktemp -d)
cp -R "$XPLAT_SOURCE/examples/hardware/dual-uart" "$board_work/project"
cd "$board_work/project"
python3 - <<'PY'
import json
import os
from pathlib import Path

sdk = Path(os.environ["XPLAT_SOURCE"])
def load(p):
    return json.loads(p.read_text())
def save(p, data):
    p.write_text(json.dumps(data, indent=2) + "\n")

board = load(sdk / "platform/hardware/boards/nucleo-g474re/contract-v1.json")
board.update(id="lab-g474", revision="rev-a", part="@xplat/platform/hardware/parts/stm32g474ret6.json")
routes = board["routes"]
routes["link"], routes["extension"] = routes["extension"], routes["link"]
save(Path("board.json"), board)
target = load(sdk / "platform/targets/g474-bare.json")
target.update(id="lab-g474-bare", board=board["id"], revision=board["revision"],
              sources=["@xplat/platform/providers/bsp/stm32g474/src/startup.c"], files={"linker": "@xplat/platform/providers/bsp/stm32g474/linker/g474.ld"})
save(Path("target.json"), target)
project = load(Path("project.json"))
project.update(target=target["id"], target_manifests=["target.json"])
project["hardware"]["board"] = "board.json"
project.pop("tests", None)
save(Path("project.json"), project)
PY
xplat graph --resources
xplat configure
xplat build --locked
```

`graph` 显示 `console` 与 `drive` 申请的引脚和 USART。把两路指向同一外设再 resolve 会报告冲突。这里验证新板的配置和编译。使用原始参考板工程执行 Renode 双 UART 测试。新板的型号、修订和接线需要配套模型定义及夹具后才能模拟。[原始路由、模型与预期](../../examples/hardware/dual-uart/README.md)

## 7. 实现并选择一个 Provider

在上游契约已有实现时，先复用其算法。下面给仓外 Provider 一个新的身份，继续实现 CRC-16/IBM-3740 v1。换成自己的硬件算法时保持该公共头的参数、空输入、初值、反射和最终异或行为，在产品中接入前先重放公共测试。

```sh
provider_work=$(mktemp -d)
cp -R "$XPLAT_SOURCE/examples/composition" "$provider_work/project"
cd "$provider_work/project"
cp -R "$XPLAT_SOURCE/platform/providers/service/checksum/bitwise" lab-crc
python3 - <<'PY'
import json
from pathlib import Path

p = Path("lab-crc/provider.json")
provider = json.loads(p.read_text())
provider["id"] = "lab.crc16"
p.write_text(json.dumps(provider))
p = Path("project.json")
project = json.loads(p.read_text())
project["manifests"].append("lab-crc/provider.json")
project["providers"]["checksum.crc16"] = provider["id"]
p.write_text(json.dumps(project))
PY
cc -std=c99 -Wall -Wextra -Werror -I"$XPLAT_SOURCE/platform/contracts/service/crc16" \
  -I"$XPLAT_SOURCE/platform/components/foundation.crc16/include" lab-crc/src/crc16.c \
  "$XPLAT_SOURCE/platform/contracts/service/crc16/tests/contract.c" -o contract-check
./contract-check
xplat configure --target host
xplat test --target host --locked
```

核对 `build-ir.json` 的 `providers` 和 `sources`，可以看到 `lab.crc16` 和仓外翻译单元。改坏初值后，共用契约测试应失败。[公共头](../../platform/contracts/service/crc16/xplat_checksum_crc16.h) · [共用向量](../../platform/contracts/service/crc16/tests/contract.c)

## 8. 开发多板产品

`xplat init field-robot --template robot` 创建四个成员。进入目录，按 `product.json` 的 `images` 定义节点、镜像、修订和依赖。用 `xplat configure --product product.json --out-dir out` 生成候选锁。依次 build、test、package 时传同一个 `--product product.json --out-dir out --locked`。在原工程用 `xplat verify --product product.json --out-dir out --archive "$archive"` 读取该输出目录的发布回执并核对成员。`archive` 设为 package 实际输出的 ZIP 路径。交付后可从 ZIP 导出 product.json，再凭可信渠道的 `--sha256` 在另一目录独立核验。各节点单独的模型回执和跨板联调结果分别归档。[可复制命令与依赖项](../../products/robot-lab/README.md) · [产品格式](../../platform/schemas/product.schema.json)

## 9. 参与开发与复核

从当前 Issue 找验收条件、前置项和所有者，创建独立分支或工作树。行为变化先写能失败的用例，在正常用户入口完成实现，运行 `bash engineering/ci/check.sh` 与适用专项。PR 给出变更范围、命令、提交、环境、正反例和未测边界；让独立人员在新检出复验后按门推进。[维护入口](../../AGENTS.md) · [贡献指南](../../CONTRIBUTING.md) · [工作图](../../engineering/governance/backlog.json)
