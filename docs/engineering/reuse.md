# XP-007 既有协议与 Boot 资产登记

**登记结论。** 已查明四个公开仓库的源码版本、格式、使用权依据与试验入口，并执行四项上游 Boot 工具测试。XP-007 建议保留 `blocked`。当前缺的是产品方对已部署版本、历史样本用途与再分发范围的确认，或权利人对采用替代基线的明确决定。这直接影响 XP-010 的持久协议兼容声明及后续更新实现。[机器可读清单和测试输出](../../engineering/governance/upstream-assets.json) · [验收原文](../../engineering/governance/backlog.json)

## 哪些现有资产可以用于哪一层

| 源码与授权 | 格式或行为 | 对 XPlat 的决定 |
|---|---|---|
| XGen Link 0.0.1，提交 `a1ce1dfa72107274345722fa8aaafaf9fa8e0da4`。固定树未找到协议项目级许可证，GitHub 许可元数据为空。两处辅助脚本自带 MIT 声明，协议实现标有版权。 | 当前 Wire v1 以 A5 5A 开头，基本头 24 字节，小端，含 TLV、可选认证标签和 CRC-16/MODBUS。头和全帧分别核算 CRC。上游提示，早期同号 Wire v1 可能使用不同的 flags 和 TLV 编号。 | 用固定出处登记 v1 的迁移差异。待权利人明确授权再引入协议实现、原文和测试代码。XPlat 的 0x7e 回显帧与 CCITT-FALSE 用于本仓样机回归，旧产品互通另行验证。 [版本](https://github.com/X-Gen-Lab/xgen-link/blob/a1ce1dfa72107274345722fa8aaafaf9fa8e0da4/cmake/XglVersion.cmake) · [线格式](https://github.com/X-Gen-Lab/xgen-link/blob/a1ce1dfa72107274345722fa8aaafaf9fa8e0da4/docs/zh/reference/protocol/v1/wire-format.md) · [迁移](https://github.com/X-Gen-Lab/xgen-link/blob/a1ce1dfa72107274345722fa8aaafaf9fa8e0da4/docs/zh/guides/migration.md) · [源码树](https://github.com/X-Gen-Lab/xgen-link/tree/a1ce1dfa72107274345722fa8aaafaf9fa8e0da4) |
| Universal Boot 1.0.0-rc.1，提交 `80816ea110b42855a0f8d4f79ba28f0a16803562`，原创部分 MIT。 | 单组件文件 UFI1 含 96 字节固定头、TLV、预留填零区、64 字节 P-256 ECDSA 签名与载荷。SHA-256 覆盖约定内容；目标身份、硬件范围、执行位置与安全计数器参与准入。 | 以公开签名封套和公钥夹具作为格式检查的候选。这项授权不涉及客户镜像或生产密钥。复制实质性 MIT 材料须保留版权和许可。子模块逐项核对。 [授权](https://github.com/X-Gen-Lab/universal-boot/blob/80816ea110b42855a0f8d4f79ba28f0a16803562/LICENSE) · [镜像格式](https://github.com/X-Gen-Lab/universal-boot/blob/80816ea110b42855a0f8d4f79ba28f0a16803562/src/image/README.md) · [公开签名夹具](https://github.com/X-Gen-Lab/universal-boot/blob/80816ea110b42855a0f8d4f79ba28f0a16803562/tests/behavior/image_vector.h) |
| Universal Boot Tools 1.0.0-rc.1，独立仓快照 `bfc284e86504d622b1dd57a3ebeae82936fca24b`，MIT。 | 离线构建 UFI1 和 UFR1。UFR1 包含 12 字节前缀、规范 JSON、64 字节签名，再按清单顺序存储成员。发布授权与每板镜像验证各自有责任边界。 | 本次运行**设备仓锁定版本** `7ba214cfd89ef5e867381e737cdb1c948faf4b9e` 的测试；该提交同为 1.0.0-rc.1。以固定位点复验后再升级包，不凭版本号认定两个快照可互换。 [独立仓授权](https://github.com/X-Gen-Lab/universal-boot-tools/blob/bfc284e86504d622b1dd57a3ebeae82936fca24b/LICENSE) · [精确配套版本](https://github.com/X-Gen-Lab/universal-boot-tools/tree/7ba214cfd89ef5e867381e737cdb1c948faf4b9e) · [UFR1 定义](https://github.com/X-Gen-Lab/universal-boot/blob/80816ea110b42855a0f8d4f79ba28f0a16803562/docs/reference/release.md) |
| Universal Boot Host 1.0.0-rc.1，提交 `de0c8ee024708287259ca5df3ac19eb99d1413b2`，MIT。此提交与设备仓 `tools/update` gitlink 一致。 | UFF1 逻辑线帧含 12 字节头、正文及 IEEE CRC-32，按请求 ID 匹配应答。Host 协调已验证的 UFR1，查询设备进度，等待每板确认。 | 将已测试的 Host 线向量和多板模拟应答列作候选验收输入。实际旧 Boot、下载器和总线捕获仍要来自产品侧。 [授权](https://github.com/X-Gen-Lab/universal-boot-host/blob/de0c8ee024708287259ca5df3ac19eb99d1413b2/LICENSE) · [UFF1 定义](https://github.com/X-Gen-Lab/universal-boot/blob/80816ea110b42855a0f8d4f79ba28f0a16803562/src/protocol/README.md) · [主机线向量](https://github.com/X-Gen-Lab/universal-boot-host/blob/de0c8ee024708287259ca5df3ac19eb99d1413b2/tests/test_update.py) |

XGen Link 的公开互通夹具由 C 端点和 Python 双进程驱动组成，可按 boot 或 full 配置验证；上游列出 ACK 丢失重传、重复交付检查和乱序/SACK 场景。本次登记定位到具体文件和 git blob，未执行该仓源码。档位、对端实现、节点和中继版本应写入历史兼容记录。[独立端点](https://github.com/X-Gen-Lab/xgen-link/blob/a1ce1dfa72107274345722fa8aaafaf9fa8e0da4/test/interop/interop_peer.c) · [测试驱动](https://github.com/X-Gen-Lab/xgen-link/blob/a1ce1dfa72107274345722fa8aaafaf9fa8e0da4/test/interop/test_wire_interop.py) · [互通规约](https://github.com/X-Gen-Lab/xgen-link/blob/a1ce1dfa72107274345722fa8aaafaf9fa8e0da4/docs/zh/reference/protocol/v1/interoperability.md)

## 此次运行覆盖了什么

2026-12-03 在 Linux 上以 Python 3.12.14、OpenSSL 3.5.7 运行了以下四项测试，均正常退出。设备仓锁定的两个 Python 工程位于独立临时目录。每条命令从相应仓的 tests 目录执行，将工具源码根加入 PYTHONPATH；Host 用例同时加入 Host 和配套 Tools 的源码根。命令、输出与执行版本已逐项归档。[记录](../../engineering/governance/upstream-assets.json)

| 运行位置 | 实际验证 |
|---|---|
| Tools，tests/test_image.py，HostImage.test_independent_wire_layout_and_signed_scope | Python 离线工具生成的 UFI1 可按字段布局和签名覆盖范围独立检查。 [测试](https://github.com/X-Gen-Lab/universal-boot-tools/blob/7ba214cfd89ef5e867381e737cdb1c948faf4b9e/tests/test_image.py) |
| Tools，tests/test_release.py，AuthenticatedReleaseTests.test_two_signed_members_are_restored_and_verified | 两个签名成员进入同一发布包后，可分别还原与校验。 [测试](https://github.com/X-Gen-Lab/universal-boot-tools/blob/7ba214cfd89ef5e867381e737cdb1c948faf4b9e/tests/test_release.py) |
| Host，tests/test_update.py，WireTest.test_cross_language_vector_and_crc_rejection | 固定 UFF1 字节序列的编解码与 CRC 检查通过。载荷是测试夹具；此检查只覆盖帧层。 [测试](https://github.com/X-Gen-Lab/universal-boot-host/blob/de0c8ee024708287259ca5df3ac19eb99d1413b2/tests/test_update.py) |
| Host，tests/test_fleet.py，ReconciliationTests.test_prepare_and_activate_ack_loss_resume_same_device_transaction | 模拟设备准备及激活应答丢失后，主机沿原事务恢复。 [测试](https://github.com/X-Gen-Lab/universal-boot-host/blob/de0c8ee024708287259ca5df3ac19eb99d1413b2/tests/test_fleet.py) |

当前 XPlat 三板演示镜像、开发签名包和上述上游格式具有不同来源。量产兼容声明要求已部署 Boot 的版本、工装、授权身份与真实设备上的确认结果可追踪。此次工作未进行设备升级，未取得任何产品私钥或历史抓包。

## XP-007 剩余签收条件

| 谁提供 | 可接受的最小证据 | 本次状态 |
|---|---|---|
| 历史产品维护人 | 列出至少一个拟兼容产品、板卡修订、节点/中继或 Boot/工装版本、链路与升级策略；指明要保留哪种互操作。 | 待提供 |
| 协议权利人与产品资产保管方 | 在私有受控位置记录历史规范或脱敏双向帧、旧镜像/封套及预期结果，登记内容摘要、来源、允许人员与用途；逐项指定是否准许随包分发。 | 公开 Boot 授权已查明；产品材料及协议实现授权待确认 |
| 产品负责人或有权决策者 | 如无可用历史样本，可记录明确的替代决定，指定基准提交/线版本、放弃的历史兼容范围、有效产品与批准人。 | 待决定 |

公开清单仅收录事实、链接、摘要与测试结果。生产签名私钥、每设备种子、未授权客户抓包、私有固件和工位数据库不纳入公开交付；受限材料采用保管位置与指纹作引用。发布负责人得到以上证据后可复核 XP-007，派生的兼容声明应关联到实际对端试验和范围决议。

2026-12-03 更新。发起人确认产品从零设计，负责人已冻结首版工程范围、明确第三方使用边界和适用板型。上表是盘点时的历史状态。[现行范围决定](new-product-baseline.md)
