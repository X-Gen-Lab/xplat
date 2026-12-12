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

工程与网关共用 [ESP-IDF OTA Provider](../../../platform/providers/native/esp-idf/ota/include/xp_idf_ota.h)。升级任务独占一个零初始化上下文和非活动槽，禁止并发更新或复制、移动活动上下文。第二个上下文在先前传输尚未取消或激活时也不能擦除候选。每次调用都在任务中同步执行，耗时取决于原生擦写和校验。分块之间可调用 `xp_idf_ota_cancel`，任一阶段失败后都应在丢弃上下文前调用取消。若原生释放失败，保留上下文和所有权，只允许重试取消。IDF v5.4.2 和 v5.5.6 在分区擦除之前就可能分配有效句柄，Provider 在准备失败时也要回收这个句柄。操作方、版本和下载授权由产品校验，传入受信清单给出的完整文件长度和 SHA-256。

1. 初装的 base 从 ota_0 运行。先验证取消部分传输、截断校验、坏首字节引发的原生写入拒绝、错误摘要和未校验激活均不会切槽。完整签名镜像的摘要失败后，先写入第二个临时工程身份签署的同一份未签载荷，提供该完整文件的正确 SHA-256，再试写移除末尾 RSA 签名扇区的镜像。这两次原生验证都必须返回 `ESP_ERR_OTA_VALIDATE_FAILED`。坏首字节测试覆盖 `esp_ota_write` 的实际错误返回，Flash 控制器故障仍需专用工位验证。
2. `xp_idf_ota_prepare` 选择下一槽，拒绝待确认的试运行、错误的运行槽状态和冲突的启动选择，并调用 `esp_ota_begin` 擦除整个非活动槽。若仅擦除新文件覆盖的范围，上次写入的签名扇区可能残留并改变短镜像的验证结果。按 4096 字节 RAM 块调用 `xp_idf_ota_write`。末块可更短。任何超出授权长度的写入都会终止本次传输。IDF 查询状态返回 NOT_FOUND 也可能来自元数据读取失败。仅首次 ota_0 且完整 otadata 可读并保持擦除态时接受无状态启动。
3. `xp_idf_ota_verify` 要求长度完整，先执行 `esp_ota_end` 的原生签名和镜像验证，再从 Flash 逐块回读整个文件校验 SHA-256。`xp_idf_ota_activate` 复核启动槽与摘要，调用 `esp_ota_set_boot_partition`。激活后重复激活或再发起传输均应失败。应用主动重启，Bootloader 让 ota_1 进入 pending 验证状态。
4. ready 核对自身槽和原生镜像描述符，验证确认前不能更新，调用 `xp_idf_ota_resolve_trial(true)` 确认，重复确认应保持有效。随后写入另一份有效签名的 reject。reject 在等待窗口后通过 `xp_idf_ota_resolve_trial(false)` 请求原生回滚，确认有可回退版本后，IDF 将 ota_0 标为 INVALID 并重启。产品应传入实际硬件和服务健康检查结果。
5. 检查器逐字节核对两个持久槽位、两份 otadata 的 CRC 和状态、最后 64 KiB 预留区，再以全新 QEMU 进程从相同 Flash 冷启动。第二轮从相同初装字节重跑，在 reject 进入 PENDING_VERIFY 后提前结束进程并证实在盘状态。新进程重新启动后，须由原生 Bootloader 将 ota_0 标为 ABORTED，重新进入已确认的 ota_1。检查器不改写 otadata。

## 构建和复测

在对应的 ESP-IDF v5.4.2 或 v5.5.6 Python 环境中准备 Xtensa 工具链，设置 IDF_PATH 并运行 export.sh。构建还需要 OpenSSL。下面的命令在本目录执行，输出目录要求为空。ESP-IDF 原生工具输出 bin、Bootloader、分区表和 flasher_args.json；构建脚本只整理这些文件，QEMU 探针使用临时原始 Flash 文件。真实 ESP32-S3 的现存分区与本工程样机可能不同。

```sh
python build.py /tmp/s3-ota-build
python check.py /tmp/s3-ota-build --qemu /path/to/qemu-system-xtensa --records /tmp/s3-ota-uart
```

本版 `build.py` 仅接受两条固定提交。构建和检查都在对应 SDK 的 Python 环境下调用 espsecure，验证三个正常镜像和另一签名身份的候选。检查器核对当前源文件、嵌套镜像、实际载荷、签名和工件摘要，在模型运行后复核输入。记录包含 manifest、QEMU 及 ROM、检查器、四次持久 Flash 和四次原始 UART0 捕获的摘要。QEMU 可执行文件默认使用同一安装目录下的 `share/qemu/esp32s3_rev0_rom.bin`，自定义布局通过 `--rom` 指定。历史工程 ZIP 须使用该 ZIP 自带的源文件和配套清单，不能混用不同版本的清单字段。

```sh
sha256sum -c SHA256SUMS
python3 source/check.py images --qemu /path/to/qemu-system-xtensa
python -m espsecure verify_signature --version 2 --keyfile images/engineering-public.pem images/ready.bin
```

## 身份、边界与实板交接

设备使用 `CONFIG_SECURE_SIGNED_ON_UPDATE_NO_SECURE_BOOT`，IDF 从当前运行应用的签名块取得可信工程公钥摘要并进行 RSA-3072/PSS 验证。初装 base 是本次模型的信任起点。每次重建使用临时测试私钥，完成后删除。清单区分完整签名文件和 IDF 未签载荷的 SHA-256。每份未签载荷必须与原生未签 bin 逐字节一致。可复现构建要求 SDK、工具、配置和所有嵌入数据相同。RSA-PSS 使用随机盐，且每轮测试更换身份。ready 和 base 的载荷还分别嵌入已签候选，重新签名会改变上层的输入。请按本轮公钥、签名工件及证据验收。模型无硬件 Secure Boot 信任根、产线 eFuse 或防回滚计数器，签名通过与产品对操作方/版本的授权分别验收。

当前复测选择 Espressif QEMU 9.2.2 esp_develop_9.2.2_20260417。OTA 测试固件限制为 CPU0，QEMU 使用单线程 TCG，避免双核模型的 Flash IPC 时间波动和模拟器异常退出。双核任务回收由 [运行时示例](../esp-runtime/README.md) 独立验证。工程在 IDF 中使用软件 SHA-256，原生签名验证逻辑持续开启。共享 SHA/GDMA 加速器及其时序不在这个模型证据的范围内。需按确切 ESP32-S3 模组与板修订复测实物 Flash 表、重启原因、写擦期间掉电、试启动断电、签名错误、恢复和断电后保留的状态，并验证硬件信任根、产品密钥及回滚策略，才能进入实板签收。


## 受控故障

在仓库根目录运行 `python3 -m unittest tests.device.test_idf_faults.IDFProviderFaults.test_native_flash_abort_and_rollback_failures`，强制触发申请内存、擦除、释放、写入、回读、切槽、确认和回滚失败。还会模拟校验后镜像变化、元数据损坏、复制上下文和失败后的重试。该测试用受控替身检查软件状态转换。签名、摘要算法和持久化行为由上述原生 SDK 与模型另行验证。
