# v0.4 独立验收方法

签收对象是冻结的软件提交。QA 使用公开用户入口和独立临时目录，记录输入版本、退出状态、目标观测及工件摘要。项目检查生成的报告可以作线索；签收要求在目标树上重跑。正式状态及依赖由 [迭代计划](../../../planning/iteration.json) 管理。

[冻结前的独立实测](observations.json)记录试验提交、构建者、设备执行结果、声明预算与链接测量、文档行为、拒绝诊断及双构建原始摘要。正式签收由治理回执绑定最终源提交。

## 迁移前复验

在公开的 v0.3.0 提交 `b67d67e173bce9e3c405d719e8b451ebb0a4be75` 上，重新取得全部六个 Release 资产，核对 GitHub 资产摘要与 SHA256SUMS。公开 wheel 在空环境安装后，仓外 Host 项目成功构建、执行，产品归档经独立提供的摘要验证。使用该提交时间、Python 3.12、setuptools 68.1.2、wheel 0.42.0 及 umask 022 从公开 sdist 离线重建，产出的 wheel 与公开资产逐字节相同。改用 umask 077，ZIP 成员的 Unix 权限变化，说明复建时需要固定打包环境。[实测摘要、链接资源和目标观测](baseline.json)

GCC、AVR-GCC、ARM GCC、RISC-V GCC、SDCC 和模型就绪后，从 tag 的独立检出运行以下命令。原生 SDK 需要按其 README 构建环境，再使用安装后的 xplat。在两个新目录分别拷贝 Zephyr 与 ESP-IDF 的工程，执行其中的 configure、simulate。tag 的生产资格检查预期为退出码 1，报告列出需要台架和授权的工作项。[v0.3 源码](https://github.com/X-Gen-Lab/xplat/tree/b67d67e173bce9e3c405d719e8b451ebb0a4be75) · [原生执行步骤](../../../examples/native/README.md)

```sh
bash tools/check.sh
python3 tools/v03_matrix.py --with-ch32 --out "$work/matrix"
python3 tools/check_gates.py --production
```

## 版本检查表与验证方法

以下行与迭代计划的十六项门槛同序，供验收者定位执行入口。一个工作包可以有多项交叉检查。

| 项 | 工作包 | 从使用方能观察的结果 | 复核方法 |
|---|---|---|---|
| 1 | M0 | 愿景、范围、交付边界和路线一致 | 由 AGENTS、README、文档首页进入同一组权威文件，分别核对软件发行及产品资格 |
| 2 | M0、M2 | 项目、目标、板修订、执行域、镜像和证据名词有明确定义 | 对照术语表、Schema、IR 和发行材料中的实例 |
| 3 | M3 | 解析和构建在 Host，已选组件与绑定进入 Device | 比对最终 IR 输入、链接图、ELF 符号与实际读取数据 |
| 4 | M3 | 安装后的 CLI 与源码入口进入相同构建实现 | 比对统一产品的输出与错误路径，检查正常路径模块导入边界 |
| 5 | M5、M6 | 外部硬件包及全新设备类型通过项目清单接入 | 执行 field-meter，两实例的 selector、route、clock 与 scale 进入 C 对象并影响程序输出 |
| 6 | M3、M6 | Host 模块依赖有向，设备初始化有确定顺序 | 对比模块依赖审查与有环产品；要求配置器给出两个参与的实例 |
| 7 | M1 | 用户和贡献者从公开首页可达任务入口 | 从生成网站跟随导航；查看读者入口、搜索结果、离线相对链接 |
| 8 | M0、M1 | 单一权威规范可从其他入口追溯 | 对照权威索引与生成页，检查重名、无目标和失效锚点 |
| 9 | M1、M2 | README 与实际命令、规范相符 | 在仓外执行快速开始和实际新设备示例，核对输出和错误诊断 |
| 10 | M2、M4 | 公开栈、命名和约束可以在用例中复查 | 运行代码格式、C 编译契约和 Host 检查，抽查新增公共符号 |
| 11 | M2、M4 | API、Schema、ABI 与 IR 版本可定位 | 查看发行元数据、生成锁及 IR；用不相容契约作为拒绝输入 |
| 12 | M2、M5、M8 | 外部组件、Provider 和硬件包能按规范组合 | 在新的 Linux venv 中安装 XPlat 和单独构建的 Python Backend wheel；独立 C 包通过清单编入产品 |
| 13 | M4–M9 | 已承诺元组保留行为 | 新建工件目录运行跨目标矩阵及两个原生 SDK；观察 UART、GPIO、寄存器、checksum 及异常后的恢复 |
| 14 | M6–M9 | 仓外消费者运行其业务 | 更改同一个仓外工程的 scale，只改清单，已链接程序实报 15/55 → 35/55；两个无关路径的七种工件逐字节一致 |
| 15 | M7、M9 | 可公开声明的行为与证据层级相符 | 检查 Host、模型、物理、生产各入口；缺少实板、资格或独立签收时显式拒绝 |
| 16 | M9 | 分发包与发行资产可由干净环境验证 | 由两个干净提交检出构建发行资产，比较全量摘要；安装 sdist 产出的 wheel，重验独立消费者和归档 |

## 独立仓外项目

以下命令需要 Linux x86-64、Python 3.10+、pip、setuptools、wheel、GCC 及 binutils。测试会创建空 venv，通过离线 PEP 517 构建并安装额外的 `xplat.backends` 插件，复制外部硬件、Provider 和业务组件到两个临时目录。应用读回五个包含 0x00 与 0xff 的实际文件字节。检查器核验两次已链接 ELF 的输出、资源归属、插件实际读取的 ELF、工件内容及七种文件的重定位复现性。[消费者源码](../../../tests/independent/field_meter/project.json) · [黑盒执行器](../../../tests/independent/field_meter_qa.py)

```sh
python3 tests/independent/field_meter_qa.py --wheel "$wheel" --out "$work/consumer-result.json"
```

拒绝场景涵盖缺失能力、不支持的比例、重复引脚、初始化环、缺失 Provider ABI 和已锁定源码的摘要变化。配置失败后检查上次成功镜像的字节，成功重新配置后重新执行程序。旧版本在同一硬件及组件清单（去除新版的 Provider ABI 声明）上会给出 `no static binding ABI for device.counter@1`，记录于历史复验。

### 由安装包重复验证目标

CPU 模型、交叉工具链与原生 SDK 分别在 PATH 中就绪后，执行 [安装矩阵](../../../tests/independent/installed_matrix.py)。每一类使用独立的空目录、临时 venv 和同一 wheel 内的工程样例。最后核对镜像清单中的全部文件、目标实际输出以及被冻结的期望值，每项产物留在对应目录中。

```sh
python3 tests/independent/installed_matrix.py --suite firmware --wheel "$wheel" --out "$work/firmware"
python3 tests/independent/installed_matrix.py --suite zephyr --wheel "$wheel" --out "$work/zephyr"
python3 tests/independent/installed_matrix.py --suite esp-idf --wheel "$wheel" --out "$work/esp-idf"
```

### 离线文档与安装行为

有 Chromium、Python Playwright、Pandoc 和 Graphviz 的验收主机可运行以下命令。站点由本地回环地址提供，浏览器只允许读取本地构建内容，跟随实际读者入口，分别输入多词、无匹配和空查询。最后把网页中的每一段 CLI 帮助与空环境里安装的 xplat 实际输出逐字比对。检查器还遍历站点内部的文件及锚点。[浏览器验收](../../../tests/independent/offline_docs.py)

```sh
python3 tools/build_docs.py --out "$work/site"
python3 tests/independent/offline_docs.py --site "$work/site" --cli "$work/venv/bin/xplat" --out "$work/docs-result.json"
```

### 资格与晋级拒绝

在新的临时 Git 克隆中，验收者依次引入重复签收角色、缺权威源、P1 和超范围证据声明，然后用公开入口尝试晋级。该操作只改本机临时 Git 对象。用冻结前的待签收提交和该提交的完整资产可同时复验真实签收缺失的拒绝路径；未提交的测试草稿或历史资产不适合作为输入。[拒绝测试](../../../tests/independent/promotion_refusals.py)

```sh
python3 tests/independent/promotion_refusals.py --repo . --revision "$source_revision" --assets "$work/assets" --out "$work/refusals.json"
```

## T 与 S 的证据读法

| 证据 | 本轮可以核对的内容 | 适用支持级别 |
|---|---|---|
| T1 静态、T2 单元 | 规范、依赖、类型、算法和错误分支 | 硬件描述可登记 S0 |
| T3 契约 | 多个 Provider 的相同行为、边界以及拒绝条件 | 记录 Provider 和契约版本 |
| T4 集成 | 实际 Host 进程、独立消费者、组包和验包 | Host 记录为 Host；软件打包与设备资格分别记录 |
| T5 交叉构建与模型 | 链接后的目标镜像；模拟器加载镜像并读回预期状态 | 可为验证过的 MCU 能力记 S1（链接）、S2（模型）；逐目标、修订、Provider 和能力登记 |
| T6 实物 HIL | 对应板卡、修订、工位、授权、仪器和原始记录 | S3 需实板；S4 需相应长期、时序和故障测试 |
| T7 产品验收 | 产品配置、真实目标、签署的可靠性与交付结果 | S5 需获准产品资格 |

本次迁移基线的 MCU UART/协议、8051 校验、双 UART 绑定等各自有模型记录；CH32 的验证范围是 RV32IMAC 核心与内存。Zephyr native_sim 是宿主模拟配置。现场工位尚未建立，实板、长期运行和生产资格处于阻塞状态。独立的仓外文件设备在 Linux 进程上运行，证据归 T4。
