# ESP32-S3 双总线与计时工位

`esp32s3-idf55` 使用 ESP-IDF v5.5.6，目标板为 ESP32-S3-DevKitC-1 v1.1。项目描述九个逻辑设备，Resolver 按板级路由检查独占引脚、控制器、IRQ、LEDC 定时器和动态通道容量，再生成 `xp_devices.h/.c`。业务代码只引用生成的端口。工位独占设备，初始化、使用和释放均由默认固定在 CPU0 的主任务串行执行。

从仓库根目录，在已配置的 SDK 环境运行以下检查。构建和解析可离线进行。实物测量另需得到授权的隔离工位，QEMU 无法提供这一组传感器与脉冲的验收证据。

```sh
python xplat.py resolve --project examples/native/esp-devices/project.json
python xplat.py build --project examples/native/esp-devices/project.json
python -m unittest tests.device.test_idf_instances
```

| 逻辑设备 | 工位连接 | 观测与时间限制 |
| --- | --- | --- |
| uplink / downlink | GPIO17 接 16，GPIO15 接 18，UART0 保留控制台 | 115200 8N1，互发 0xa5 / 0x5a，单向限 100 ms |
| test-output / test-input | GPIO1 接 2，二者之间只接一根短线 | 先输出高低电平并读回，释放后用于 ADC、脉冲和自测 |
| left-imu / right-imu | 两个 MPU-6050，AD0 接地，各总线独立接 3.3 V 上拉，SDA/SCL 为 4/5 和 6/7 | 100 / 400 kHz，7 位地址 0x68，寄存器 0x75 应返回 0x68，限 100 ms |
| front-accel / back-accel | 两个 LIS3DH，MOSI/MISO/SCLK/CS 为 11/13/12/10 和 8/9/14/21 | 模式 0，1 / 2 MHz，读 0x0f 应返回 0x33，限 100 ms |
| activity | GPIO47 接高阻示波器 | 1 kHz，8 位占空比从 128 变为 0，边沿和频率须在工位测量 |

全程使用 3.3 V 逻辑，共地，在断电时接线。第二阶段 TWAI 在这根短线上做 500 kbit/s 控制器自测，禁止连接有源总线或外部驱动源。它不能验证 CAN 收发器及仲裁网络。

## 资源、超时与故障

1. `xp_devices_init` 由每个实例的地址标识所有者。生命周期依次为 UNINITIALIZED、INITIALIZING、READY、ACTIVE、STOPPING、RELEASED。重复初始化失败，当前实例初始化失败时立即补偿。调用方在成功和失败路径都调用 `xp_idf_io_release_all`，按逆序释放先前设备。释放失败时保留所有权，处理未完成事务再重试，只有完整释放后才能重新初始化。工位重复两轮，并检查释放后的写操作返回 RT_FAULT。
2. UART 按字节试读写，未就绪返回 RT_WAIT，接受写入只表示已入 FIFO。停止时等待发送完成至多 100 ms。I²C 采用同步主机传输，支持写、读、重复 START 读。SPI 使用中断、单笔 1–4 字节队列和驱动内联数据，无 DMA。SPI 超时后用 `xp_idf_spi_finish` 回收结果，或在停止时非阻塞丢弃完成的结果。调用方缓冲区只借用到返回为止。GPIO、LEDC 为短同步调用，LEDC 每通道独占同编号低速定时器。所有调用在任务中进行，各实例串行，停止前先终止并回收业务工作任务。原生同步操作只在调用边界接受取消。
3. 第一阶段完全释放后，`esp-idf.instrument` 独占原引脚对，读取运行分区的 IDF 摘要和复位原因，持有禁止轻睡的 PM 锁，订阅任务看门狗，启动 1 MHz GPTimer。在输出低电平时对输入作一次 ADC1 原始采样，再用 RMT 发三周期脉冲。PCNT 计上升沿，MCPWM 捕获时间戳，要求三个边沿且平均周期 990–1010 µs。最后核对 TWAI 自发自收数据。SDK 动态分配 GPTimer、RMT TX 和 PCNT 单元，ADC、TWAI 和 MCPWM 捕获组独占。每次显式外设等待限 100 ms，实际调度受 tick 影响。静态队列只接收 ISR 拷贝的整数，所有异步载荷持续存在至完成。清理失败后工位拒绝重用，须复位并检查驱动故障。
4. 记录控制台中的 `XPLAT PASS dual buses`、复位原因、ADC 原码、计数、时间间隔、回显值和运行分区摘要，另存逻辑分析仪波形。缺线、缺传感器和错误 ID 均不得输出通过标记。对每条链路分别断开后重启并复测，核对失败报告和恢复。
