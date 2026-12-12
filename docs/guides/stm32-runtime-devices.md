# STM32Cube 运行时和设备接入

## 在仓外使用

以 [串口用例](../../tests/device/serial/project.json) 为最小工程。复制该目录的三个文件到仓外，保留 `@xplat/` 引用，使用已注册对应 Cube SDK 的 XPlat 运行 `xplat build --project project.json --out-dir build`。应用只包含 [xp_serial.h](../../platform/contracts/device/serial/xp_serial.h)，调用者负责在主循环或一个任务内串行使用设备。

1. 在应用的 `component.json` 中声明 `dependencies` 里的 `contract.serial` 和 `requires` 里的 `device.serial: 1`。在项目的 `manifests` 加入契约和 Provider 清单，`providers` 将 `device.serial` 映射到 `cube.serial`。
2. 目标拥有启动、时钟、内存区和软件包版本。Provider 以 `source_sdk.modules.hal`、`source_sdk.modules.ll` 申请上游源码。Resolver 合并实际入选的模块，生成 HAL 配置。仅使用内联 LL 接口的实现可以直接包含选定 SDK 的 LL 头。
3. 使用 `hardware_claims` 申请管脚、时钟、控制器、触发和 IRQ。冲突时调整物理路由或选用其他实现。例如 PA5 不能同时作为输出和 SPI1 SCK，PB8、PB9 不能同时分配给 I2C1 与 FDCAN1。TIM3 输入捕获与电机编码器互斥。不同应用对象名不能绕过独占资源。
4. 新器件先核对 SoC 外设代际、封装引脚、板级路由、时钟和 HAL 字段。已有实现仅在这些条件匹配时复用。需要新增时在 Provider 内保存 HAL Handle、IRQ 和寄存器状态，补充真实消费工程与验证证据。

## 周期调度与时间

`execution.periodic` 的签名见 [xp_periodic.h](../../platform/contracts/execution/periodic/xp_periodic.h)。主函数开启中断后调用一次 `xp_schedule(worker, context, period_ms)`，周期为 1 至 32767 毫秒，首次回调在一个周期后。上下文由应用保有，周期函数只做有界工作，返回零。调度入口返回即为失败。启动进入部分初始化后需要复位。控制环和通信工作应有独立的故障处理。

| 目标域 | 中断与时基 | 运行约束 |
| --- | --- | --- |
| Cube bare | BSP 的 SysTick 推进 HAL 毫秒计数，`runtime.cortex-coop` 在等待时 WFI | 检查回绕和超期，工作失败即返回错误 |
| Cube freertos | `runtime.cortex-rtos` 独占 SVC、PendSV、SysTick 和计时器，1 kHz 内核 hook 推进 HAL 计数 | 仅静态分配，应用任务栈 384 个栈单元，软件定时器以任务通知唤醒工作任务 |
| Zephyr | 内核及其驱动管理调度、中断和时间 | 使用原生工程与 Zephyr 的内核接口，不能叠加 Cube 中断处理函数 |

`runtime.cube-clock` 实现已有 `time.monotonic`。在任务或主循环中调用 `rt_now_ms(NULL)`。用 `rt_elapsed` 比较小于一次 32 位回绕的时间差。裸机使用 HAL 计数，FreeRTOS 直接读取内核 tick。FreeRTOS 的 HAL 暂停不停止调度。依赖 HAL 超时的设备调用需要开中断、活动 SysTick 和未暂停的 HAL 时基，调用期间不得改时钟或暂停计时。FreeRTOS 目标在工作任务内打开这类设备。

[端口选择器](../../host/src/xplat_engine/model/freertos.py) 从固定版本 FreeRTOS-Kernel V11.1.0 中选用 GNU Thumb 端口。M0+、M3 不使用 FPU。M4F、M7 和 M33 分别检查 FPv4-SP、FPv5、FPv5-SP 与 hard 或 softfp ABI。M7 的 r0p0、r0p1 采用专用勘误端口，r1p0 至 r1p2 按上游规则复用 CM4F，未知修订拒绝。M33 使用 CM33_NTZ。当前不提供 MPU 隔离、TrustZone 双映像调度或动态堆。部署前须核对实际硅修订。

M0+ 端口用 PRIMASK。四位优先级端口的逻辑 0 至 4 留给不调用内核的高优先级中断。其他允许调用内核的中断只使用匹配的 FromISR 接口。工作超期、通知堆积、内核断言、栈溢出会使工作停止。上层监督器仅在所有健康检查完成时喂独立看门狗。故障停机后依靠已启动的外部或独立看门狗复位，功率级还需独立硬件保护。

## 设备配置和边界

接口的参数、借用期限、同步语义和错误值见各 `platform/contracts/device/<名称>/xp_<名称>.h`。打开设备时拒绝重入。关闭前完成传输或明确接受未发送数据丢失。操作失败后按契约重新同步、关闭重开或复位。下表只列有对应实现和消费者的配置。

| Provider | 已集成路径 | 配置与限制 |
| --- | --- | --- |
| cube.output | 六款 Cube 目标 | PA5 推挽，打开先置低，关闭先拉低再释放 |
| cube.serial | 六款 Cube 目标 | PA2、PA3 的 USART2，8N1，9600、57600、115200。单字节轮询返回 1、0、-1，分别表示成功、暂不可用和错误。无接收队列，轮询间隔须适应链路速率 |
| cube.spi | G474 | SPI1 PA5、PA6、PA7，1 MHz，模式 0，外部管理片选，收发缓冲不得重叠 |
| cube.i2c | G474 | I2C1 PB8、PB9，16 MHz PCLK1，标准模式，外部上拉。七位地址 0x08 至 0x77，每次交易带 STOP |
| cube.edge | G474 | PC13 下降沿，EXTI15_10 优先级 6，饱和计数，取出后清零。屏蔽期边沿可能合并 |
| cube.capture | G474 | TIM3 PB4 上升沿，1 MHz，16 位回绕，过捕获报告 -2 |
| cube.rtc | G474 | 只读已初始化的 24 小时日历。未同步、旁路影子寄存器或无效日期拒绝读取，不复位备份域 |
| cube.watchdog | G474 | IWDG 使用 LSI 除以 64。启动后只能复位退出，初始化超时也可能已经开始计数 |
| cube.power | G474 bare | 浅睡眠 WFI，维持毫秒时基。唤醒后重新检查事件，FreeRTOS 调用拒绝 |
| bxcan.can | F407 | CAN1 PB8、PB9，经典帧，500 kbit/s |
| fdcan.can | G474 | FDCAN1 PB8、PB9，经典帧和 FD，仲裁 500 kbit/s，BRS 数据段 1 Mbit/s |
| g4.staging | G474RE | 独立且无前缀的 staging 分区，非交换双 Bank，活动映像全在 Bank 1，暂存区全在 Bank 2 |
| g4.motor | G474 | 一对互补 PWM、硬件触发采样、正交编码器、独立辅助 DMA 读，分配见下节 |

CAN 两个实现共用 [xp_can.h](../../platform/contracts/device/can/xp_can.h)。控制器独占其共享复位、时钟及过滤器域。打开时拒绝已有时钟使用者。内部回环模式不接通外部引脚。发送成功仅表示入队，接收溢出返回 -2，bus-off 后先排除链路问题再关闭重开。两个实现都没有自动重发。普通模式需要匹配的收发器、终端和时钟精度。

Flash 仅从已校验的链接分区生成 `xplat_staging.h`。若当前映像是暂存区、暂存区含保护前缀或使用自定义链接脚本，不生成这个可写窗口。运行时再次检查容量、映射、VTOR 和锁状态。只接受 2048 字节页的相对擦除偏移和 8 字节对齐的双字写入，拒绝全一数据和未擦除单元。核验失败后令镜像失效，复位后才能重试。供电故障恢复、镜像认证和切换由上层负责。

## 实时控制

[G4 资源清单](../../platform/providers/device/g4-motor/provider.json) 独占 TIM1、TIM3、ADC12 公共域、DMA1 通道 1 及相关中断。每块板只绑定一条该路径。两块板可各有独立资源域。单板第二轴需要独立定时器、触发路由、采样及保护资源与相应实现。主机验证了两份控制状态的隔离，未验证单片双轴驱动。

- 16 MHz 定时器时钟下 TIM1 的周期为 800 计数，CH1 和 CH1N 对应 PA8、PB13，死区 8 计数。PB12 低有效硬件 Break。上电和初始化期间禁用主输出。
- TIM1 更新产生 TRGO，触发 ADC1 注入组采集 PA0。优先级 2 的 ISR 读取原始电流和 TIM3 PB4、PB5 的编码器计数，执行限幅、限变化率积分控制，将比较值写入预装载，下个更新周期生效。应用负责设定值、保护阈值、命令续期和诊断。没有标定、电机模型或 FOC 算法。
- 常规组按需读取 PA1。启动前配置单次半字 DMA，屏障后交给控制器，确认 TC、无传输错误且剩余计数为零后才交回 CPU。缓存区位于链接脚本的可达 `.dma`。该实现限于无数据缓存的 G4 路径。
- 连续四个合格周期、Break 释放、无锁存故障且电流低于阈值才接受驱动请求。命令租期 1 至 2000 周期。过流、失期、超出租期或 Break 触发禁能。恢复要重新积累合格样本并显式清除，再单独提交驱动请求。ADC 或 DMA 故障须关闭重建。硬件定时停滞、CPU 停机和断电的保护不能只靠软件租期。

## 软件复验

在仓库根目录运行，预先准备 Arm GNU 工具链、已注册的 G4 和 F4 Cube SDK、QEMU Arm 与 Renode。每次使用新的输出目录，保留锁和测试结果。

```sh
set -eu
out=$(mktemp -d)
PYTHONPATH=host/src python3 -m unittest tests.device.test_cube_devices tests.device.test_freertos_ports tests.host.test_staging_header tests.host.test_provider_sdk_modules
PYTHONPATH=host/src python3 tests/device/cortex/run.py
for project in tests/device/*/project.json; do
    name=$(basename "$(dirname "$project")")
    python3 xplat.py test --project "$project" --out-dir "$out/$name"
done
python3 xplat.py build --project tests/device/bxcan/f407.json --out-dir "$out/bxcan"
```

QEMU 使用通用 CPU 机器，检查五种端口的调度、通知、静态队列、信号量、互斥量、定时器和 HAL 暂停恢复。M0 机器仅覆盖 M0+ 兼容指令，M33 机器的启动状态不能证明特定 U5 安全配置。G474 Renode 用例覆盖串口、边沿和捕获生命周期、总线错误、轻睡眠与看门狗。时钟测试固件会启动看门狗，仅用于模型。模型没有可用的 ADC 校准、FDCAN INIT 确认或双 Bank 选项字，相关用例检查拒绝和回收。主机内存模型另测 Flash 擦写、复锁和回读失败。F407 回环工程检查实际编译与链接。

这些证据不包含实物 CAN 通信、RTC 保持时间、Flash 掉电、ADC 精度、PWM 时序、转速、控制稳定性或硬件安全验证。
