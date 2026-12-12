# ESP32-S3 原生双槽 OTA 工程验证

XP-021 使用 ESP-IDF v5.4.2 或 v5.5.6 的 app_update、原生分区生成器与二阶段 Bootloader。工程包含三个可以按版本辨认的签名应用，演示同一设备从有效版本升级、确认、试运行失败，再恢复已确认版本。应用中的下一版镜像固定为构建时嵌入的数据，以便独立复测。产品可将镜像读入源改为完成身份认证和授权的传输，并保留本例使用的 IDF 校验、状态转换和分区所有权。

| 名称 | 偏移 | 大小 | 用途 |
|---|---:|---:|---|
| 二阶段 Bootloader | 0x000000 | 至 0x008000 | IDF 启动镜像 |
| 分区表 | 0x008000 | 0x001000 | IDF 生成的二进制表 |
| nvs | 0x009000 | 0x005000 | 非易失数据 |
| otadata | 0x00e000 | 0x002000 | 两份 IDF sequence、状态及 CRC |
| ota_0 | 0x010000 | 0x0f0000 | 首次启动 base，后续拒绝试运行的候选 |
| ota_1 | 0x100000 | 0x0f0000 | 经过试运行确认的 ready |
| 预留 | 0x1f0000 | 0x010000 | 保持擦除态 |

## 生命周期

工程与网关共用 [ESP-IDF OTA Provider](../../../platform/providers/native/esp-idf/ota/include/xp_idf_ota.h)。升级任务独占一个零初始化上下文和非活动槽，禁止并发更新。每次调用都在任务中同步执行，耗时取决于原生擦写和校验。分块之间可调用 `xp_idf_ota_cancel`，原生释放失败时保留所有权并重试。操作方、版本和下载授权由产品校验，传入受信清单给出的完整文件长度和 SHA-256。

1. 初装的 base 从 ota_0 运行。先验证取消部分传输、截断校验、坏首字节引发的原生写入拒绝、错误摘要和未校验激活均不会切槽。完整签名镜像的摘要失败后，继续试写移除末尾 RSA 签名扇区的镜像。原生验证必须返回 `ESP_ERR_OTA_VALIDATE_FAILED`。坏首字节测试覆盖 `esp_ota_write` 的实际错误返回，Flash 控制器故障仍需专用工位验证。
2. `xp_idf_ota_prepare` 选择下一槽，拒绝待确认的试运行和冲突的启动选择，并调用 `esp_ota_begin` 擦除整个非活动槽。若仅擦除新文件覆盖的范围，上次写入的签名扇区可能残留并改变短镜像的验证结果。按 4096 字节 RAM 块调用 `xp_idf_ota_write`。末块可更短。任何超出授权长度的写入都会终止本次传输。
3. `xp_idf_ota_verify` 要求长度完整，先执行 `esp_ota_end` 的原生签名和镜像验证，再从 Flash 逐块回读整个文件校验 SHA-256。`xp_idf_ota_activate` 复核启动槽与摘要，调用 `esp_ota_set_boot_partition`。应用主动重启，Bootloader 让 ota_1 进入 pending 验证状态。
4. ready 核对自身槽和原生镜像描述符，调用 `xp_idf_ota_resolve_trial(true)` 确认并写入另一份有效签名的 reject。reject 在等待窗口后通过 `xp_idf_ota_resolve_trial(false)` 请求原生回滚，确认有可回退版本后，IDF 将 ota_0 标为 INVALID 并重启。产品应传入实际硬件和服务健康检查结果。
5. 检查器逐字节核对两个持久槽位、两份 otadata 的 CRC 和状态、最后 64 KiB 预留区，再以全新 QEMU 进程从相同 Flash 冷启动。第二轮从相同初装字节重跑，在 reject 进入 PENDING_VERIFY 后提前结束进程并证实在盘状态。新进程重新启动后，须由原生 Bootloader 将 ota_0 标为 ABORTED，重新进入已确认的 ota_1。检查器不改写 otadata。

## 构建和复测

在对应的 ESP-IDF v5.4.2 或 v5.5.6 Python 环境中准备 Xtensa 工具链，设置 IDF_PATH 并运行 export.sh。构建还需要 OpenSSL。下面的命令在本目录执行，输出目录要求为空。ESP-IDF 原生工具输出 bin、Bootloader、分区表和 flasher_args.json；构建脚本只整理这些文件，QEMU 探针使用临时原始 Flash 文件。真实 ESP32-S3 的现存分区与本工程样机可能不同。

```sh
python build.py /tmp/s3-ota-build
python check.py /tmp/s3-ota-build --qemu /path/to/qemu-system-xtensa --records /tmp/s3-ota-uart
```

本版 `build.py` 仅接受两条固定提交，生成签名后逐个用 espsecure 和临时工程公钥交叉验证。检查器记录 manifest、QEMU 版本、检查器和四次原始 UART0 捕获的摘要。检查器使用 Python 标准库。历史工程 ZIP 须使用该 ZIP 自带的源文件和配套清单，不能混用不同版本的清单字段。

```sh
sha256sum -c SHA256SUMS
python3 source/check.py images --qemu /path/to/qemu-system-xtensa
python -m espsecure verify_signature --version 2 --keyfile images/engineering-public.pem images/ready.bin
```

## 身份、边界与实板交接

设备使用 `CONFIG_SECURE_SIGNED_ON_UPDATE_NO_SECURE_BOOT`，IDF 从当前运行应用的签名块取得可信工程公钥摘要并进行 RSA-3072/PSS 验证。初装 base 是本次模型的信任起点。每次重建使用临时测试私钥，完成后删除。清单区分完整签名文件和 IDF 未签载荷的 SHA-256。每份未签载荷必须与原生未签 bin 逐字节一致。可复现构建要求 SDK、工具、配置和所有嵌入数据相同。RSA-PSS 使用随机盐，且每轮测试更换身份。ready 和 base 的载荷还分别嵌入已签候选，重新签名会改变上层的输入。请按本轮公钥、签名工件及证据验收。模型无硬件 Secure Boot 信任根、产线 eFuse 或防回滚计数器，签名通过与产品对操作方/版本的授权分别验收。

当前复测选择 Espressif QEMU 9.2.2 esp_develop_9.2.2_20260417。OTA 测试固件限制为 CPU0，QEMU 使用单线程 TCG，避免双核模型的 Flash IPC 时间波动和模拟器异常退出。双核任务回收由 [运行时示例](../esp-runtime/README.md) 独立验证。工程在 IDF 中使用软件 SHA-256，原生签名验证逻辑持续开启。共享 SHA/GDMA 加速器及其时序不在这个模型证据的范围内。需按确切 ESP32-S3 模组与板修订复测实物 Flash 表、重启原因、写擦期间掉电、试启动断电、签名错误、恢复和断电后保留的状态，并验证硬件信任根、产品密钥及回滚策略，才能进入实板签收。
