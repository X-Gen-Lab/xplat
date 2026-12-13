# STM32 变更验证

[主工作流](../../.github/workflows/ci.yml)复用已有的主机和产品必检名称。PR 合并提交与目标分支的确定祖先比较。主干、发布和恢复分支以及每日 UTC 19:17 和手动运行均选全量。发布候选以同一修订运行完整工作流，仍须通过独立 QA 和发行决定。文档、外部组件、双重建各自独立执行。仅取消同一 PR 的旧任务。

| 层级 | 检查 |
|---|---|
| L0 | 架构、格式、Schema、SDK 与硬件目录差异 |
| L1 | 主机契约和回归，固定环境首构建器要求无跳过 |
| L2 | 每组重新安装 SDK、配置、交叉编译和验证固件 |
| L3 | 有测试声明的工程实跑 Renode，运行时另用 QEMU 五种 CPU 验证调度 |
| L4 | 受影响机器人重新安装其 MCU 和网关 SDK，运行整机工作流 |
| L5 | 全部 SDK 组、控制器与网关、独立冷重建、安装消费及软件候选门 |
| L6 | 物理工位另行授权。本工作流没有物理执行证据 |

[影响分析](../../engineering/ci/impact.py)从 Target、板级引用链、SDK 注册表、项目清单、源文件与头文件、模型、产品镜像收集反向依赖。所有声明的备选 Provider 也纳入，允许多跑。PR 仅缩减分组构建与整机验证。无法确定基线、空差异、删除、未分类路径或不完整依赖图均选择全量。无法解析目标目录时直接失败。必检汇总拒绝计划缺失、意外跳过或执行失败。文档单独变化仍执行原有必检。

每个 SDK 组使用新的安装和输出目录。下载缓存只含按摘要核验的 GNU 工具包、Renode 归档和 SDK 组件，缓存命中也重新核验。SDK 精确命中后禁用下载。第三方 XLink 组件、整机包、编译对象和历史验证结果均不跨任务缓存。GNU 单元复用仅限同一输出目录，G474 组额外验证增量编译及 Cube 原生工程。

在干净 Linux 检出目录中执行以下命令。省略基线即选择全量。需要 Python、GNU Arm、Renode、QEMU、CMake 和 Ninja。若已有源码归档，可在最后一条命令加 `--offline`。用另一行矩阵时，指定尚未创建的输出目录。

```sh
work=$(mktemp -d)
python3 engineering/ci/impact.py --base "$(git rev-parse HEAD^)" > "$work/pr.json"
python3 engineering/ci/impact.py > "$work/all.json"
row=$(python3 -c 'import json,sys; print(json.dumps(json.load(sys.stdin)["matrix"]["include"][0]))' < "$work/all.json")
python3 engineering/ci/stm32_job.py --row "$row" --cache "$work/archives" --out "$work/group"
```

每组的 `reports/metrics.json` 记录源码、任务、子进程 CPU 和墙钟秒数。每次更改用相同修订和同一工具环境比较全量与命中组，保持相同的并发上限和归档缓存条件。不要把本地构建时间当作远端排队、工具安装、下载或整条 PR 的耗时。

## 本地实测范围

在干净检出 `4f40e07` 的开发验证中，用 WSL Ubuntu 22.04、GNU Arm Embedded 10.3、Renode 1.17.1 和 QEMU 6.2，六组 SDK 源码归档均已预热，注册表均从空目录开始，最多同时执行三组。全量含 13 个矩阵场景、4 个设备场景和 5 个调度模型，耗时 73.578 秒，累计子进程 CPU 154.988 秒。按 F407 料号变更选择一组，执行两个固件和五个调度模型，耗时 13.039 秒，CPU 10.522 秒。两轮均使用离线归档并验证摘要，未复用已编译对象。对照范围仅含当时的 STM32 分组任务，不含后续新增场景、整机、Zephyr、独立重建和主机检查。尚无 GitHub 托管机器上的优化前后数据。
