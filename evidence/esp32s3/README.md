# ESP32-S3 原生构建与仿真证据

开发工程使用 ESP-IDF v5.4.2（提交 f5c3654a1c2d2a01f7f67def7a0dc48e691f63c0）、xtensa-esp-elf-gcc 14.2.0（crosstool-NG esp-14.2.0_20241119）。工具链下载文件已按该版本 tools/tools.json 校验 SHA-256。ESP-IDF 提供启动与 FreeRTOS。目标为 ESP32-S3-DevKitC-1，WROOM-1 模组，工程使用 2 MB 逻辑 Flash 空间、DIO 80 MHz。

| IDF 输出 | 写入偏移 | 文件长度 |
|---|---:|---:|
| bootloader/bootloader.bin | 0x0 | 20,928 B |
| partition_table/partition-table.bin | 0x8000 | 3,072 B |
| xplat_s3_gateway.bin | 0x10000 | 206,016 B |

flasher_args.json 为原生生成的烧写设置，sdkconfig 为该次编译的完整配置。SHA256SUMS 可在本目录运行 sha256sum -c SHA256SUMS 验证文件。size.json 与压缩 map 给出链接段级数据；IDF size 报告总映像 205,868 B，写入用 .bin 含格式填充而较大。DIRAM 已用 58,055 B，其中 .text 为 45,495 B，.data 为 10,424 B，.bss 为 2,136 B。运行期栈深和高水位不在该测量内。

Espressif QEMU esp_develop_9.0.0_20240606 的 esp32s3 机型根据 flasher_args.json 复原 Flash，执行原生 Bootloader 并进入 app_main。UART1 在有限观测窗口内丢弃一个 CRC 错帧，随后返回 7e 03 61 62 63 82 ca 7e。qemu.txt 为运行输出。实板证据待硬件台架补齐。烧录和仿真复现命令见[端口说明](../../ports/esp32s3/README.md)。

依赖上游使用 ESP-IDF 发布归档和官方工具链。许可证文件为 IDF 项目的 Apache-2.0 文本，具体组件、运行库与第三方源文件还适用各自上游条款。[上游源树和许可](https://github.com/espressif/esp-idf/tree/f5c3654a1c2d2a01f7f67def7a0dc48e691f63c0)

app.spdx.json.gz 为 esp-idf-sbom 根据实际应用链接结果生成的 SPDX 2.2 包清单。该工具没有把独立目录安装的 Xtensa 工具链自动识别为包，工具链与仿真器的版本、官方文件摘要另记在 tools.json。
