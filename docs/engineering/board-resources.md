# XP-016 板修订、片上资源与申请者

工程配置用 `(board, revision)` 选中接线，用 `id` 区分同一产品内的物理实例。`contract-v1` 标识仓库中端口的接线约定。收到实物后由 BSP 负责人登记 PCB 修订、跳线、复用方式和测量记录，再增加与实物对应的修订。新版注册表索引定位各板修订，片上事实与接线由对应的 SoC、Part 和 Board 包维护。原 `resources` 命令从这些包生成旧格式视图，`--catalog` 仍可读取独立的 schema 1 文件。组合工程使用实例绑定和固件链接路径。[工程注册表](../../platform/hardware/reference-boards.json) · [仓外双 UART 组合](../../examples/hardware/dual-uart/README.md) · [三板资源计划](../../examples/board-resources.json)

| 工程板 | 芯片与时钟条件 | 业务串口资源 | 当前可检查的其他资源 |
|---|---|---|---|
| atmega328p-16mhz-ref | ATmega328P，16 MHz | USART0，PD0 RX / PD1 TX | PB5，16 位 TC1 两个比较通道 |
| nucleo-g474re | STM32G474RET6，HSI16 | USART2，PA3 RX / PA2 TX，AF7 | PA5，DMA1 通道 1/2，TIM1 比较通道 1–4 |
| esp32-s3-devkitc-1 | ESP32-S3，ESP-IDF 管理初始化 | UART1，GPIO18 RX / GPIO17 TX | 本次登记上述串口和引脚 |

器件与接线依据见 [Microchip ATmega328P](https://www.microchip.com/en-us/product/ATmega328P)、[ST RM0440](https://www.st.com/resource/en/reference_manual/rm0440-stm32g4-series-advanced-armbased-32bit-mcus-stmicroelectronics.pdf)、[ESP32-S3-DevKitC-1 指南](https://docs.espressif.com/projects/esp-idf/en/stable/esp32s3/hw-reference/esp32s3/user-guide-devkitc-1.html)。已构建固件实际选脚见 [AVR](../../examples/hardware/avr-link/README.md)、[G474](../../examples/hardware/g474-link/README.md)、[S3](../../examples/native/esp32s3/idf/README.md)。

## 从计划生成分配报告

在仓库根目录执行。最后一条命令把分配报告及其摘要写入三板工程包。

```sh
python3 engineering/scripts/resources.py --plan examples/board-resources.json
python3 -m unittest discover -s tests -p test_resources.py
python3 engineering/history/product.py --manifest examples/product-three-node.json \
  --resource-plan examples/board-resources.json --out build/product/allocated.zip
```

申请 `route.link` 会一次占用该板的 UART 与两个 GPIO。GPIO、UART 和 DMA 通道独占。申请整个 `timer.TIM1` 会独占计数器；单独申请 `timer.TIM1.CH1` 时须提供正整数 `frequency_hz`，同一计数器的其他通道仅能使用相同基频。失败信息带板实例、资源及冲突申请者。GPIO 路由及计数器冲突在同一板实例内判断。资源表对未登记的资源返回错误。

工程包核对每个实例的标识、板和修订，成功后归档计划与注册表各自的 SHA-256 以及展开后的分配。失败保留上次成功包。验收范围包括显式通道占用和基频一致性。DMA 请求复用映射、计数器模式、时钟可实现的误差、IRQ 优先级、电气连接和实际板修订在对应硬件试验中分别核对。
