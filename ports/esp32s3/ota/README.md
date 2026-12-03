# ESP32-S3 原生双槽 OTA 工程验证

XP-021 使用 ESP-IDF v5.4.2 的 app_update、原生分区生成器与二阶段 Bootloader。工程包含三个可以按版本辨认的签名应用，演示同一设备从有效版本升级、确认、试运行失败，再恢复已确认版本。应用中的下一版镜像固定为构建时嵌入的数据，以便独立复测。产品可将镜像读入源改为完成身份认证和授权的传输，并保留本例使用的 IDF 校验、状态转换和分区所有权。

| 名称 | 偏移 | 大小 | 用途 |
|---|---:|---:|---|
| 二阶段 Bootloader | 0x000000 | 至 0x008000 | IDF 启动镜像 |
| 分区表 | 0x008000 | 0x001000 | IDF 生成的二进制表 |
| nvs | 0x009000 | 0x005000 | 非易失数据 |
| otadata | 0x00e000 | 0x002000 | 两份 IDF sequence、状态及 CRC |
| ota_0 | 0x010000 | 0x0f0000 | 首次启动 base，后续拒绝试运行的候选 |
| ota_1 | 0x100000 | 0x0f0000 | 经过试运行确认的 ready |
| 预留 | 0x1f0000 | 0x010000 | 保持擦除态 |

### 生命周期

1. 初装的 base 从 ota_0 运行。先将 ready 的签名字区剔除，仅保留完整的原生未签体，使用 esp_ota_begin、esp_ota_write、esp_ota_end 试写非活动槽；IDF 应返回 ESP_ERR_OTA_VALIDATE_FAILED，启动槽仍为 ota_0。
2. base 按 512 字节分块，重新写入完整、有效的 RSA 签名 ready，再调用 esp_ota_set_boot_partition 和 esp_restart。Bootloader 让 ota_1 进入 pending 验证状态。
3. ready 核对自身槽和原生镜像描述符，调用 esp_ota_mark_app_valid_cancel_rollback 完成确认。工程诊断随后将另一份签名有效的 reject 写入 ota_0 并切换。产品应把对应步骤替换为实际硬件健康检查和明确的升级策略。
4. reject 的诊断结果预设为失败，确认有可回退版本后调用 esp_ota_mark_app_invalid_rollback_and_reboot。ready 再次从 ota_1 启动，读回两槽状态。主机核对写回 Flash 的真实签名字节、两份 otadata 的 CRC、最后 64 KiB 预留区，并开启全新 QEMU 进程从相同 Flash 冷启动。

### 构建和复测

在 ESP-IDF v5.4.2 Python 环境中准备 Xtensa 工具链，设置 IDF_PATH 并运行 export.sh。构建还需要 OpenSSL。下面的命令在本目录执行，输出目录要求为空。ESP-IDF 原生工具输出 bin、Bootloader、分区表和 flasher_args.json；构建脚本只整理这些文件，QEMU 探针使用临时原始 Flash 文件。真实 ESP32-S3 的现存分区与本工程样机可能不同。

```sh
python build.py /tmp/s3-ota-build
python check.py /tmp/s3-ota-build --qemu /path/to/qemu-system-xtensa --records /tmp/s3-ota-uart
```

在工程 ZIP 根目录，只需安装 Espressif QEMU；Python 检查器使用标准库。签名可用 ESP-IDF Python 环境的 espsecure 交叉验证。

```sh
sha256sum -c SHA256SUMS
python3 source/check.py images --qemu /path/to/qemu-system-xtensa
python -m espsecure verify_signature --version 2 --keyfile images/engineering-public.pem images/ready.bin
```

### 身份、边界与实板交接

设备使用 `CONFIG_SECURE_SIGNED_ON_UPDATE_NO_SECURE_BOOT`，IDF 从当前运行应用的签名块取得可信工程公钥摘要并进行 RSA-3072/PSS 验证。初装 base 是本次模型的信任起点。每次重建生成一把临时测试私钥，在构建完成后删除；分发公钥、签名镜像与本次证据，签名在不同构建间会变化。模型无硬件 Secure Boot 信任根、产线 eFuse 或防回滚计数器，签名通过与产品对操作方/版本的授权分别验收。

实测模型版本为 Espressif QEMU 9.2.2 esp_develop_9.2.2_20261109。工程在 IDF 中使用软件 SHA-256，原生签名验证逻辑持续开启。共享 SHA/GDMA 加速器及其时序不在这个模型证据的范围内。需按确切 ESP32-S3 模组与板修订复测实物 Flash 表、重启原因、写擦期间掉电、试启动断电、签名错误、恢复和断电后保留的状态，并验证硬件信任根、产品密钥及回滚策略，才能进入实板签收。
