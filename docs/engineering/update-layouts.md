# XP-019 首版工程分区和启动边界

robot 参考产品使用修订 `update-contract-v1`。历史 sample-0.1 使用 `contract-v1` 和不同的链接地址及 IDF 分区。现场转换需要经过授权工位核对板身份、Flash 几何、保护位、镜像身份及可用恢复通路。[机器布局](../../platform/hardware/update-layouts.json) · [初始工程范围](new-product-baseline.md)

| G474 区域 | 起始地址 | 大小 | 用途 |
|---|---:|---:|---|
| boot | 0x08000000 | 64 KiB | 独立 Boot，进入固定 App 或保留在恢复入口 |
| app | 0x08010000 | 208 KiB | UFI1 封套起点，预留 512 B 后放置应用向量表 |
| staging | 0x08044000 | 208 KiB | 下载、完整验证和中断后继续复制所需的原件 |
| meta-a / meta-b | 0x08078000 / 0x08078800 | 各 2 KiB | 分处两个擦除页，切换记录前保留上一次有效记录 |
| reserve | 0x08079000 | 28 KiB | 保留；新用途需变更 ABI |

G474RET6 工程假设为 512 KiB、双 Bank 模式、2 KiB 擦除页、64 位编程粒度。两 Bank 的页号和边界分别计算。取得第一块板后读取 DBANK 和器件信息，复核其 Flash 编程、读回及复位行为。签名元数据和载荷进入同一暂存槽时，以完整封套长度判断容量。UFI1 使用 512 B 封套，采用 P-256 / SHA-256，最大应用载荷为 212480 B。生成应用时向量和链接原点为 0x08010200。Boot 移交前除签名外还需校验初始 SP、Thumb 入口和映像边界。[ST RM0440](https://www.st.com/resource/en/reference_manual/rm0440-stm32g4-series-advanced-armbased-32bit-mcus-stmicroelectronics.pdf)

| ESP32-S3 区域 | 起始偏移 | 大小 |
|---|---:|---:|
| IDF Bootloader / 分区表 | 0x0 / 0x8000 | 32 KiB / 4 KiB |
| nvs / otadata | 0x9000 / 0xe000 | 20 KiB / 8 KiB |
| ota_0 / ota_1 | 0x10000 / 0x100000 | 各 960 KiB |
| 保留区 | 0x1f0000 | 64 KiB |

S3 工程使用 2 MiB 逻辑容量，分区表由 ESP-IDF 5.4.2 生成。分区按 4 KiB 扇区检查，App 偏移按 64 KiB 对齐。表中的 `program_bytes=1` 代表本工程使用的原生未加密 OTA API 可接收单字节长度的数据块。底层写入、对齐、缓冲与选择启动分区由 IDF 管理。在绑定产品安全策略前须确认模组、Flash encryption、签名尾部占用和原生安全版本配置。[ESP-IDF OTA](https://docs.espressif.com/projects/esp-idf/en/v5.4.2/esp32s3/api-reference/system/ota.html) · [原生分区表](https://docs.espressif.com/projects/esp-idf/en/v5.4.2/esp32s3/api-guides/partition-tables.html)

| 复位时点 | G474 暂存与复制 | ESP32-S3 原生 |
|---|---|---|
| 下载或验证中 | 旧 App 完整时继续原确认版本；候选未获准前禁止擦 App | 原启动分区继续有效 |
| 切换或安装中 | 接受并记录完整候选后才开始复制；允许从完整暂存重新复制和复验。App 已被擦除时，旧 App 无完整副本 | 向非运行槽写入，成功完成验证后由 IDF 提交启动槽 |
| 首次启动或测试未确认 | 首次试运行前持久记录试运行。复位仍未确认时进入可授权恢复，按照可用完整映像选择下一步 | 配置原生 rollback 后，由 IDF 处理 NEW、PENDING_VERIFY、VALID、INVALID/ABORTED |
| 确认与下限 | App 自检通过才申请确认；已确认记录提交后推进工程版本门限。回退和救援也需通过授权策略 | 自检通过才确认新槽。原生 anti-rollback 和 eFuse 的不可逆操作须在产品信任配置确定后独立验证 |

AVR 的首版恢复责任在外部 ISP 工位。需要核实目标签名和时钟条件、保存适用 Fuse 设置、用具备读回验证的流程重装许可固件。实际工装时延与断电恢复由 XP-022 验收。

## 重放分区验证

```sh
python3 engineering/governance/update_layouts.py
python3 -m unittest discover -s tests -t . -p test_update_layouts.py
python3 engineering/governance/update_layouts.py --profile s3-idf-ota-v1 --idf-csv > partitions.csv
python3 "$IDF_PATH/components/partition_table/gen_esp32part.py" --flash-size 2MB partitions.csv partitions.bin
python3 "$IDF_PATH/components/partition_table/gen_esp32part.py" partitions.bin decoded.csv
python3 engineering/governance/update_layouts.py --profile s3-idf-ota-v1 --verify-idf decoded.csv
```

原始 payload 文件可用 `--image FILE --envelope-bytes N` 检查封装容量。已带签名和元数据的完整文件传 `--image FILE` 即可。该命令核对容量。签名验证、试运行转移和掉电后的启动选择由各目标独立验证。
