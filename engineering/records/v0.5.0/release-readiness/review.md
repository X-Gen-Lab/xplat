# XPlat v0.5.0 精简原生配置独立工程审查

**独立技术审查通过。正式发行仍为 BLOCKED。** 审查绑定提交 `86f0634fdb343198ff4046e556abcd96bb2896a5`、Git Tree `258cb079ec9825132b7c527e91adcaa429f2b0d4` 和下表的精简原生配置 A/B 资产。项目方和发布经理的签收留空。实际硬件运行次数为 0，HIL 和 Production 保持 BLOCKED。

## 资产身份与完整性

| 精简原生构建 | SHA256SUMS 的 SHA-256 | 签收合同资产清单 SHA-256 |
| --- | --- | --- |
| A | `9596371520b3568564d8ea5d1d62aee021fe283b87de27583e7469ff9ef0f5de` | `dcbee661dee071dd8663c552f880dc937aca2d7d9eebb7e5bd4b8cddfef69d3d` |
| B | `9596371520b3568564d8ea5d1d62aee021fe283b87de27583e7469ff9ef0f5de` | `dcbee661dee071dd8663c552f880dc937aca2d7d9eebb7e5bd4b8cddfef69d3d` |

两个组装任务均退出 0。独立读取两个原始目录，核对十件资产及 SHA256SUMS 的完整文件集合、大小、逐项摘要和全部字节。验证 ZIP、支持矩阵与 Qualification Record 都绑定同一源码提交。独立从实际资产重建 SPDX，生成的 SPDX 2.3 与原文件逐字节一致，包含 167 个包、951 个文件和 1,247 条关系。全部资产大小和摘要见机读审查记录。两次本地构建均在本次 Cloud 工位完成。

同一提交的宽工具配置资产继续留作诊断。精简组八件资产保持原字节，只有验证 ZIP 和 SPDX 变化，SHA256SUMS 相应更新。两个 ZIP 的成员集合完全相同，内容差异限于 `matrix/inventory.json` 和 `matrix/zephyr-native/platform.lock`。较宽配置的 `/usr/include` 多出 192 个头文件，共有文件字节一致，首个排序差异为 `elfutils/elf-knowledge.h`。移去这 192 个清单项重算，准确得到精简配置的 GCC 头目录摘要 `8032a9ab4902a709464d685de64851bb5a0343007adc146e3021824900ba1229`。此解释保留锁针对有效输入的严格性。可移植差异记录 SHA-256 为 `4c73d9b8737e4713a3f3233b6a54fdd7d7feaa0db1dee17970798c80fd4f82a7`。[原生环境差异](profile-difference.json)

## 独立执行和实际消费

- **Zephyr first。** 在已有固定 Ubuntu 原生环境以同一 commit 的独立浅检出执行。源码、SDK 路径重定位、wheel 安装及单独 Platform Bundle 的四次 native_sim 均观察到 `XPlat native received abc`。独立消费者解包时移除了 wheel 内置平台数据。两条安装消费路径得到同一 ELF 摘要 `282d1d5fd128499c589610ab01f494d1362efef61ad822f23ac59785ea6547db` 与观察回执摘要 `cb1975e74347677ea9c18fed2b3dd710fc68e953f52a84107f859c6f0e6892f3`。独立 first 和新 QA A/B 的 Zephyr IR、Lock、资源、结果和原生回执五个文件逐字节一致。对未声明外部头的负例实际拒绝且未发布当前镜像。
- **工件绑定。** 独立 first 从 sdist 用固定工具重建 wheel，并从 Git 冻结文件组装 Platform Bundle。实际消费的 wheel 摘要为 `c989ff057583975563ec237646b648310205cb9a1143e7723f39f004783481bd`，Bundle 摘要为 `284e38bc702ea35dfe17b4140b1ea5153d8169ec986dfbeab1db4ba71beb97ef`。两项与精简 A/B 的实际资产一致，消费者摘要文件自身的 SHA-256 为 `aad49e7a4c8205a9752469974516457a90dfec4fa14f8acea46a7182234928c1`。
- **ESP-IDF。** 新 QA 两份 ESP32-S3 实际模型回执均退出 0，五个原生文件逐字节一致，并对应验证 ZIP 的实际数据。八目标的验证矩阵来自同一候选，实际观察按 POSIX 和模型级别记录。
- **C SDK。** 独立从同一 commit 生成含 44 个成员的 C SDK，在 Debian GCC 14.2.0 上执行 SDK 与 Stream Transfer 测试，安装到新前缀后编译、链接并运行仓外 C99 消费者。重新生成的归档与精简 A/B 一致，SHA-256 为 `736a40291d5b4aae3d26b4cf8ab0d1cbf5345ad451e92aa51fd1ca7bbce6eb21`。独立消费的 stdout 摘要为 `74ba98c8a208485b31016f5a670eb856faf9b25e9c392655d82cdaa92273f14b`。
- **Robot Lab 离线验包。** 精简 QA 初次探针用裸 `python3`，因最小容器的默认路径缺 Python 而退出 127。独立复跑从相同精简环境加载固定 Zephyr Python，使用精简候选的原 wheel、Robot ZIP 和同一验包脚本，在仅有 lo 的容器实际安装并校验原四节点，退出 0，结果 `verified=true`。运行时和冻结资产字节保持原样。

## 原技术复核的适用范围

`07b37a3c` 是原候选，`b8c9fe2` 是其独立终审证据后继提交。相对原候选，Host Engine、Platform、产品、示例、版本、许可证、发行组装和分发输入清单在此次提名中保持相同，已有设备和 ABI 结构检查继续对应这些输入。相对证据提交，新增差分集中于工程 CI、独立消费入口、治理与晋级控制和文档。本次签发的独立工程结论只引用精简组的十件资产、两份清单与新原生回执。

- **R1 原生风险缓解。** 工作流先以固定源配置 SDK，再在仅有 lo、UID 1000、零有效 capability 和 NoNewPrivs 的容器运行。运行时、源码、GNU 工具和重定位 SDK 挂载均只读，输出与临时目录专用。独立执行两版原始 Bash 检查时，`feda035d` 对四种错误挂载继续进入 worker，`86f0634f` 对五种无效访问均退出 1，正例通过。复验确认 `CI-OFFLINE-MOUNT-CHECK` 修复。新 ESP-IDF 精确 Lock 仍记录 cryptography 44.0.3、ecdsa 0.19.2 与 urllib3 1.26.20。技术隔离已验证，`SUP-07` 的残余风险仍需有权方处置。
- **R2 仓库治理。** 提议的模板要求 PR、最新基线、过期审批失效及四项 GitHub Actions 检查。原恢复 PR 的真实 Check Run 证实四个 Job 均来自应用 15368。独立正反例核对了缺少上游检查和错误 App ID 的拒绝。授权工作流独立于技术 CI。2026-12-12 03:59:12 UTC 实际读取到远端 main 为 `4db10e24c194e0067cf8d677993f070834979829`，保护状态为 false，有效规则、规则集和必需检查均为空。管理员权限与旁路仍需有权人实际读回并验证，`SUP-05` 保持 BLOCKED。
- **R3 托管资格。** 技术流水线的实际 Bash 比较正例产生提交绑定的回执，并拒绝失败、跳过、取消、不同源和不同摘要。两条托管原生链的源码配置都调用最小 `native` 配置。独立读回的精确候选 GitHub Actions 运行数为零。工作流实际执行、托管资产读回及本地与托管环境差异仍待实测。
- **R5 与正式晋级。** 脱离候选树提交的五类正式决定在机器门中绑定候选、Git Tree、资产清单、SHA256SUMS、托管 run 及证据。定向测试验证角色分离、错误工件或范围以及过期风险的拒绝。真实精简 A 套件在 `python3 -B engineering/release/software_release.py --revision <候选提交> --verify <资产目录>` 下退出 1，诊断为 `public software distribution authorization BLOCKED`。先前尝试以 07b37a3c 的原资产验收 86f 也因 ZIP 修订不符被拒绝。正式授权、最终风险接受以及项目签收留待有权方。

本次定向测试实际通过 40 项。当前回归发现数从 327 增至 330，新增的是独立签收身份、Bash 挂载检查和 GitHub 合并策略三个测试。更新模型仍发现 7 项。离线知识库实际构建出 94 篇文档和 164 个源码引用。本报告对应独立 Reviewer 的实测，QA 的全量执行记录与项目正式决定另行保存。
