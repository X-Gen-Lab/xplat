# 架构规则、不变量与质量门的独立追溯

首轮范围 `83187851ac489d80e75c3a8754332327a89c137a`。表内用完整路径、测试文件名或工作流标明可复跑入口。“本轮观测”只记录独立复核实际执行，或指明需从独立 QA、托管 CI 和签收获得的证据。候选正向结果与门禁遗漏同时保留。

## 架构规则

| 规则 | 责任实现 | 正向与拒绝依据 | 质量门与本轮观测 |
| --- | --- | --- | --- |
| ARCH-01 | `engineering/quality/check_architecture.py` 的布局与跟踪文件检查 | 健康索引通过；未知根、非普通跟踪文件和错误语言命名拒绝 | G01 检查当前八根通过，陌生根夹具退出 1；反向设备源归属存在 AUD-ARCH-03 |
| ARCH-02 | `catalog/modules.py` 和 `platform_dependencies.py` 登记声明权威；`host_dependencies.py` 归并 Python 身份 | 正常模块/包选择；重复 Component ID、错误交叉引用拒绝 | G02/G04 重复声明拒绝；Python 完整模块名冲突遗漏 AUD-ARCH-02 |
| ARCH-03 | 根 `xplat.py`、`xplat_engine.__main__`、`pyproject.toml` 调用 `xplat_engine.cli:main` | `test_installed_engine.py` 和 `test_distribution.py` 验证冷目录工作；未带平台或缺正式源时拒绝 | G11/G12 居于同一业务入口由源码核对；实际安装由 QA 工件记录支撑 |
| ARCH-04 | `host_dependencies.py` 和 `platform_dependencies.check_module_edges` | 正式 Host AST 通过；反向层、函数级导入环及模块依赖环拒绝 | G02 当前 166 条直接导入边、无静态环；单规则变异被测试识别；完整身份见 AUD-ARCH-02 |
| ARCH-05 | 正式 Host 导入禁止集合；工程入口调用公开函数 | `test_host_boundaries.py` 隔离数据和代码；`test_architecture_contract.py` 拒绝旧工具及 Engineering 导入 | G02/G11 静态 Host 图内未见反向工程依赖；实际安装独立验证由 QA 提供 |
| ARCH-06 | `platform/contracts/`、`platform_dependencies.check_contract_headers` | C99 标准头、已声明契约可以使用；现行契约拒绝 Provider 私有头 | G03/G05 受控 include 实验返回 1，独立 C SDK 头和公开符号核对通过 |
| ARCH-07 | `platform_dependencies.module_declaration`、Target 清单及 C SDK 源投影 | 当前 .c/.h/.ld 有声明或模块测试归属；跨模块源引用被拒绝 | G01/G03 57 份实际源核对；孤立 C 留空所有权仍通过，AUD-ARCH-03 |
| ARCH-08 | `backends/inputs.py` 与 GNU、SDCC、Native 实际预处理、链接闭包 | `test_gnu_module_contracts.py`、`test_sdcc_backend.py`、`test_native_backend.py` 校验实际头、对象和工具；未声明依赖须拒绝 | G03/G08 本轮静态 Include 反例通过，真实编译闭包由各后端实验记录承担 |
| ARCH-09 | `resolver/__init__.py` 输出数据；`build/run` 比较冻结 IR bytes | 八目标通过 Resolver；`test_locked_build_consumes_frozen_ir_without_resolving_again` 和变更计划拒绝 | G08 八份公开解析结果匹配；受影响锁路径由 Host 深审和 QA 执行 |
| ARCH-10 | `resolver/devices.py`、`resource_claims.py` | 实际板/Provider 资源保持；`test_fixture_ownership.py` 等拒绝冲突和超范围 | G07 本轮八个计划资源绑定和初始化对照无变化；硬件负例由 Device 审计提供 |
| ARCH-11 | 后端 Protocol、Executor 包装和插件身份登记 | 三个内置后端、多个实际执行器、独立 Field Meter 提供真实消费者；不需要多套项目流水线 | G02/G11 从实际调用链核对，安装执行依赖同修订 QA |
| ARCH-12 | `backends/native.py`、`examples/native` 与 SDK 固定输入 | `test_native_backend.py` 检查 CMake 的真实输入；拒绝 SDK 消费额外头或无人负责物理预算 | G06/G08/G10 在此核对架构归属；真实 ESP-IDF、Zephyr 执行由 QA |
| ARCH-13 | `build/frozen.py`、`plugins/identity.py`、各后端 | `test_composition_build.py`、`test_plugin_inputs.py` 等比对输入并拒绝哈希或工具漂移 | G08 本轮只核对按路径冻结的计划与处理边界；锁专项与 QA 记录为验收依据 |
| ARCH-14 | `verification/execution.py`、`verification/attempts.py`、产品事务 | `test_composition_build.py` 验证失败和中断；`test_product_composition.py` 检查成员失败不能获得资格 | G09 启动、执行、资格是分开的状态；最终结果需要 Host/QA 的直接运行 |
| ARCH-15 | `verification/images.py`、`product.verify_snapshot`、`release_matrix.py` | 被测镜像与产物可核对；替换、缺件、错 SHA 应拒绝 | G09/G12/G13 本轮核对责任入口，独立工件实测绑定 QA 和发行审计 |
| ARCH-16 | `engineering/history/recovery.py`、Host 禁止依赖、wheel 库存 | 固定恢复提交回放；正式入口或库存引用历史文件被拒绝 | G02/G12 历史动态 Bridge 已退出，受控未批准动态入口被拒；实际历史 replay 由 QA |
| ARCH-17 | `check_architecture.py` 生成后缀、`exceptions.json` 固定历史摘要、发行源集 | 健康候选通过；假 ELF、未批准跟踪产物和改动固定摘要拒绝 | G01/G12 假 ELF 退出 1，两代相同口径 96 产物/归档，字节总量相同 |
| ARCH-18 | `build_docs.py` 生成参考；正式 Schema 和 Host 模型提供字段 | 候选真实 CLI 帮助、Schema、公开头渲染；坏链接、锚点、非法引用应拒绝 | G04/G14 18 项门禁/文档回归通过，92 页成功；坏元 Schema 仍可通过静态门，AUD-ARCH-04 |
| ARCH-19 | 声明 Target/Board/Component/Provider、Backend/Executor 插件 | `test_registered_backend.py`、Field Meter、`test_sdk_extensions.py` 真正消费；无能力或冲突拒绝 | G11 本轮 API 和装配局部性由现行调用图核对；新物理 MCU、RTOS 的运行有独立测试要求 |
| ARCH-20 | `engineering/ci/check.sh`、`tests/qualification/test_architecture_contract.py`、工作流 | 正向正式树及测试通过；四项本地关闭规则的变异被抓获 | G01–G15 四变异均被对应断言捕获，漏发现与未部署的远端门仍单列 |
| ARCH-21 | Manifest→代码→真实使用者的所有权；`catalog/inventory.py` | 已有模块从 Build IR 或 C SDK 找到消费；无消费者模块由评审拒绝 | G02/G11 目前 24 正式声明和 57 C 归属；源归属门遗漏 AUD-ARCH-03 |
| ARCH-22 | `platform/components`、`platform/providers` 与合同/目标模型 | 可观察能力由模块入口编译；`test_sdk_extensions.py` 拒绝无静态绑定 ABI 或能力不足 | G05/G07/G10 归属在此核对；实际功能由同修订 Device/QA 执行 |
| ARCH-23 | `xplat_engine.cli`、`build`、`product`；历史只经专用入口 | 正式构建由单一通路实现，产品复用单镜像；重复声明和同 Python 身份应拒绝 | G02/G04 静态重复 module ID 被拒；同名 Python 物理身份仍有遗漏 |
| ARCH-24 | `engineering/history/recovery.py`、迁移说明、Git 旧提交 | 固定 tag/提交及工具链回放，当前版本拒绝旧工程/锁 | G05/G12 初版和候选身份分列；锁迁移及 62 历史 ID 的实际执行归 QA |
| ARCH-25 | `release_layout.summaries`、支持矩阵与模型级别 | 实际 Host 与模型级别对应，模型无权升级 HIL；`test_software_release.py` 有级别拒绝反例 | G10/G15 实物证据须外部工位和授权，当前均 BLOCKED |
| ARCH-26 | `check_architecture.check_test_discovery`、`engineering/ci/check.sh` | 当前发现 308+7；无声明目录、双发现应拒绝；零测试成功需要阻断 | G01/G02/G05 本轮实测目录发现，P1 AUD-ARCH-01 |
| ARCH-27 | `host/packaging/files.txt`、`stage_plan`、`verification/fixture.py` | 只读使用有效输入和已归属夹具；拒绝超范围或隐藏测试目录进入正式分发 | G03/G07/G08/G12 本轮正式 ELF 包装闭包和文件归属核对；模型消费 QA |
| ARCH-28 | `governance.py`、授权 JSON 和发布工作流 | 真实权利及角色可推进；无授权和无托管证据须拒绝，使用 `test_governance.py` | G15 授权文本 BLOCKED，远端不做写操作，正式状态由 Release 审计验证 |
| ARCH-29 | `engineering/quality/exceptions.json` 与 ADR | 仅精确路径/机制/摘要适用；通配、旧例外或改动历史摘要拒绝 | G01/G02 本轮 13 架构单测含例外和哈希反例 |
| ARCH-30 | `consolidation.json`、工件验证、独立 Review/QA | 同修订报告和可复跑命令；过期修订、无签收和证据错配应拒绝 | G13/G15 基线与交付树均实读，工程说明与资格记录保持独立 |

## 系统不变量

| 不变量 | 责任与实际实现 | 正向 / 反向证据 | 质量门及状态 |
| --- | --- | --- | --- |
| INV-01 | `build/frozen.py`、后端固定生效的输入、工具及可重定位命名空间 | `test_composition_build.py` 锁定与漂移测试、两次独立冷重建 | G08/G13 本轮结构与计划一致，冷重建对比由 QA 确认 |
| INV-02 | Resolver 冻结选择，后端校验实际头、目标对象、链接、SDK 和插件输入 | 差异编译器选项、GNU/SDCC/Native 真实依赖文件、未声明输入拒绝 | G03/G08 现行装配映射已实跑；Host/Device 专项和 QA 覆盖实际链接 |
| INV-03 | Resolver 及 Hardware 包裁定所有者；Executor 限定模型权限 | 八目标资源和初始化一致；`test_fixture_ownership.py` 寄存、引脚和 ISR 资源冲突拒绝 | G07 实际解析已核对；物理总线、争用以及模型观察由 Device/QA |
| INV-04 | GNU BFD、SDCC MAP、Native 已消耗环境、物理 region | `test_gnu_physical_memory.py` 多银行/CCM 别名；`test_sdcc_backend.py` 绝对项；不可信 Native 预算拒绝 | G06 由设备专项，静态计量与运行峰值分别判定 |
| INV-05 | `verification/execution.py` 记录真实观察，`attempts.py` 撤销旧尝试 | 真实退出、空回执、部分输出、超时、错误目标、产物变动、重复尝试拒绝 | G09 由 Host/QA 精确候选事务验证 |
| INV-06 | `verification/images.py`、Product 验证及发行 SHA/Receipt | `test_product_composition.py` 和 `test_software_release.py` 替换 / 旧资格拒绝；冷检出资产 SHA | G09/G12/G13 以同提交和影像绑定的审查证据为准 |
| INV-07 | `governance.py`、当前权利声明、工位、签收和托管流程 | `test_governance.py` 和晋级拒绝探针；当前未经授权被拒 | G15 权利文本 BLOCKED；组织真实签收、远端生效及物理状态保留外部判断 |
| INV-08 | `check_architecture.py`、正式 Schema、离线文档、测试迁移 | 94 份实际输入验证成功、92 页一致；坏元 Schema 和选择零测试仍是假阳性 | G01/G02/G04/G14 AUD-ARCH-01、04 是本轮需修复的证据 |

## 质量门

| 门 | 执行和拒绝证据 | 审查结果 |
| --- | --- | --- |
| G01 | `engineering/quality/check_architecture.py`，配 `test_architecture_contract.py` | 现行树和多数结构负例通过；反向 C 归属覆盖不足 |
| G02 | 同上，`host_dependencies.py` 和 `platform_dependencies.py` | 实际图无环，正反依赖侦测工作；完整模块名及测试范围遗漏 |
| G03 | `test_gnu_module_contracts.py`、`test_sdcc_backend.py`、`test_native_backend.py`，由固定 CI 执行 | 静态拒绝 Contract 私有头，真实闭包由对应后端测试 |
| G04 | `platform/schemas`、`catalog/modules.py`、静态门 | 94 个现行声明验证；元结构和未知清单字段遗漏 |
| G05 | `engineering/ci/check.sh` 上的合同、设备和历史组 | C SDK 三个导出和六份头复验；测试执行要求固定工具环境 |
| G06 | `tests/device/test_gnu_physical_memory.py`、SDCC 和 Native ABI 计量 | 要求物理内存证据与处置；设备范围由 Device/QA 报告判定 |
| G07 | `tests/device/test_hardware_composition.py`、`test_fixture_ownership.py` | 八个真实计划资源语义对应；物理冲突观测另见 Device 审查 |
| G08 | `tests/integration/test_composition_build.py` 及各后端输入链 | 冻结职责从代码验证；实际漂移和工具替换用例由 Host/QA |
| G09 | `tests/integration/test_composition_build.py`、`tests/system/test_product_composition.py` | 候选闭环需要 Host/QA 的实际失败及资格回执 |
| G10 | `release_matrix.py`、`native-adapters.yml` | 八行真实 resolve 通过；实际运行结果须与精确修订同一批次 |
| G11 | `upstream-components.yml`、`tests/independent/field_meter_qa.py`、分发消费 | 声明上游消费独立类型；同一候选的运行由 QA，合并必需性见 AUD-ARCH-05 |
| G12 | `test_distribution.py`、`software_release.py`、`release_sbom.py` | 库存成员与历史边界已独立核对；资产重建及 SBOM 由发行审计 |
| G13 | `reproducibility.yml` 同 SHA、两个 Builder 摘要比较 | 实际独立冷构建与托管记录分别核对。来源树不能被证据提交或历史成功替代 |
| G14 | `docs.yml`、`test_docs.py`、正式离线构建 | 5 文档单测及 92 页面生成通过；当前声明的主分支 required contexts 未列入 |
| G15 | `governance candidate`、`software_release --verify`、托管 staged workflow | 当前自己签发不可行；真实公发权利、独立签收、托管健康与物理资格必须分列 |

## 最终 Reviewer 复验入口

冻结新候选后，从另一个干净检出验证四项修复、原本通过的正例和拒绝路径。用安全探针重跑零发现、排除通配、同模块名、未申报 C 源、无效 Schema 及未知字段；已有断言变异应仍被抓获。要求运行日志给出真实退出码和测试数。验证当前正式声明、C SDK 公共头及实际 AST 依赖未出现未授权改变。将独立 Reviewer 的结论绑定候选 SHA 和树 SHA。

对所有审查轮次按独立角色复核证据。第 1、2、7、11 轮使用结构图、实际解析、设备公共头和门禁追溯。第 3、5、6、7 轮需要 Host/Device/QA 的 Build IR、实际编译器、计量、拒绝与事务证据。第 8、9、10 轮核对仓外消费者、固定历史和真实测试发现及执行。第 12、13 轮按同一提交的 SHA、发行清单、SBOM 及两路冷检出结果验收。任何外部授权、远端生效状态和物理工位按原始证据记录。
