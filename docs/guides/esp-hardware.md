# 选择 ESP 参考板与核对资源

先核对 PCB 修订、模组丝印、Flash 与 PSRAM，再选 Target。同名板可能有多种装配。表中容量单位为 MiB，UART 列是 XPlat 在插针上选用的 UART1 TX/RX GPIO 编号。接线前还需确认对端电平和供电方式。板卡名称链接到乐鑫对应修订的引脚表，模组及芯片名称链接到器件数据手册。

| Target | 参考 PCB | 模组或直接装配 | Part | Flash / PSRAM | UART1 |
|---|---|---|---|---|---|
| `esp32-idf` | [ESP32-DevKitC V4][b32] | [WROOM-32E-N4][m32] | [ESP32-D0WD-V3][s32] | 4 / 0 | 17 / 16 |
| `esp32s3-idf55` | [ESP32-S3-DevKitC-1 v1.1][bs3] | [S3-WROOM-1-N8R8][ms3] | [ESP32-S3R8][ss3] | 8 / 8，八线 | 17 / 18 |
| `esp32c3-idf` | [ESP32-C3-DevKitM-1 V1][bc3] | [C3-MINI-1-N4][mc3] | [ESP32-C3FH4][sc3] | 4 / 0 | 10 / 3 |
| `esp32c6-idf` | [ESP32-C6-DevKitC-1 v1.1][bc6] | [C6-WROOM-1-N8][mc6] | [ESP32-C6][sc6] | 8 / 0 | 18 / 19 |
| `esp32s2-idf` | [ESP32-S2-Saola-1 v1.2][bs2] | [S2-WROVER][ms2] | [ESP32-S2][ss2] | 4 / 2，四线 | 15 / 16 |
| `esp32c2-idf` | [ESP8684-DevKitM-1 v1.1][bc2] | [ESP8684-MINI-1-H4X][mc2] | [ESP8684H4X][sc2] | 4 / 0 | 10 / 18 |
| `esp32h2-idf` | [ESP32-H2-DevKitM-1 v1.3][bh2] | [H2-MINI-1-H4S][mh2] | [ESP32-H2FH4S][sh2] | 4 / 0 | 10 / 11 |
| `esp32c5-idf` | [ESP32-C5-DevKitC-1 v1.2][bc5] | [C5-WROOM-1-N8R8][mc5] | [ESP32-C5HR8][sc5] | 8 / 8，四线 | 23 / 24 |
| `esp32p4-idf` | [ESP32-P4-Function-EV-Board v1.4][bp4] | [PCB 直接装配][p4sch] | [ESP32-P4 rev 1.x][sp4] | 16 / 32，十六线 | 21 / 22 |

## 核对修订和装配

- S3 的 [v1.1 指南引用][s3inc]和 [2026-10-14 订购表第 25–29 行][s3sku]一起证明 N8R8 装配。乐鑫于 2026-10-31 [更新表格][s3later]，当前销售选项已经变化。老工程的 `esp32s3-idf` 仍使用 5.4.2 和 `contract-v1` 的受限引脚集，不推断其存储容量。
- C3 选 v0.4 的 N4，原板已停产，模组列为 NRND。N4X 使用不同芯片修订。S2 选已停产的 WROVER v1.0。S2 指南 J3 表重复编号，依据[同版引脚图][s2pins]取 J3.15、16、17 对应 GPIO34、33、26。GPIO26 连接 PSRAM。
- C2 的 H4X 装配采用 26 MHz 晶振和 v2.0 芯片。C5 的 [N8R8 订购项][c5sku]采用 HR8 和 48 MHz 晶振，适用 v1.2 指南 PW-2025-04-0446 起的插针定义。H2 的 v1.3 电路适用于 PW-2024-02-0362 起的板卡，选 4 MiB 集成 Flash。
- P4 指南确认 16 MiB Flash，PSRAM 只注明最高 32 MiB。本包**假定选用 32 MiB 的 pre-v3 装配**，SDK 选择 `ESP32P4_SELECTS_REV_LESS_V3` 并设最低修订 1.0。PCB 版本不能证明硅修订或 PSRAM 实装容量。使用前按芯片标记及物料清单确认，其他容量另建板包。P4X v3.x 需要单独的芯片与工具参数。
- 表中都是参考配置。公开资料、静态解析和编译均无法证明手中实物的焊接状态、射频、存储训练、总线速率、外接晶振或外设功能。物理验收须另有对应设备的授权与记录。

## 在本地核对

在源码根目录执行。第一条只解析工程。第二条使用已安装并检出的 [ESP-IDF v5.5.6][idf] 和本机 C17 编译器检查九套声明。旧版 S3 不在第二条命令的范围内。

```sh
python3 xplat.py resolve --project examples/getting-started/project.json --target esp32s3-idf55
python3 engineering/quality/check_esp_hardware.py --idf "$IDF_PATH"
PYTHONPATH=host/src python3 -m unittest tests.device.test_esp_hardware tests.device.test_matrix tests.device.test_esp_onboard tests.device.test_idf_console
```

核对器读取 [SUPPORTED_TARGETS][targets]，检查 SDK 提交及相关已跟踪文件，再用真实头文件编译静态断言。范围涵盖核心数量、FPU、外设能力、GPIO 有效掩码和输出掩码、USB 差分对、UART/SPI 固定功能、中断源、计时器和 DMA 容量，以及 P4 RMII 与 SDMMC 的固定引脚。引脚排针与模组容量另据上表人工核对。

[目标编译选项][march]把 ESP32、S2、S3 交给 Xtensa 工具链。C2/C3 使用 RV32IMC，C5/C6/H2 使用 RV32IMAC，P4 使用 RV32IMAFC。RISC-V 前两组使用 ilp32，P4 使用 ilp32f 和 pre-v3 的 xesppie 扩展。实际编译器、扩展和版本以 SDK 与执行记录为准。八块模组板继承 `module.clocks.xtal`，P4 直接装配芯片，晶振由板卡声明。旧板描述可保留与模组相同的显式频率。解析后的 `hardware.clocks.xtal` 另对照 SDK 的 `CONFIG_XTAL_FREQ` 校验。C5 使用自动探测，启用 `CONFIG_XTAL_FREQ_AUTO` 时的 0 代表上电判定，软件无法证明实物频率。板级 APB 取常规运行频率，动态电源管理期间的瞬时频率由 SDK 控制。

`abi.cores` 只计算应用处理器。ESP32、S3 和 P4 为双核，其他六款为单核。低功耗辅助处理器按 SDK 的 `soc_caps.h` 单独声明，组件可以通过 `abi` 限定所需能力。

| 能力 | 支持的 SoC | SDK 定义 |
| --- | --- | --- |
| `ulp_fsm` | ESP32、S2、S3 | `SOC_ULP_FSM_SUPPORTED` |
| `riscv_coproc` | S2、S3 | `SOC_RISCV_COPROC_SUPPORTED` |
| `lp_core` | C5、C6、P4 | `SOC_LP_CORE_SUPPORTED` |

这些能力描述芯片支持的模式。S2 和 S3 的 ULP FSM 与 ULP RISC-V 共用低功耗资源，应用仍须选择工作模式并提供相应程序。P4 开发板另接的 C6 需要独立固件，板描述将其 SDIO 和使能线固定保留给 `c6`。

## 分配设备与检查冲突

从解析结果的 `hardware.board.routes` 选路由，在产品 `hardware.devices` 申请实例，在 `hardware.bindings` 把组件端口指向实例。九块板都提供 `uart1`、`gpio1`、`gpio2`、`i2c0`、`spi2`、`pwm0`。候选路由可能复用相同引脚。例如 C3 的 `uart1` 与 `spi2` 均使用 GPIO10，不能同时启用。ESP32 的 GPIO34 只允许输入。完整消费方式见[仓外测试][consumer]。

- 查看 `device_bindings.instances` 和 `generated/xp_devices.c` 核实物理选择器及生成常量。查看 `resource_assignments` 确认引脚、外设、IRQ、时钟与计时器的持有者。UART、SPI、I²C 实例自动占用对应 IRQ。PWM 将低速 LEDC 通道和同号计时器整组交给一个实例，分频交由 SDK。
- `console` 在九个参考目标上占用 UART0 与直连 TX/RX。SDK 的实际 `sdkconfig` 必须匹配。自定义 TX/RX 的 -1 按 IDF 的 UART0 直连引脚解析。USB 串行/JTAG 副控制台启用时，须在板上用 `reserved.usb` 预留差分对。其他板载外设或模组内部占用的引脚无法借给 USB。旧板上按未引出处理的专用线路仍可使用。
- `storage.flash_bytes` 和 `storage.psram_bytes` 使用字节。安装 PSRAM 时声明 `psram_mode`。例如 S3 N8R8 开启外部 RAM 必须同时设置 `CONFIG_SPIRAM=y` 与 `CONFIG_SPIRAM_MODE_OCT=y`。密度自动探测无法纠正总线宽度。
- P4 的 `ethernet` 连接 IP101GRI，RMII 数据和 50 MHz 参考时钟输入使用 IO MUX，MDC、MDIO、复位使用矩阵。板上 `audio` 连接 I²S0，`sdcard` 使用 SDMMC slot 0 四位线路。即使没选驱动，专用线路仍由板卡持有。无线需要外置 ESP32-C6-MINI-1、SDIO 与配套固件。P4 自身没有无线电，H2 没有 Wi-Fi。
- SDK 动态池只能登记容量请求，例如 `{"resource":"dma.DW_GDMA","requires":{"units":2}}`。P4 的 DW-GDMA 按通道计，AHB/AXI GDMA 按收发对计。S3 的 RMT TX/RX 按硬件通道计，PCNT 按单元计。累计超过容量会拒绝解析。驱动仍需处理运行时竞争、通道限制和初始化失败。

## 增加仓外板

1. 复制最接近的 [板描述][board]和 [Target][target]到项目。给二者填写相同的新板名及修订，另给 Target 唯一的 `id`。将 Target 的 `hardware` 指向本地板描述，将 `files.board_defaults` 指向本地配置文件。若产品同时指定 `hardware.board`，两处引用必须指向同一份文件。
2. 用 `@xplat/platform/hardware/modules/esp32-s3-wroom-1-n8r8.json` 这样的引用复用已核定模组。按原理图填写 `connectors`、`reserved`、`console` 和 `routes`。如果仅在原修订上增加信号组合，可在产品 `hardware.extensions` 引用 `board-extension`。矩阵板扩展只允许增添路由。
3. 在项目设置 `"target_manifests":["target.json"]`，将 `target` 改为新 ID，执行 `xplat resolve --project project.json`。核对 `inputs` 中的板、Target、模组和配置摘要。修改一条路线后重新解析，检查摘要和生成绑定都已更新。[可执行示例][consumer]还演示了改用被 PSRAM 占用的引脚时如何拒绝。

## 选择仓外设备驱动

把本地驱动的 Provider 清单加入产品 `manifests`。以 UART 为例，Provider 在 `provides` 声明 `"device.idf-uart": 1`，在 `device_bindings` 为 `device.idf-uart@1` 给出头文件、类型、初始化函数与选择器、收发引脚、波特率的字段顺序。若有多个可用驱动，在产品 `providers` 指定 `"device.idf-uart": "station.driver"`。清单参考[默认 UART 驱动][io]，[仓外用例][consumer]覆盖驱动切换和缺少静态绑定时的诊断。

产品只改 `board.routes` 即可重新布线。重新配置前用 `xplat configure --locked` 验证旧锁能识别板文件变化。再执行 `xplat configure` 和 `xplat build --locked`，对照锁文件、生成绑定、ELF 中的实例值和固件摘要。模拟器可检查驱动调用和实例内容，实际引脚电平、信号完整性与外设响应需要实物验证。

[io]: ../../platform/providers/native/esp-idf/io/provider.json
[board]: ../../platform/hardware/boards/esp32-s3-devkitc-1/v1.1.json
[target]: ../../platform/targets/esp32s3-idf55.json
[consumer]: ../../tests/device/test_esp_hardware.py
[idf]: https://github.com/espressif/esp-idf/tree/880a203ae603d08a94d06aa01e0d6761958e5e9e
[targets]: https://github.com/espressif/esp-idf/blob/880a203ae603d08a94d06aa01e0d6761958e5e9e/tools/idf_py_actions/constants.py
[march]: https://github.com/espressif/esp-idf/blob/880a203ae603d08a94d06aa01e0d6761958e5e9e/components/soc/project_include.cmake
[s3inc]: https://github.com/espressif/esp-dev-kits/blob/927ed7ee662606f8bcbc340998b3579629aa10d0/docs/en/esp32-s3-devkitc-1/user_guide_v1.1.rst#L116
[s3sku]: https://github.com/espressif/esp-dev-kits/blob/927ed7ee662606f8bcbc340998b3579629aa10d0/docs/en/esp32-s3-devkitc-1/ordering-info.inc#L25-L29
[s3later]: https://github.com/espressif/esp-dev-kits/commit/8ff567a11df25bed342d91ee0be25fd8dd71168c
[s2pins]: https://github.com/espressif/esp-dev-kits/blob/d9298299d2b666eea5f289dc397ee132b81fa8be/docs/_static/esp32-s2-saola-1/esp32-s2_saola1-pinout.jpg
[c5sku]: https://github.com/espressif/esp-dev-kits/blob/d9298299d2b666eea5f289dc397ee132b81fa8be/docs/en/esp32-c5-devkitc-1/ordering-info.inc
[p4sch]: https://dl.espressif.com/dl/schematics/esp32-p4-function-ev-board-v1.4-schematics.pdf
[sp4]: https://docs.espressif.com/projects/esp-chip-errata/en/latest/esp32p4/01-chip-identification/index.html
[b32]: https://github.com/espressif/esp-dev-kits/blob/d9298299d2b666eea5f289dc397ee132b81fa8be/docs/en/esp32-devkitc/user_guide.rst
[m32]: https://www.espressif.com/sites/default/files/documentation/esp32-wroom-32e_esp32-wroom-32ue_datasheet_en.pdf
[s32]: https://www.espressif.com/sites/default/files/documentation/esp32_datasheet_en.pdf
[bs3]: https://github.com/espressif/esp-dev-kits/blob/d9298299d2b666eea5f289dc397ee132b81fa8be/docs/en/esp32-s3-devkitc-1/user_guide_v1.1.rst
[ms3]: https://www.espressif.com/sites/default/files/documentation/esp32-s3-wroom-1_wroom-1u_datasheet_en.pdf
[ss3]: https://www.espressif.com/sites/default/files/documentation/esp32-s3_datasheet_en.pdf
[bc3]: https://github.com/espressif/esp-dev-kits/blob/d9298299d2b666eea5f289dc397ee132b81fa8be/docs/en/esp32-c3-devkitm-1/user_guide.rst
[mc3]: https://www.espressif.com/sites/default/files/documentation/esp32-c3-mini-1_datasheet_en.pdf
[sc3]: https://www.espressif.com/sites/default/files/documentation/esp32-c3_datasheet_en.pdf
[bc6]: https://github.com/espressif/esp-dev-kits/blob/d9298299d2b666eea5f289dc397ee132b81fa8be/docs/en/esp32-c6-devkitc-1/user_guide_v1.1.rst
[mc6]: https://www.espressif.com/sites/default/files/documentation/esp32-c6-wroom-1_wroom-1u_datasheet_en.pdf
[sc6]: https://www.espressif.com/sites/default/files/documentation/esp32-c6_datasheet_en.pdf
[bs2]: https://github.com/espressif/esp-dev-kits/blob/d9298299d2b666eea5f289dc397ee132b81fa8be/docs/en/esp32-s2-saola-1/user_guide_v1.2.rst
[ms2]: https://www.espressif.com/sites/default/files/documentation/esp32-s2-wrover_esp32-s2-wrover-i_datasheet_en.pdf
[ss2]: https://www.espressif.com/sites/default/files/documentation/esp32-s2_datasheet_en.pdf
[bc2]: https://github.com/espressif/esp-dev-kits/blob/d9298299d2b666eea5f289dc397ee132b81fa8be/docs/en/esp8684-devkitm-1/user_guide.rst
[mc2]: https://www.espressif.com/sites/default/files/documentation/esp8684-mini-1_mini-1u_datasheet_en.pdf
[sc2]: https://www.espressif.com/sites/default/files/documentation/esp8684_datasheet_en.pdf
[bh2]: https://github.com/espressif/esp-dev-kits/blob/d9298299d2b666eea5f289dc397ee132b81fa8be/docs/en/esp32-h2-devkitm-1/user_guide.rst
[mh2]: https://www.espressif.com/sites/default/files/documentation/esp32-h2-mini-1_mini-1u_datasheet_en.pdf
[sh2]: https://www.espressif.com/sites/default/files/documentation/esp32-h2_datasheet_en.pdf
[bc5]: https://github.com/espressif/esp-dev-kits/blob/d9298299d2b666eea5f289dc397ee132b81fa8be/docs/en/esp32-c5-devkitc-1/user_guide.rst
[mc5]: https://www.espressif.com/sites/default/files/documentation/esp32-c5-wroom-1_wroom-1u_datasheet_en.pdf
[sc5]: https://www.espressif.com/sites/default/files/documentation/esp32-c5_datasheet_en.pdf
[bp4]: https://github.com/espressif/esp-dev-kits/blob/d9298299d2b666eea5f289dc397ee132b81fa8be/docs/en/esp32-p4-function-ev-board/user_guide_v1.4.rst
