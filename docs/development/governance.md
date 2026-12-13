# AI 工程治理与发布决定

每项需求有稳定的 XP ID。Issue 保存问题、上下文、过程与讨论；仓内工作图保存版本、前置条件和可执行验收；Git 提交、CI run 与工件保存实际发生的结果。功能设计引用愿景、规范和 ADR，一项事实只指定一处维护。旧版快照可从原标签回放。[当前工作图](../../engineering/governance/backlog.json) · [验收、权威入口和当次角色分配](../../engineering/governance/iteration.json)

## 角色与交接

| 角色 | 决定以及交给下一角色的东西 |
|---|---|
| Chief Architect | 从真实基线和产品约束冻结边界、拆分任务和依赖。重大变更记录方案、替代和迁移。 |
| Host Engineer | 交付 Resolver、Build IR、锁、后端及仓外执行路径，提交正负样例。 |
| Embedded Engineer | 交付设备核心与执行语义，用 ABI、内存、上下文和时间边界约束实现。 |
| Hardware Engineer | 维护硬件事实、板级实例、所有权和 Provider。交付真编译输入及观测到的硬件或模型输出。 |
| Component Engineer | 维护独立版本和调用方资源约定，交付自包含组件和独立消费者。 |
| Documentation Engineer | 维护信息所有者、导航、术语与可复验示例，检查正式文档构建与链接。 |
| DevOps Engineer | 构建已锁化输入的候选，记录工具链、隔离重建、供应链及发布工件摘要。 |
| Independent Reviewer | 冷检出源码，独立审查架构、实现、设备约束、安全与文档，留下复现方法、实际观测和退回问题。 |
| Independent QA | 使用独立目录、实际安装包、自写输入和错误场景执行；记录设备/模型元组、资源报告和未覆盖范围。 |
| Release Manager | 验证两个独立结论及适用门槛，再根据同一修订的隔离重建和工件作出软件放行决定。 |

可把多个实施职责分给一个实现者。三个签收角色各需独立工作会话，并与实现人员分离。人或 AI 的实际工作会话、Git 作者、GitHub 登录和签名或工厂身份分别记录。离线门核对签收记录、被审内容和证据摘要。可信身份与最终写权限由仓库授权及 CI 管理。同一 GitHub 账号下的 AI 复跑是工程证据，独立账号审批按仓库规则取得。[资格台账](../../engineering/governance/qualification.json) · [贡献规范](../../CONTRIBUTING.md)

## 任务状态与中断恢复

新迭代使用 TODO、DESIGN、IMPLEMENTING、TESTING、REVIEW、DONE、BLOCKED。TODO 写清需求与依赖；DESIGN 冻结可观察行为，IMPLEMENTING 形成实际变更；TESTING 附正负结果；REVIEW 把确定候选交给独立角色。若复核失败，退回相应实施或测试状态，记录原始失败输入。DONE 需要全部适用条件和对应证据。BLOCKED 附上缺少的外部输入、责任人、解除办法和可先完成的工作。已发布的历史任务状态保持其版本含义。

换手时，在已有 Issue 记录当前分支/提交、最后通过与失败的命令、正在使用的目标、未完成项及下一项可执行动作。启动者先核对下列结果，再查相应的 Issue 与已合并 PR，防止从旧聊天重复立项。

```sh
git status -sb
git log -1 --oneline
python3 engineering/governance/governance.py status
python3 engineering/governance/governance.py validate
```

## 验证和证据

T1 静态检查，T2 单元，T3 公共契约，T4 工程集成，T5 已链接固件及模型执行，T6 实板/HIL，T7 产品可靠性及交付资格。支持声明以具体板修订、能力、编译器、执行域和实测层级为单位。S0 描述，S1 编译链接，S2 模型，S3 指定实板，S4 长时间及故障测量，S5 指定产品资格。原生宿主执行注明 Host。CPU 模型与外设模型分别说明所观察的状态。跨级推断需要新的实测记录。[生产验收与工位入口](../engineering/qualification.md)

| 事件 | 保留的记录与处理 |
|---|---|
| 正常修改 | 记录修改前的失败、测试和修复前后对照；检查正常、边界、恢复、并发、所有权及历史兼容中适用的部分。 |
| 发布阻塞 | P0 表示丢失完整性、不可恢复的严重事故或可信发布链失效；P1 表示承诺功能或强制门槛失效。开放 P0/P1 阻止晋级，代码、回归测试和独立复验就绪后登记关闭。P2/P3 记录影响、所有者及延后理由。 |
| 条件缺失 | 保存 BLOCKED 及前提。需要上板、熔丝、生产签名或产品放行时使用对应授权工位及身份。软件门、HIL 和生产门分别给出结果。 |

## 受审修订与软件发布门

| 软件候选阶段 | 进入条件 |
| --- | --- |
| IMPLEMENTED | 已有实现、可复跑的修复用例及代码出处。缺陷 `FIXED` 处于此阶段或之后。 |
| TESTING | 从候选实际运行适用回归，保存失败、跳过与边界。 |
| REVIEW | 候选冻结，交付可重放的源码、验收条件与原始证据给独立角色。 |
| INDEPENDENTLY_VERIFIED | 独立 Reviewer 和 QA 对同一受审内容复跑，通过并给出身份绑定的观察。缺陷 `CLOSED` 需具备适用的独立闭环。 |
| SOFTWARE_QUALIFIED | 权利与风险决定、缺陷处置、适用同修订 CI、完整资产及 Release Manager 决定均通过实际晋级门。 |
| RELEASED | 已公开的标签、渠道、资产和摘要与已放行候选相符，并完成读回复验。 |
| BLOCKED | 有必需输入、权限或证据缺失时登记阻塞。保留已完成技术检查和解除条件。 |

上述阶段用于解读候选及证据。工作包状态与可执行门分别由任务图和治理工具管理。[工作包](../../engineering/governance/backlog.json) · [资格工具](../../engineering/governance/governance.py) · [系统不变量](../specifications/system-invariants.md)

每个版本使用三份受控签收记录，目录由版本确定。原标签的历史签收在 `engineering/records/governance/v0.4/`。恢复候选采用完整版本的 `engineering/records/governance/v0.4.1/`。Review 与 QA 在真正复跑后各提交一份 JSON。每条结论写 criterion、command、observed、evidence、sha256。相对路径及摘要绑定到受审提交里的常规文件。实现者、审查者、QA 与发布经理的参与者记录随源码一并审核。第三份 release.json 由发布经理核对前两份实际回执，登记其原始摘要和判定。

恢复迭代要求可核验的权利人决策才可进入候选或发行签收。权利文件和关闭依据属于受审树，P0／P1 未关闭以及 P2 未关闭或正式处置均阻止晋级。托管工程 CI 记录技术结果，独立的候选任务继续运行同一软件门。在恢复分支验证时只保留摘要与模型证据。[授权决定](../../engineering/governance/distribution-authorization.json) · [恢复发布说明](../releases/0.4.1.md)

阶段任务可以先于整版签收。对已进入 REVIEW 的任务，独立角色仅对其适用条件出具相同格式回执，路径为当版目录下的 `stages/XP-编号/review.json` 或 `qa.json`。恢复候选的阶段回执同样绑定受审树。源码、验收或缺陷台账变化时需重审。阶段签收解锁 DAG 的后继工作。整版 candidate 与 release 还需核验全部标准。

典型晋级顺序如下。候选构建允许发生在独立签收之前。发布步骤额外验证两个隔离构建器的输出一致、目标提交及完整资产集合，实际发行身份只在该阶段使用。

```sh
python3 engineering/governance/governance.py candidate --revision HEAD
# 从相同修订成功的双重建 CI 下载的回执和 run ID
export XPLAT_REBUILD_RECEIPT=/path/to/builders.json
export XPLAT_REBUILD_RUN_ID=123456
# 批准记录所在的受控 main 后继提交，当前检出仍为被晋级的候选
export XPLAT_APPROVAL_REVISION=$(git rev-parse origin/main)
python3 engineering/release/software_release.py --revision HEAD --verify /path/to/qualified-assets
```

复建原生发行环境需 Ubuntu 24.04 x86-64、GNU C/C++、Binutils、Make、Git 和原生 CI 所列模型库。托管原生作业和发行组装使用固定 Ubuntu 镜像以及同一套签名软件包快照安装脚本。原生编译头目录、运行库与 SDK 内容仍由工程锁复核。CI 选用 CPython 3.12.16，GitHub Actions 对应的 Ubuntu 解释器归档 SHA-256 为 `dec61ed20cd3e71143f1642ef9966945dea8ae4f3e96b306205a710da4f2191a`。在临时 Linux x86-64 工位使用 Docker、专用非 root 账号与不含凭据的独立检出。安装容器从受信输入取包，执行容器断网、只读挂载运行时与源码，使用临时目录及独占输出。[原生 CI](../../.github/workflows/native-adapters.yml) · [软件包快照](../../engineering/ci/ci/ubuntu-snapshot.sh) · [CPython 发行归档](https://github.com/actions/python-versions/releases/tag/3.12.16-40260402378)

该宿主组合的安装脚本按各框架清单中的 PyPI 版本和 SHA-256 下载 wheel 或源归档，以单独冻结的 PEP 517 环境构建源归档，再离线安装，并复核厂商 SDK 的依赖约束。为离线恢复，可以预先缓存清单对应的 PyPI 文件并设置 pip 的 `PIP_NO_INDEX` 与 `PIP_FIND_LINKS`。其他宿主组合继续按 SDK 需求选择本机依赖，其安装结果以实际锁为准。[Zephyr Python 清单](../../engineering/ci/ci/zephyr-python312-ubuntu24.txt) · [ESP-IDF Python 清单](../../engineering/ci/ci/esp-idf-python312-ubuntu24.txt) · [构建依赖](../../engineering/ci/ci/wheel-build-python312-ubuntu24.txt)

```sh
work=$(mktemp -d)
for pair in zephyr:zephyr-native esp-idf:esp32s3-idf; do
    framework=${pair%%:*}
    target=${pair#*:}
    bash engineering/ci/ci/provision-native.sh "$framework" "$work/$framework"
    mkdir "$work/result-$framework"
    bash engineering/ci/ci/run-native-offline.sh "$work/$framework" "$PWD" "$work/result-$framework" \
        bash engineering/ci/ci/replay-native.sh "$framework"
    mkdir -p "$work/receipts"
    mv "$work/result-$framework/native-receipt" "$work/receipts/$target"
done
bash engineering/ci/ci/release-python.sh "$work/release-python" "$work/release-wheel-cache"
XPLAT_PACKAGING_PYTHON="$work/release-python/bin/python" \
    python3 engineering/release/software_release.py --revision HEAD --out "$work/candidate" --native-evidence "$work/receipts"
```

发行组装用独立的打包解释器运行 PEP 517 和 pip。该环境验证锁定的 wheel 摘要和实装版本，组装阶段使用本地输入。启用 `PIP_NO_INDEX=1` 后，预备脚本从 `PIP_FIND_LINKS` 或已有缓存读取已核验的 wheel。验证包记录打包 Python 版本、已验证的包版本和打包锁摘要。[发行打包锁](../../engineering/ci/ci/release-python.txt)

每次 `--capture-native` 都从当前 Git 提交冷检出，在仓外工程实际编译、运行模型并写回执。传入 `--current` 时，会逐项比对已有输出与新观测。每条 CI 重建链使用各自构建器产生的原生回执。复验已发 v0.4.0 的历史算法可在其标签检出下使用当时的[迁移与复建说明](../releases/0.4.0.md)。

验证器要求被审提交是候选的祖先。受审树的唯一允许差异是当版的三份签收记录，及本迭代中 REVIEW 到 DONE 的状态登记。对 backlog 作字段级比较；任务内容、依赖或任何其他源码、文档、测试、工作流、计划的变动均须重新审查。候选资产的提交号、实测证据和 SHA256SUMS 在晋级时另外核验，以解决签收文件与自身 Git 提交号的循环依赖。归档复验所需的受审提交须存在于 Git 历史中。

通过 Release Gate 后，主线合并、注解标签、公开资产和 GitHub 记录分别核验。拿到二进制、运行模型、具备上板资格或允许量产分别对应不同结论。源码库中的规则模板只有经 GitHub 读回为生效才可声称强制执行。[GitHub 同步和主线规则](../engineering/github-sync.md)

## 绑定最终发行决定

[准备脚本](../../engineering/ci/ci/provision-native.sh)接收框架名和新目录，产出只供本次构建使用的运行时。联网安装只接触引导脚本和 CA，解释器、工具和 Python 包须与固定摘要相符，SDK 须与声明的 Git 提交一致。不得在此工位提供签名材料或生产凭据。[断网入口](../../engineering/ci/ci/run-native-offline.sh)接收运行时、独立检出、专用输出目录和命令。任何非零退出均废弃本次输出，换空目录重建。首构建器额外运行安装与外移数据测试，消费摘要必须与组装结果相等。发行组装另需固定的跨编译、仿真和覆盖率工具，参见[双重建](../../.github/workflows/rebuild-targets.yml)。

真实身份与授权由项目在受保护的 main 上复核。技术回执、签收、风险处置和公开发行授权分别取证。在已经满足原治理门的候选后继提交里，放入 `engineering/records/governance/v<完整版本>/acceptance.json` 及实际决定依据。文档含 repository、version、字符串 workflow_run_id、sha256sums_digest、distribution_authorization、supply_chain、release_authorization、residual_risks 和 acceptances。风险项逐一匹配该版台账的 RISK_ACCEPTED，含 id、owner、decision 和有效至当日 UTC 的 expires。无例外时为空数组。风险接受依据随候选中的 disposition 留档。

五项签收键为 architect、reviewer、qa、release_manager、project_owner。每项含 candidate_commit、candidate_tree、asset_manifest_digest、review_scope、qualification_scope、approver、decision、decision_date 和 evidence。证据含相对 Git 路径 path 和实际 sha256。日期为 ISO 日历日期。仅 software 范围适用。分发、正式发行和角色决定须为 APPROVED，供应链及例外须为 ACCEPTED。实施方不得代签。签收证据须能查回实际有权人和原始决定。机器验证字段、版本、内容和摘要，审批真伪仍由项目核验。

[晋级校验器](../../engineering/governance/governance.py)中的 `asset_manifest` 将 SHA256SUMS 以外的文件按名称排序，生成含 name、sha256、size 的紧凑 JSON 数组，键排序，末尾一个 LF。签收绑定该数组完整字节的 SHA-256。正式上传只接收受控 main 读出的后继证据及同一 SHA 的托管双构建。审批变更后重验，禁止用旧回执放行新资产。

## 0.7.0 内部候选

任务目标、依赖、验收、证据与状态以 backlog 为准，iteration 的 work_packages 用同一 ID 引用主要实现提交。关联的后续修复见 defects 及其证据。独立角色的阶段记录中，$LAB 表示各自的工作根目录。阶段结论只适用于记录中指定的修订。最终 review 和 qa 收据按冻结源码重新验证每项准则，发布经理另行核对两个收据。收据路径和角色见本页的治理说明。

在干净检出运行以下命令。内部候选门验证缺陷、任务、独立角色、证据摘要和冻结后允许的改动。即使内部验收通过，公开发布仍须额外验证权利、受控工件和授权。

```sh
python3 engineering/governance/governance.py status
python3 engineering/governance/governance.py internal-candidate
python3 engineering/governance/governance.py public-distribution
```

冻结修订的源代码、安装包、文档和产品归档与验证日志分开保存。最终签收只允许添加治理收据以及把已验收任务从 REVIEW 改为 DONE。实物与生产的先决条件不因内部软件验收而改变。
