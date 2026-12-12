# v0.5.0 独立架构复核

在独立工作树复核精确候选 `83187851ac489d80e75c3a8754332327a89c137a`，与恢复基线 `0ec6385cc63e63ac491b93bfad8d736032773e41` 对照。以下是独立工程观察。八目标实际运行结果由同修订的 QA 记录提供，项目方签收及发行授权由项目治理程序处理。

| 复核项 | 操作和观察 |
| --- | --- |
| 仓库与 Host 边界 | `python3 engineering/quality/check_architecture.py` 通过。800 个跟踪文件，八个顶层业务目录，71 个 Host 模块，门禁核对 166 条导入边。单独解析 Python AST，文件和层间静态依赖均无环，正式 Host 无历史桥或工程脚本依赖。审核的 286 个发行源成员没有 Engineering 文件或已退出的 SDK、Runtime、Ports 树。223 份历史记录、13 份许可材料和 2 份依赖归档的 Git 对象均可在候选树定位。 |
| 装配合同 | 从恢复与候选两个工作树分别运行公开 `python3 xplat.py resolve`。八目标的 Board、修订、Profile、ABI、预算、Provider、设备绑定、资源申请、初始化、模块依赖及翻译单元数均一致。IR v1 迁移到 v2。旧构建锁在新版 `build --locked` 明确拒绝。 |
| Host 实际运行与重建 | 两份独立复制的 composition 工程均通过 configure、test --locked、verify --require-test。ELF、IR、锁、Map、工件清单和执行回执的 SHA-256 逐项一致。实际运行的 ELF 为 `081c3b0ff837804568cbaa25a4fceb831ec59837e7430dac4e92f14dc2f16952`，与恢复版 GNU Host 镜像相同。 |
| 仓外扩展 | 对候选 wheel 和单独构建的 Backend 执行 `tests/independent/field_meter_qa.py --wheel <wheel>`。仓外 Board、Target、Provider 和 Backend 在两个目录实际运行，输出 15/55，调整参数后输出 35/55。原参数下七份工件逐项相同，六项反例正确拒绝，包括资源冲突、缺少 ABI 和冻结源漂移。 |
| 独立 C SDK | 用 `engineering/release/c_sdk.py --revision <候选> --output <归档>` 两次生成同一归档，SHA-256 为 `10604386e06c319fd5f378b4f57607c80627056c3f09dc40fb13c57a7fba9bb2`。拆包运行 `make -C sdk test` 与 `make -C components/stream-transfer test`，把 SDK 安装到独立前缀，以该前缀的头和静态库重新编译并运行另一份样例，stdout 与源码消费一致。 |
| 文档与试验迁移 | `python3 -m unittest discover -s tests -t . -p test_docs.py -v` 通过 5/5。`python3 engineering/documentation/build_docs.py --out <目录>` 生成 92 页和 141 项源码参考，活动文档零缺失链接。用分类后的发现入口核对 315 个现行测试 ID。297 个来自恢复测试，新增 18 个；62 个旧 ID 由 `engineering/history/recovery.py regressions` 从固定恢复修订回放。两代发现均无错误。随后单独运行 `test_release*.py`，通过 13/13。 |

迁移阶段记录的 PEP 517 导入和 wheel 路径错误、历史 Markdown 迁移后的相对链接、8051 与 Host 源链接、旧 schema 1 组件进入正式目录及 SPDX 测试旧引用，均在后续候选对应检查中复验。候选的发行库存、Git-free sdist 与直接构建 wheel 的逐字节比较及仓外安装测试通过 3/3。Platform Bundle 外置消费通过。通过 `XPLAT_ROOT` 从独立安装的 wheel 初始化、配置、执行并验证 Host 工程。包 SHA-256 为 `ce0a475c88415873348b54381548e20f5b1abec8a85032dae310de0b6ff55711`，执行的镜像 SHA-256 为 `0cd71b0ca01934043b31d2eb61413f87507ff278cde911538dce8915b2ac0d2a`。独立核对后期恢复的两处 Nexus 远端路径与基线相同，固定提交的四个文件均返回 HTTP 200 并通过锁定 SHA-256。候选完整发行工件的同修订结果以 QA 工件记录为准。

四个移除的兼容包装承载的正式行为仍由 Host 提供。`tools/composition.py` 转归 Resolver 和 Manifest，`tools/composition_build.py` 转归 Build、Model 和 Verification，`tools/registry.py` 与 `tools/workspace.py` 分别转归正式 Registry 和 Workspace 的 CLI 与服务。更新的迁移台账把这四项登记为 REPLACE 并列出现存目标路径。旧文件仍可通过恢复提交取回。正式发行仍受已登记的公开分发权利、独立签收与生产资格限制。此次复核使用独立 Codex 工作树，没有项目方角色签发。
