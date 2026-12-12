# v0.4.1 恢复工作证据入口

本轮以恢复 PR #65 的 `03fdd299f0e7a94524fcde0d2d7934fd3554343a` 为基线，Git 树为 `48331dbd3bb1e47c87a39c17a408d92a3e25a9fa`。历史 `v0.4.0` 的标签对象保留，解引用为 `4db10e24c194e0067cf8d677993f070834979829`。重新下载十件公开资产，读取 GitHub 给出的摘要并逐件一致；历史 SHA256SUMS 摘要为 `5d72a8095736084b694b6252078446abb905411badf6355e628fec6506f9bd9d`。[恢复 PR](https://github.com/X-Gen-Lab/xplat/pull/65) · [历史发行](https://github.com/X-Gen-Lab/xplat/releases/tag/v0.4.0)

历史修复对象 `e072c46a2f46960e2be679ffff6de39c96037d34` 和 `74ffbaa150a0621a494572ccd28b53f7bd07dec4` 均为基线的祖先。现存 v0.4 独立审查和 QA 是历史发布证据。原发行后 21 项审查的完整原报告、原始附件和其中四个依赖包的逐条扫描未从当前 Git、PR、Issue 或授权工作区取得。复核以现有 49 条缺陷、相关 Git 对象和可执行观察为依据。新增问题沿用同一台账。[历史审查](../v0.4/independent-review/rounds.md) · [缺陷与工作包](../../planning/iteration.json)

## 基线观察

| 范围 | 已取得的实际证据 |
| --- | --- |
| 托管 push 双重建 | 对该 SHA 的两条作业链各自运行 ESP-IDF 与 Zephyr，四份原生回执的字段、摘要和观察已读回并比较。两个 builder 的 SHA256SUMS 摘要均为 `ac7117ff4c1ece74d3c210708fb0e12451e39509964e866f45ac1ca60ea2b4db`。物理宿主身份未披露。PR 触发的构建验证的是 GitHub 生成的合并修订，精确候选结论引用 push 运行。[双重建](https://github.com/X-Gen-Lab/xplat/actions/runs/48704357391) |
| 托管软件工程 | 固定工具链的首个 builder 运行 332 项主测试和 7 项模拟测试，全部通过且无跳过。普通 Host CI 的 332 项含 18 跳过，7 项模拟通过。候选资格作业因缺少再分发授权退出非零。[Host 与资格](https://github.com/X-Gen-Lab/xplat/actions/runs/48704357409) · [外部消费](https://github.com/X-Gen-Lab/xplat/actions/runs/48704357424) · [离线文档](https://github.com/X-Gen-Lab/xplat/actions/runs/48704357550) |
| 独立仓外消费者 | 独立会话在固定 Ubuntu 环境用 sdist 构出并安装 wheel，运行五类仓外场景。46 条命令成功、10 条预期拒绝。双成员产品实测 Linux Host 与 ATmega328P 模型，强制成员退出 23 后拒绝封包并保留历史 ZIP，恢复后包字节相同。另从安装前缀独立链接 C SDK。观察仅绑定基线及当时工件。[官方消费回放入口](../v0.4/independent-qa/README.md) |
| 基线缺陷复核 | 独立会话逐项核对 49 个条目，包含原版与恢复版的执行失败、实际 ELF 地址、UART 契约、旧安装入口、静态依赖和阶段签收对照。原复现材料缺失的条目保留证据限制。`FIXED` 等待符合治理要求的独立关闭。[正式台账](../../planning/iteration.json) · [关闭与签收条件](../../docs/development/governance.md) |

## 托管输入漂移

`eed0577be0763138c49b15d412232080cc241213` 的两条 Zephyr 作业均实际执行成功，输出与观察相同。同名托管镜像的外部编译头目录摘要只在一处不同，经 Lock 和镜像清单传播到候选资产，比较作业因此拒绝。定位到目录摘要，具体文件未保留。修复复用签名软件包快照脚本，把原生宿主迁入固定镜像。该失败由 REC-HOSTED-NATIVE-INPUT-DRIFT 跟踪。[实际比较作业](https://github.com/X-Gen-Lab/xplat/actions/runs/48742743278/job/149842804753) · [固定原生环境](../../.github/workflows/native-adapters.yml)

首次固定容器候选 `a7121c05317f647773249d806d62b96af8740269` 已安装同一快照并校验源码。其工具缓存路径与 CPython 编译时加载路径不同，原生子进程清理环境变量后加载失败并返回 127。在同镜像复现后，将固定版 CPython 库登记为容器加载路径，并验证无 `LD_LIBRARY_PATH` 的解释器启动。该失败由 REC-CI-NATIVE-PYTHON-LOADER 跟踪。[首次固定容器运行](https://github.com/X-Gen-Lab/xplat/actions/runs/48744351844)

## 当前复验入口

| 工作包 | 主要证据入口 |
| --- | --- |
| XP-050 | 实际退出、输出 EOF、观察范围、测试资格撤销、成员尝试和历史归档验证。[单镜像](../../tests/test_composition_build.py) · [产品](../../tests/test_product_composition.py) |
| XP-051 | 真实 GNU 链接器选择、符号所有者、SDCC 实际链接输入、原生编译闭包和可信插件声明。[GNU](../../tests/test_gnu_module_contracts.py) · [SDCC](../../tests/test_sdcc_backend.py) · [原生](../../tests/test_native_backend.py) · [插件](../../tests/test_plugin_inputs.py) |
| XP-052 | G474 SRAM2 与 CCM 链接占用、CCM 地址别名、物理预算、实际夹具权限与两种 UART ABI。[内存](../../tests/test_gnu_physical_memory.py) · [夹具](../../tests/test_fixture_ownership.py) · [设备装配](../../tests/test_hardware_composition.py) |
| XP-053 | 阶段受审树、缺陷处置、必需托管作业、实际安装的原生 Python 构建依赖、配套工具链通知。[治理](../../tests/test_governance.py) · [发行](../../tests/test_software_release.py) · [SPDX](../../tests/test_release_sbom.py) · [通知](../../tests/test_product_notices.py) |
| XP-054 | 保留实际测试过的 manifest 与回执，核对完整工程、已安装消费者、八目标和两条同修订构建链。[测试镜像身份](../../tests/test_release_matrix.py) · [双重建](../../.github/workflows/reproducibility.yml) |

从 clean checkout 运行 `XPLAT_STYLE_BASE=v0.4.0 bash tools/check.sh`。`tools/release_matrix.py` 可用 `--artifacts` 在授权工作区保存实际运行的 ELF、MAP、Build IR、锁、计量和回执。Native-owned 目标各用 `--capture-native` 从同一提交独立运行，再将其回执目录用 `--native-evidence` 提供给组装器。完整命令、验收和复建流程见治理规范。[执行入口](../../tools/release_matrix.py) · [治理规范](../../docs/development/governance.md)

## 外部阻塞

SUP-04 等待权利人对自有代码、SDK、Host 安装包、固件和下游再分发提供可校验授权。SUP-05 的 `main` 读回为未保护，生效规则为空，当前 GitHub 集成读取管理员保护端点返回 HTTP 403，成员读回仅见一名管理员。SUP-07 的最新原生锁和托管回执确认 ESP-IDF 5.4.2 安装了 `cryptography 44.0.3`、`ecdsa 0.19.2`、`urllib3 1.26.20`。当前实际安装的 pip 是 26.3。SDK 约束限制 cryptography 和 urllib3 升级到已修复版本，ecdsa 公告目前没有修复版。升级或隔离处置须绑定实装依赖、原生重建及有权风险决定。[分发授权](../../planning/distribution-authorization.json) · [main 读回](https://api.github.com/repos/X-Gen-Lab/xplat/branches/main) · [Espressif 约束](https://dl.espressif.com/dl/esp-idf/espidf.constraints.v5.4.txt)

正式 Review、独立 QA 和 Release Manager 的恢复签收必须绑定最终修订和实际资产。授权缺失时执行候选门预期返回非零。物理工位、HIL、产品和生产资格继续由各自的授权记录和真实观察决定。[当前恢复版本](../../docs/releases/0.4.1.md) · [资格记录](../../planning/qualification.json)
