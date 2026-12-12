# ESP32-P4 原生采集工位

参考消费者使用 ESP32-P4-Function-EV-Board v1.4、P4 rev 1.x、ESP-IDF v5.5.6 和板载 PSRAM。它读卡状态、采集短音频、枚举 USB 设备，并把一个摄像头帧送到 MIPI DSI。串口输出只在所有观测和清理成功后生成。工位不写入 SD 数据扇区、不挂载文件系统，也不打开 USB 设备端点。

在配置好 SDK 的仓库根目录运行以下命令。编译和冲突测试只验证配置和代码。P4 采集链路需要授权实物工位，没有 QEMU 通过标记可以替代工位结果。

```sh
python xplat.py resolve --project examples/native/esp-p4-capture/project.json
python xplat.py build --project examples/native/esp-p4-capture/project.json
python -m unittest tests.device.test_idf_instances tests.device.test_idf_faults
```

受控测试运行实际工位控制器，注入 I²S 参数初始化失败、短读和停机失败、SDMMC 主机部分初始化、卡初始化失败、USB 枚举超时和异步释放。一次停机失败后，即使清理重试成功，工位仍拒绝重新初始化。该测试用替身替代图像转发，只能验证进入转发之前的状态和资源释放。CSI、ISP、DMA 与 DSI 由真实 P4 构建和链接另行核对，图像和缓存一致性需实板验证。

## 工装与证据

| 对象 | 连接和配置 | 通过条件 |
| --- | --- | --- |
| 音频 | audio 路由，板载 I²S0，以主机模式输出 MCLK、BCLK、WS。外部工装先配置板载 codec 为 16 kHz Philips I²S、16 位单声道，输入稳定测试音。DOUT 保留，工位只接收。 | 收满 256 样本，最小值小于最大值。记录音源与串口范围。 |
| 存储 | sdcard 路由，SDMMC slot 0 的四线 IO MUX，LDO4。上电前插入已知容量的测试卡。 | 卡初始化及状态命令成功，记录 CSD 推导出的字节数并与测试卡对照。 |
| USB | 连接板上的高速 Host 端口和一只已授权的测试外设。USB 库管理默认 HS PHY。 | 枚举至少一台设备，记录数量。类协议和实际速率需要单独测量。 |
| Camera | 外部已启动的两线 MIPI CSI-2 测试图源，400 Mbit/s 每线，640×480 RGB565，非纯色图案。 | 一次完整的 614400 字节 DMA 回调，无 CSI 错误，结果包含不同像素。记录输出的 CRC32。 |
| LCD | 已初始化的 DSI 接收端或协议分析仪，双线各 1 Gbit/s，1024×600 RGB565，像素时钟 48 MHz。水平后沿、同步、前沿为 120/10/120，垂直为 20/1/10。 | 复制后等两次 VSYNC。另用接收端核对左上 640×480 测试图和帧 CRC。VSYNC 只能证明控制器刷新，无法证明面板显像。 |

此工程接受预配置的音频、图源与显示端点。默认配套 RAW 摄像模组和需要厂商 DCS 上电命令的屏幕，须先提供匹配的传感器、codec 或面板配置。没有在应用里猜测模组型号或写入未知寄存器。板级资源参考 [Espressif BSP 固定版本](https://github.com/espressif/esp-bsp/tree/850ee485e9b03c32bc2a2bbc433dbfe98c132a6d/bsp/esp32_p4_function_ev_board)。

## 资源和故障路径

- Resolver 为 audio、sdcard 生成端口，绑定固定焊线、控制器和 IRQ。音频使用一对 AHB GDMA 的预算，CSI 与 DSI 各用一个 DW GDMA 通道，通道号由 SDK 分配。MIPI、ISP、USB、LDO3/4 同属一个 Provider。LDO3 给 MIPI PHY 提供 2.5 V。P4 v1 不在 CSI bridge 做颜色转换，ISP 以旁路方式接收 RGB565。
- 固定在 CPU0 的应用主任务独占所有设备，串行运行 UNINITIALIZED → INITIALIZING → READY → ACTIVE → STOPPING → RELEASED。每次启动最多采集一次。任一端口初始化失败都会清理当前端口。无论返回值如何，调用方均执行 `xp_idf_p4_release`，按实际启动逆序释放端口。清理出错保留仍被驱动使用的资源，拒绝重入直至复位。支持在完整释放后重新初始化。
- SD 命令配置 500 ms，SDK 卡初始化会进行多次命令及重试。I²S 同步读的原生超时为 250 ms。USB 事件循环以 20 ms 为步长，枚举和排空各限 2 s。摄像头排队、帧等待和每次 VSYNC 等待分别限 500 ms。调用方仅在同步操作之间取消，实际耗时还包括驱动初始化、调度及清理。
- 音频数据同步复制到任务栈。摄像头的事务描述符由 SDK 拷贝，目标为对齐的 PSRAM DMA 区，另有 SDK 的内部后备帧。ISR 只传递事件，任务停止 CSI 并同步缓存后才读图像。DSI 原生驱动将区域复制到自己的帧缓冲，再经 DW GDMA 扫描输出。未启用 DMA2D。回调存储跨越驱动生命周期，先停止和卸载中断源，最后释放内存。
- 按顺序断开卡、音源、USB 或图源，确认每次失败都没有 `XPLAT PASS capture`。检查驱动错误、清理返回码，恢复连接后重启复测。保留板卡修订、SDK 身份、生成绑定、实际图源配置、串口、协议分析仪波形和复测记录。
