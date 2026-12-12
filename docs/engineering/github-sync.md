# 从立项清单创建 GitHub 里程碑与 Issue

平台负责人维护 `engineering/governance/backlog.json`。一条任务对应一个可分配的 Issue，负责人角色、前置任务、验收条件和证据条目随新 Issue 一起写入。负责角色使用清单中的岗位名称。GitHub 账号分配由仓库维护者完成。

## 离线核对

在仓库根目录运行。以下步骤只依赖 Python 标准库。

```sh
python3 engineering/governance/github_plan.py
python3 engineering/governance/github_plan.py --preview-file /tmp/xplat-github-preview.md
python3 -m unittest discover -s tests -t . -p test_github_plan.py -v
```

第一条输出按依赖排序的 Markdown，第二条将相同内容写入指定文件。通过 `--backlog FILE` 可检查另一份清单。工具验证任务及里程碑的字段、任务依赖、里程碑引用、标题与 ID 唯一性、验收条件与证据的非空列表。既有里程碑保留其立项状态。V04 使用七个明确阶段，定义与晋级条件见[工程治理](../development/governance.md)。所有 ID 采用稳定的 ASCII 标识，`area` 采用小写字母、数字和连字符。变更一项需求时沿用其 ID，以便后续关联 Issue。循环会列出受阻的任务 ID 并返回非零。

## 发布到已确认的仓库

发布人员需已在本机登录 GitHub CLI，并有目标仓库 Issue、标签和里程碑的写权限。开启仓库的 Issues 功能。将 OWNER/REPO 替换为已经确认的目的地。

```sh
python3 engineering/governance/github_plan.py --apply --repo OWNER/REPO
```

同步器分页读取全部里程碑、标签、开放和关闭的 Issue。身份匹配完成后才写入。新里程碑保留清单标题，新 Issue 的标题带有任务 ID，正文包含验收复选框及证据条目。所有新 Issue 初始创建为开放，清单的 `done` 作为正文中的立项记录。前置任务先创建，因此后续正文能够引用实际 Issue 编号。不同工作领域复用 `area:<area>` 标签。标准输出给出任务到 Issue、清单到里程碑的编号对应，建议随发布记录归档。

| 遇到的现有数据 | 同步行为 |
|---|---|
| 已有工具创建的对象，标题被人工调整 | 通过正文或描述中的 `<!-- xplat:… -->` 标记识别，保留人工标题、文本和状态 |
| 人工创建的 Issue，标题与清单标题相同或有匹配的 `[ID]` 前缀 | 采用该 Issue，并追加缺少的领域标签和用于后续识别的 `xplat-id:<ID>` 标签 |
| 已有领域标签 | 复用现有标签，保留其样式和描述 |
| 已有 Issue 具备人工标签、评论、复选框修改、状态变更 | 追加必要标签，保留维护者的文本、状态及其他标签 |
| 已有 Issue 未关联里程碑 | 补充清单中指定的里程碑 |
| 已有 Issue 关联其他里程碑 | 保留当前归属，报告人工归属与计划的差异 |
| 人工创建的里程碑与清单同名 | 采用该里程碑并保留原描述；后续重命名时同步更新清单标题 |
| 多个候选 Issue 或里程碑符合匹配条件，或标记与标题冲突 | 返回非零并指出对象，在 GitHub 上澄清归属后重跑 |
| 清单里的任务后来被移除 | 远端对象保留；是否关闭、复核或转派由维护者决定 |

同一仓库安排一个同步写入者。GitHub 的 Issue 标题允许重复，多个独立作业并发创建时服务端无法保证唯一性。仓库工作流若启用此同步，应按目的仓库串行执行。网络中断或限流时，等本次进程退出且 GitHub 返回可用后重跑同一指令。每次均重新读取远端实际状态，已成功创建的对象可被后续运行采用。人工变动后的需求、验收文字或依赖如需同步到既有 Issue，应通过评论或人工评审更新。

## 主线规则与仓库权限

[主线规则模板](../../engineering/governance/main-ruleset.json)适用于 main，禁止删除和非快进改写，要求 PR、解决讨论、推送后撤销旧审查及更新到最新基线。模板没有旁路账号。单维护者阶段设置零张强制 GitHub 人工批准票，仍需独立工程 Review 和 QA。确认第二名具备合并审查资格的维护者并实测通过后，再把批准票数改为一。架构变更须附 ADR 或现有决定、模块负责人意见和准确的受审 SHA。

| 必需 GitHub Actions 检查 | 保证范围 |
| --- | --- |
| Host contracts and product package | 布局、依赖、契约、模型、产品和历史回放 |
| Build searchable docs and check links | 离线文档生成及链接 |
| upstream | 固定外部组件实际消费 |
| Compare independent firmware locks and bytes | 两次完整构建、原生模型、安装及重定位、SDK、逐件摘要 |

四项都绑定 GitHub Actions 应用 15368。比较任务在前置任务失败或跳过时必须失败。正式晋级另查[十个实际作业](../../engineering/release/release_checks.py)及有效规则。单独的[授权工作流](../../.github/workflows/qualification.yml)用于签收和分发资格，不能作为日常合并必需检查。

实际生效需要管理员获得明确变更授权。先在同仓的授权 PR 核对检查名和应用，确认没有另一条同名或冲突规则，保存旧配置。无旧规则时才执行下方创建命令。已有规则改用审核过的差异和对应 ID，切勿重复创建。

```sh
repo=X-Gen-Lab/xplat
gh api "repos/$repo/rulesets"
gh api "repos/$repo/branches/main"
gh api "repos/$repo/commits/$PR_HEAD/check-runs" --jq '.check_runs[] | [.name,.app.id,.conclusion]'
# 只在项目方批准后由管理员执行
gh api --method POST "repos/$repo/rulesets" --input engineering/governance/main-ruleset.json
gh api "repos/$repo/rulesets/$ID"
gh api "repos/$repo/rules/branches/main"
```

记录变更人、规则 ID、旁路范围、应用 ID 与各项返回值。采用 GitHub 规则洞察和受控测试 PR 观察缺失检查、过期分支、新提交和正常通过场景。禁止对 main 做破坏性试推。确认标签创建、更新、删除、同名 Release 及 Actions 写权限另有审计。未读回或存在旁路时保留 SUP-05。回退必须经授权恢复变更前记录。参考[仓库规则设置](https://github.com/X-Gen-Lab/xplat/settings/rules)与[恢复证据](../../engineering/records/v0.4.1/convergence.md)。
