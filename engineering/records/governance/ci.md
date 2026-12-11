# 本地 CI 入口验证

在同一台 Linux x86-64 主机上运行 `bash tools/check.sh`。本次引入 Host 目录校验、GitHub 离线计划及公共协议向量三组回归。测试时 xplat.py 的 SHA-256 为 f5f3f42df8cd0c33037fd3a781ace33d543396712df44a8c267f9a0af9be2dd3。两次均以全新临时目录分别构建两回 Host 包，使用锁文件并执行 SDK 契约；再执行 tests 与 simulation 测试并将两份三板包彼此及与证据归档逐字节对照。

|环境|结果|Host ZIP SHA-256|三板 ZIP SHA-256|
|---|---|---|---|
|Python 3.12.14，GCC 14.2.0|44 + 7 通过|21450603564ac5e02fe652d0641b8237e2b512e95e1855db6fc7fb7ed4c7463f|1e2ae944b90105969f0102b59f572c39557b36aa09458856d4333a4799ba4039|
|Python 3.13.5，GCC 14.2.0|44 + 7 通过|cfbbdbd5304433dcfc1ccb8ab3b87cc94968a32a21ad98801596261721fc75af|1e2ae944b90105969f0102b59f572c39557b36aa09458856d4333a4799ba4039|

逐成员比对发现，两个 Python 环境生成相同的 host-demo 可执行文件。platform.lock 中的 tools.python 不同，相应摘要也体现在 manifest.json 中。三板包使用同一套已有 MCU 镜像。以上覆盖同一 Linux 主机内的环境变化，跨操作系统、芯片固件从源重编及真板验证需另交证据。[Python 3.12 原始日志](check-python312.txt) · [Python 3.13 原始日志](check-python313.txt)

工作流使用 GitHub 托管的 Ubuntu 24.04，权限设置为 contents: read，检出后不保存凭据，调用与本地相同的脚本。状态检查名为 `Host contracts and product package`。临时 Git 仓库覆盖普通推送、PR、手动运行、新分支、历史样机标签、无父提交和仅文档变更。直接运行了工作流中的基准选择脚本。远端 workflow 运行记录待仓库接入。[基准探针记录](workflow-baseline.txt)

问题与 PR 模板按板卡、模式、实际证据记录，参考 Nexus 固定提交中的贡献说明。[Nexus README](https://github.com/X-Gen-Lab/nexus/blob/8b4f02e2148182da67cd1b037222ce8b9206484e/README.md) · [Nexus CONTRIBUTING](https://github.com/X-Gen-Lab/nexus/blob/8b4f02e2148182da67cd1b037222ce8b9206484e/CONTRIBUTING.md)
