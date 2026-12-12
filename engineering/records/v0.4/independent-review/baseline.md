# v0.4 独立源码审查基线

审查者 `review04` 于 2026-12-10 从公开主线提交 `b67d67e173bce9e3c405d719e8b451ebb0a4be75` 开始，源码树为 `89cb07a334f179251833436d65829b76d9e2a4c6`，标签为 `v0.3.0`。该提交包含 620 个受控文件，其中 40 个位于 `docs/`。本记录用于下一版开发前的差距分析。以下命令在该历史版本执行。

## 软件交付基线

通过 GitHub API 读取公开发行版，得到 6 个附件。对其中的 5 个载荷执行 `sha256sum -c SHA256SUMS`，全部一致。验证包的 `revision.json` 对应上述提交。`matrix/inventory.json` 包含 Linux Host 和 AVR、G474 裸机、G474 FreeRTOS、AT89S52、CH32V203 五个模型。记录的物理运行次数为 0。

`python3 tools/check_gates.py --production` 返回 1，并列出 XP-008 等 17 个未完成条目。当前设备台架状态为 `unavailable`。软件版与实物签发有独立的验收条件。

## 初次审查发现

| 编号与级别 | 可复现观察 | 新版修复的验证条件 |
| --- | --- | --- |
| R1，P1 | 在临时副本将已完成的 XP-038 的 `evidence` 替换为仅含 `evidence/this-file-does-not-exist.json`，执行 `python3 tools/check_gates.py --backlog /tmp/复核副本.json` 仍返回 0，输出 20 项已接受。再复制一条 XP-038 为无依赖的 XP-999，填入同一缺失证据，`role` 为同一实现账号，仍返回 0，显示 21 项。 | v0.4 的软件门应检查证据实际内容、验收范围、主体分离、依赖状态与源码修订。对缺失证据、兼任签收、旧回执或不完整任务必须报错。 |
| R2，P1 | 从公开 wheel 在新虚拟环境安装，清除 `XPLAT_ROOT`、`PYTHONPATH`，在仓外创建产品，再执行 `configure` 与 `test --locked`。两步成功。解释器退出时读取 `sys.modules`，确认两步都执行了平台数据目录中的 `_platform/xplat.py`、`_platform/tools/composition_build.py`。源码入口在 `xplat_engine/cli.py`，多镜像路径见 `xplat_engine/product.py`。 | 新版安装包运行相同操作，装配与构建来自安装的 Host Engine。更换项目或平台资料根不会切换引擎代码。对旧锁与参考工程的边界须有明确迁移行为。 |
| R3，P1 | `python3 -m unittest discover -s tests -p test_hardware_composition.py -k different_well_formed -v` 重放成功。测试明确断言另一个声明正确的设备契约在 `xplat_engine/devices.py` 被 `no static binding ABI` 拒绝。生成器固定产出 UART 类型与初始化。 | 仓外硬件、实例和 Provider 应能选择另一种绑定契约。对有效选择验证实际编译的类型与运行行为，对不匹配的参数或资源验证配置失败。 |
| R4，P2 | `git ls-tree -r --name-only HEAD docs` 中已有蓝图与技术文档。需求指定的 `docs/vision.md`、`docs/roadmap.md`、`docs/architecture/overview.md` 及三个规范、开发流程和 ADR 目录在基线中均缺失。 | 新文档导航能找到单一权威说明，历史页标明适用版本，正式页面及跨文档链接可离线检查。 |
| R5，P2，外部控制状态 | `gh api repos/X-Gen-Lab/xplat/branches/main --jq .protected` 返回 `false`，仓库规则集查询返回空数组。`planning/main-ruleset.json` 是建议配置，其中审阅数为 0。 | 清晰披露平台保护状态。PR 检查维持只读。将发布写权限与提交验证分开，核对实际标签、成功运行的提交与产物摘要。角色记录须说明身份约束。 |

## 权限与审查范围

主线的 CI 工作流只申请读取仓库内容的权限。历史发布分支的工件暂存工作流单独申请写权，只选择可从 main 到达的注释标签、对应 main push 的成功重建，以及匹配标签和提交的既有草稿。暂存前核对载荷 SHA-256 和 SPDX。实查命令为 `git show release/v0.3.0:.github/workflows/stage-tagged-software.yml`。

本轮执行了上述定点检查，在独立临时目录构造所有失败输入。生产身份、物理硬件和上游仓库没有参与测试。量产授权仍由产品签发流程控制。
