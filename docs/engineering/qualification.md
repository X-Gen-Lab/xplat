# 软件检查、实板取证与生产签发

产品门以授权工位和签发记录验收。当前软件发行使用[独立软件门](../development/governance.md)，包括受审源码、证据和具体工件。

发起人确认历史产品协议与 Boot 尚未设计，项目负责人已记录首版工程范围并完成 XP-007。当前没有实物台架，XP-008 继续等待首板、板修订、授权工位与产品测量条件。[首版范围](new-product-baseline.md) · [资格记录](../../engineering/governance/qualification.json)

## 日常 CI 与受控放行

在仓库根目录运行以下命令。第一条检查 backlog 中每个已签收任务的依赖，核对资格文件的字段与引用，并打印生产阻塞项。第二条在同一记录上执行正式放行判断，遇到未签收的基线或缺失证据会以非零退出。第三条还执行其余软件、封包及仿真回归。

```sh
python3 engineering/quality/check_gates.py
python3 engineering/quality/check_gates.py --production
bash engineering/ci/check.sh
```

资格检查工具的 PASS 仅表示命令所列判据通过。CI 日常使用预览模式，不写回任务状态。发布方需要将下述生产命令的退出码设为实际分发流程的前置条件。

## 从实测资料组成资格文件

1. 将受限文件置于产品方控制的证据目录，为目标固件、测试原始记录、资产或范围决定、试产签收各自计算 SHA-256。证据引用均为含 `file` 与 `sha256` 两个字段的对象，路径相对于证据目录。原始材料可以一直保存在私有环境。对公开报告使用脱敏引用，保留受控保管方能查回的实物编号。
2. 更新 `facts`。已确认现场有获准台架时令 `bench` 为 `available`。找到历史产品及授权材料时令 `legacy` 为 `identified`；从零设计时保留 `not_designed`，在 `legacy_decision` 登记 `kind=new_design`、`scope`、`authority` 和指向批准文书的 `decision`。保留历史兼容的决定使用 `kind=historical`。范围文书需写明使用权和再分发约束。
3. XP-008 的 `bench_scope` 指向获准的三板库存、修订、约束和恢复/试产条件文书。每条 `runs` 写明 `task`、`target`、`kind=physical`、物理板号 `serial`、实物 `revision`、台架 `fixture`、仪器 `instrument` 与上电/写入许可 `authorization`。另附两份证据引用，分别为实际烧录的 `firmware` 以及 `report`。采集人需在报告内保有对应 XP 所要求的烧写、读回、波形、供电、时序/资源或量产记录。工具核对实物元数据、文件内容摘要和签名；物理真实性及波形解读由受控证据签发方审查。
4. 目标名为 `avr`、`g474-bare`、`g474-freertos`、`esp32s3`。XP-008 至少一块有实测，其后各项按各自的目标表签收。XP-017 的 G4 两个模式须使用同一板号和修订。XP-027 每条最终复测额外记录 `candidate_sha256`，将所验能力和工装记录绑定到实际拟交付的包。产品的 `release` 登记获准 `authority`、批准文书 `approval` 与交付包 `artifact` 两个文件引用。
5. 冻结 backlog 原始文件及资格 JSON，将前者的 SHA-256 写入后者 `backlog_sha256`。产品受控签发服务对资格文件原始字节生成 Ed25519 分离签名；签名涵盖候选包与全部受控证据的摘要。验收方独立配置公钥及其 DER SubjectPublicKeyInfo 指纹。验收过程中保持资格、工件、信任配置和证据文件只读。生产私钥留在签发设施中。[公钥指纹与分离签名说明](../%E5%8F%91%E5%B8%83%E9%AA%8C%E7%AD%BE.md)

```sh
python3 engineering/quality/check_gates.py --production \
  --record /controlled/qualification.json --backlog engineering/governance/backlog.json \
  --signature /controlled/qualification.sig \
  --evidence-root /controlled/evidence \
  --trusted-key /trust/product-qualification.pub --key-sha256 "$APPROVED_SPKI_PIN" \
  --artifact /handover/product.zip
```

受保护的验收环境也可注入 `XPLAT_GATE_RECORD`、`XPLAT_GATE_EVIDENCE_ROOT`、`XPLAT_GATE_SIGNATURE`、`XPLAT_GATE_TRUSTED_KEY`、`XPLAT_GATE_KEY_SHA256`。批准机构和公钥指纹均需从独立渠道核验；能够修改资格 JSON 的贡献者无需持有签发权。登记已部署产品历史互通、实物或正式发布的已完成状态时，日常检查也会核验受控签名。公开 CI 无权读取受限材料时，应以受控 runner 的独立检查和经批准可发布的证据摘要完成签收安排。

目前预览允许继续软件开发，生产检查预期失败。自动化测试中的完整签名样例在临时目录用测试密钥产生，验的是签名、内容绑定和拒绝逻辑，实际产品资格仍以受控环境和现场资料为准。

从零启动产品时，项目负责人用经 PR 复核的范围文书冻结工程基线，门禁核对文书摘要。历史兼容声明及生产资格按上方签发流程核验。[首版范围](new-product-baseline.md)

XP-008 / XP-013 现有 Linux 串口采集器，可核对 USB 身份、保存五向量原始字节及失败现场。无板自检使用独立 PTY 进程。工位填写实物资料、保存独立烧写读回并实际采集后，将报告纳入受控证据目录。[首板串口工位](serial-bench.md)
