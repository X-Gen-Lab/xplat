# XPlat 通用嵌入式开发平台

XPlat v0.3.0 将仓外 C 组件、板级能力和执行环境解析成冻结的构建计划。安装 CLI 后可以从同一个产品清单编译、运行、封包并核验多个 MCU 的实际固件。开发宿主为 Linux x86-64，实物 HIL 和量产资格另行验收。[v0.3.0 发布资产](https://github.com/X-Gen-Lab/xplat/releases/tag/v0.3.0) · [安装与验收矩阵](docs/v0.3/acceptance.md) · [四板参考产品](examples/robot/)

| 希望完成的工作 | 入口 |
|---|---|
| 决定投资、首发范围与首月授权 | [立项决策书](docs/立项决策书.md)、[执行计划](docs/执行计划.md) |
| 把原始五阶段与现有代码对照，建立仓外组件工程 | [平台蓝图与可执行验收](docs/engineering/platform-blueprint.md)、[静态组合示例](examples/composition/README.md) |
| 查看已经验证到哪一步 | [验证摘要](docs/验证摘要.md)、[证据目录](evidence/) |
| 评审接口、能力和硬件资源所有权 | [架构基线](docs/架构基线.md) |
| 按统一判据签收、试产与移交 | [验收规范](docs/验收规范.md) |
| 构建单板或组合多板工程包 | [工具用法](docs/工具用法.md)、[三板输入清单](examples/product-three-node.json) |
| 了解样例线格式或独立使用组件 | [SDK 说明](sdk/README.md) |
| 重放芯片仿真或准备实板测试 | [AVR](ports/avr/README.md)、[STM32G4](ports/g474/README.md)、[ESP32-S3](ports/esp32s3/README.md) |
| 审查升级、主机端签名与信任边界 | [A/B 状态模型](simulation/README.md)、[发布验签](docs/发布验签.md) |

## v0.3 可组合平台迭代

从[架构冻结、迁移与验收](docs/v0.3/architecture.md)查看五个必测目标、Build IR 的所有权与各阶段入口。[可执行工作包清单](planning/v0.3.json)关联现有通信、板级资源和 8051 任务。

## 当前工程预览

从 [28 项任务交接](docs/engineering/delivery-status.md) 查看每个阶段已经能重放的功能和下一项实物条件。[仓外建项与工具诊断](docs/engineering/workspace.md) · [三板协议联调](fleet/README.md) · [工位与单机追溯](docs/engineering/factory.md) · [首版更新布局](docs/engineering/update-layouts.md)

使用统一 CLI 选择 Host、AVR 或 G474，再从目标锁恢复指定产物。仓库记录了四个基础配置和三个运行时配置的逐文件重建结果。开发者可以独立安装并使用五个基础组件，在离线缓存中恢复固定版本，在分配引脚、DMA 或定时器时追踪冲突申请者。[构建与烧录计划](docs/engineering/locked-targets.md) · [七组重放](evidence/xp011-integrated/replay.json) · [组件 SDK](sdk/foundation.md) · [离线注册表](docs/engineering/registry.md) · [板级资源](docs/engineering/board-resources.md)

首版 robot 产品采用本仓冻结的线路协议。生产放行需要独立的物理板记录、签发身份和工厂接收证据。公开状态可用 `python3 tools/check_gates.py` 查询。[首版范围决定](docs/engineering/new-product-baseline.md) · [资格判定](docs/engineering/qualification.md)

## AI 项目管理与开发入口

使用 [工程路线图](docs/engineering/roadmap.md) 和 [工程任务清单](planning/backlog.json) 推进 G0–G5。系统与目录演进见[系统设计](docs/engineering/system-design.md)。工程约定基于组织的[固定 Nexus 提交对照表](docs/engineering/nexus-alignment.md)。首轮已将 Host 能力和 Provider 移入版本化目录，见[契约格式与旧锁迁移](docs/engineering/catalog.md)。

在新的 Linux 检出中，运行 `bash tools/check.sh`；贡献方式见 [CONTRIBUTING.md](CONTRIBUTING.md)，AI 角色的执行顺序见[工作流](docs/engineering/ai-workflow.md)，远端管理见[GitHub 同步说明](docs/engineering/github-sync.md)。既有工程样机标记为 `sample-0.1`，下面的旧版物料摘要在该标签下验收。

## 从干净目录验收本包

在 Linux x86-64 安装 Python 3.10+、OpenSSL 3、GCC 和 GNU Make。进入解包后的 xplat 目录，执行以下命令。首条核对归档字节；后续重新编译 Host 样例、运行各套测试并重建三板工程包。三板封包示例使用 evidence 中已有的交叉编译镜像，重新编译设备固件需要相应交叉工具链。

```sh
baseline_dir=$(mktemp -d)
git archive sample-0.1 | tar -x -C "$baseline_dir"
(cd "$baseline_dir" && sha256sum -c SHA256SUMS)
python3 xplat.py configure
python3 xplat.py package --locked
python3 -m unittest discover -s tests -v
python3 -m unittest discover -s simulation -v
python3 tools/product.py --manifest examples/product-three-node.json --out build/product/robot-three-node.zip
cmp build/product/robot-three-node.zip evidence/product/robot-three-node.zip
```

三板包由 AVR 回显节点、G4 FreeRTOS 控制节点、S3 原生网关组成。样机各自回显，尚无真实三板联调记录。封包时采用工程配置修订，采购试产时应替换为真实 PCB 修订和模组料号。固件未获得生产授权。平台所有权、再分发许可与产品生产身份在 G0 逐项确认；原生归档保留上游来源与许可证。

## 版本与依赖

- C 核心与工程工具为本次样机代码，首版工程基线使用 link-v1。如后续承诺第三方 xgen-link 互通，将按其适用版本、权限和对端向量单独验证。
- FreeRTOS V11.1.0 保留原始归档、固定提交和 SHA-256。G4 使用说明包含离线恢复步骤。
- ESP-IDF v5.4.2 的原始构建配置、工具与 SBOM 在 evidence/esp32s3；工具链和 IDF 全套源码按目标说明取得。
- AVR 与 MSP430 的工具记录分别在 evidence/avr、evidence/msp430。licenses 保存随包依赖的许可参考。
- 顶层 SHA256SUMS 用于检测传输或解包差异。对外部发布包的身份验证需要独立配置的可信公钥及签名。
