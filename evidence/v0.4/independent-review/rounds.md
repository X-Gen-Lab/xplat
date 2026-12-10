# v0.4 迭代独立审查与回归

审查者为 `review04`。本记录覆盖实现过程中两轮反馈与开发者修复后的回归。最终回执另行绑定完整候选。所有归档签名测试和 Git 状态试验均在临时目录执行，角色使用 `fixture-*` 标识。

## 第一轮：包、设备与权限

| 检查 | 修复与独立重放 |
| --- | --- |
| Host 是否从资料目录执行 Python | 基线已观测数据目录的两个 Python 模块被执行。对 `9c0b3b88255ec70193b979d473af4d3e9ca38a13` 检出运行 `test_host_boundaries.py`，三个边界测试通过；`xplat_dist.py` 同时指出该分支的分发排表缺九个新模块。集成提交 `72ef80ec96a361f59ee7b81af10688da4e8d00c9` 的排表检查通过。从该提交创建 wheel，用隔离解释器分别加载随包数据、去除全部 Python 的外部资料。在两个仓外项目中各完成 init、resolve、configure、build、test、package、verify。观察到 36 个包模块和 59 条静态工程导入边，无环。[独立消费者探针](probe_engine.py) |
| 仓外 Provider 的嵌套公开头 | 将 AVR 双引脚示例的 `portb.h` 放入 `include/review/portb.h`，Provider 声明该头与 `include_dirs=["include"]`。初稿允许声明未导出的裸名，生成的头导致真实 AVR-GCC 配置失败。开发者在 `4ce1580aa0bfed63321ba6506f79b0bf51d56d7e` 修复。独立重放中裸名在 resolve 即被拒绝，正确的 `review/portb.h` 进入 C 源。`configure`、`build --locked` 完成，simavr 执行 ELF，观察到 `DDRB=22 PORTB=22`。 |
| 暂存草稿的 GitHub 权限 | 初稿把具有内容写权的令牌传给候选 Python 校验进程。开发者将 gate 与暂存拆为单独作业。对 `3b4979c` 实查，验证作业仅有读取权；写作业按已验证 run 和摘要重新取件，以固定工作流代码上传。直接提取工作流中的清单核验，在离线临时草稿上重放空草稿、完整草稿、漏件、摘要漂移和提交漂移五例。只有预期情况通过。对加入文档 CI 的集成提交 `1f479d0` 再次核实，6 个构建和测试工作流只读。[权限与草稿探针](probe_staging.py) |

## 第二轮：验收状态与证据信任

以 `5839c1d` 的校验器和真实 v0.3 基线历史，创建独立临时 Git 仓库。每次修改台账、回执或证据都建立新的 Git 提交。有效对照由不同的临时角色记录 review 和 QA，覆盖计划中的全部条件。修改一项后单独调用 `tools.governance.check`。初版已正确拒绝旧 XP-038 的证据改写、未被覆盖的已完成 XP-999、与实现者完全同名的 QA 和签后发生变化的文档。

下列四项在初版中被接受。开发者修复后，独立审查者对 `e0d21af6c7b0c960bf8d6af1d7ad7df8031f11bd` 使用原输入重复检查，所有返回结果符合预期。

| 输入与阶段 | 复验时的结果 |
| --- | --- |
| 与实现者同名但在末尾增加空格的 QA 角色 | `validate` 返回 `invalid role table`。 |
| review 和 QA 的 SHA 均正确，但所有检查指向单独的零字节证据 | `candidate` 返回 `empty independent evidence` 并列出具体 criterion。 |
| 缺少独立回执时将 XP-040 改为 DONE | `status` 和 `validate` 均拒绝，定位缺少的 review 回执。 |
| 存在归属于 XP-040 的开放 P1，将该任务改为 DONE | `validate`、`candidate` 均返回 `completed tasks have open blockers`。 |

原有对照仍然有效。XP-038 历史证据改写和计划外的 XP-999 分别得到独立拒绝原因；签后修改 `docs/vision.md` 会报告 `reviewed inputs changed`，完整临时回执的候选通过。开发者在 `928f117e98ea078a16e9028aed8e59657e005557` 引入阶段回执后复验，XP-040 仅凭适用于本工作包的独立检查可以完成，XP-041 出现在可执行列表。拿同一组回执签发完整候选仍被拒绝。13 个独立对照可用 `python3 evidence/v0.4/independent-review/probe_governance.py` 重放。[独立治理探针](probe_governance.py)

## 设备端和贡献者规范

`caf975c47afe2ffc4d61f0bdb5846aecd67a6e77` 中，`xp_transfer.h` 定义单所有者、调用者内存、预算、进度、取消、终态和时钟回绕。用 GCC 14.2.0 在独立输出目录运行 `make -C components/stream-transfer CC=gcc BUILD=/tmp/xplat-stream-review test sanitize`，普通 C99 契约程序和 ASan/UBSan 程序均成功。普通契约程序的外部符号中没有堆分配调用。硬实时响应和物理时序仍需在对应板卡上验收。

版本规范为平台、组件、API、输入格式、硬件包、板修订和产品等分别指出身份来源。实际调用仓外包管理器的版本匹配，对 `^0.2.3` 观察到 0.2.4 可选、0.3.0 拒绝，对 `^0.0.3` 观察到只选 0.0.3。IR 和锁按格式、所选源码及工具指纹复核，Firmware Image 另有格式版本与计数。执行 `test_registry.py` 的零主版本与循环依赖回归通过。

独立审查接受 ADR-0006、ADR-0007。前者定义硬件事实、行为契约、装配决定及验证的所有者，后者比较既有站点生成器和离线流程，明确工具及维护成本。在 `1f479d09231efb13150ad4b9d7647726b49030a7` 上，文档正负测试 4 项通过。完整离线构建生成 86 篇正文、107 个源码预览；搜索索引命中愿景、原则、架构、标准、路线图、决策及治理入口，CLI 参考包含真实 configure 帮助。

对 `5c0cdc6334db06758e421d192bbfb97141b8e17b` 独立检出，SDK 扩展测试 11 项通过。另复制 AVR 工程到仓外，IR 同时保留 `atmega328p-16mhz-ref`、`atmega328p` 及 `project/outputs.json` 的来源，记录 `portb-outputs → project/outputs.json`。`build --locked` 生成的 ELF 在 simavr 观测到 `DDRB=22 PORTB=22`。扩展尝试再次声明已有 `gpio.PD0` 时，resolve 报告原拥有者 `atmega328p` 和扩展来源。实板观测为 0。
