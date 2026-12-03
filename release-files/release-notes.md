工程预览交付首版 XPlat SDK、目标构建锁、G474 独立 Boot/App/Recovery、ESP32-S3 原生 OTA、三节点通信编排和工位工具。参考产品的 28 项任务已验收 11 项，实体板、断电、试产、生产签发和接收资料仍待取得。镜像使用工程测试身份。

| 资产 | 用途 |
|---|---|
| `xplat-locked-targets.zip` | Linux、AVR、G474 裸机和 FreeRTOS 的七种基础或运行时配置，共 19 个构建产物和七把锁 |
| `xplat-g474-update.zip` | STM32G474RET6 双 Bank 工程的 Boot、应用、恢复、UFI1 封套、开发公钥及链接图。独立 Boot 实际进入 Renode UFF1 服务；暂存、授权和恢复在 Host NOR 模型执行 |
| `xplat-s3-native-ota.zip` | ESP-IDF 5.4.2 的三种 RSA/PSS 工程映像、Bootloader、原生分区表及回放程序。QEMU 验证确认、失败回退及冷启动 |
| `xplat-history.bundle` | 公开 main 与 sample-0.1、此次预览标签的完整可达 Git 历史 |
| `xplat-preview.spdx.json`、`xplat-supplements.json` | SPDX 2.3 工件清单与两组附加更新包的固定来源 |
| `SHA256SUMS` | 六个上述文件的下载校验值 |

将发布附件下载到同一目录可复核并进入工程。

```sh
sha256sum -c SHA256SUMS
git clone -b main xplat-history.bundle xplat
git -C xplat checkout --detach v0.2.0-preview.1
(cd xplat && bash tools/check.sh)
unzip -q xplat-locked-targets.zip -d verified-assets
mkdir -p verified-assets/extra
cp xplat-g474-update.zip xplat-s3-native-ota.zip verified-assets/extra/
python3 xplat/tools/rc_inventory.py verify --repo xplat --commit v0.2.0-preview.1 \
  --report-dir evidence/preview-targets --assets verified-assets \
  --extra-manifest xplat-supplements.json --document xplat-preview.spdx.json
```

完整工程检查通过 133 项工程测试和 7 项更新模型测试。两个独立的 GitHub 运行器各自还原和构建七种配置，目标锁与工件清单一致。实板验证和生产签发按各自资格门执行。G474 主槽开始擦除后依赖暂存镜像续装或授权恢复；S3 归档中的候选镜像用于验证原生状态机和签名。第一版适用范围及每项遗留的验收条件见仓库台账。[工程交接](https://github.com/X-Gen-Lab/xplat/blob/v0.2.0-preview.1/docs/engineering/delivery-status.md) · [独立重建](https://github.com/X-Gen-Lab/xplat/actions/runs/47027934266) · [SDK 评审](https://github.com/X-Gen-Lab/xplat/pull/30) · [生命周期评审](https://github.com/X-Gen-Lab/xplat/pull/31)
