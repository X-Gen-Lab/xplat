# Universal SDK 设备与流传输契约

本文使用两个可独立复制到仓外的产品说明当前设备端边界。第一个产品用 ATmega328P 的 PB1 和 PB5 检验设备实例的装配、初始化和寄存器行为。第二个产品在三种执行环境里运行同一份四字节回显程序。

## 从已有代码迁移

| 正在使用的接口 | 本轮的接入方式 | 可观察的结果 |
| --- | --- | --- |
| G474 同步 UART 静态实例 | 保留 `device.uart@1`、其分频与误差检查、TX/RX 路由和 `xp_uart_binding` | 既有双 UART 产品继续生成原先的 C 绑定并接受原有回归 |
| 新的静态外设类型 | 外部 Provider 声明能力版本、头文件导出名、配置结构和初始化函数 | 逻辑设备成为产品 ELF 中的具名 C 对象，资源申请带有逻辑所有者 |
| 单字符 `rt_read`、`rt_write` | 可继续直接使用；固定长度记录可组合 `io.stream-transfer` | 缓冲、进度、截止时间和重试预算由调用者持有 |
| 裸机轮询、FreeRTOS 通知或 POSIX 文件描述符 | 把有界业务回调交给目标已有的 `rt_execute` | 同一业务源码按所选 Provider 链接和执行 |
| 新增普通 C 组件 | 提供 schema 2 组件清单，列出源文件、公开头、直接依赖、所需契约和 ABI | 从产品根可达的组件进入 Build IR 与链接输入 |

AVR 和 G474 FreeRTOS 执行器的固定外设及其时钟由所选 Provider 登记。静态 UART 实例对应 `device.uart@1`，执行器端口的行配置对应 `device.uart-line@1`。原有显式绑定的迁移方法与冲突判定见[执行器的硬件所有权和 UART 契约](../decisions/0008-provider-hardware-claims.md)。

设备描述的正式机器格式位于 [Composition Schema](../../platform/schemas/composition.schema.json)。现有时间、内存及执行语义以 [时间接口](../../platform/contracts/time/rt_time.h)、[普通数据区借用](../../platform/contracts/core/rt_memory.h) 和 [执行回调](../../platform/contracts/execution/rt_execution.h) 为准。

## 设备类型由 Provider 发布

把 [pin-output](../../examples/hardware/pin-output/project.json) 整个目录复制到产品仓库即可使用。产品使用已登记的 ATmega328P 板卡、原始 SoC 和内存图。`hardware.extensions` 引用仓外 [outputs.json](../../examples/hardware/pin-output/outputs.json)，只补充原包尚未登记的 PB1、两个数字输出能力和相应接线。PB5、内存容量、CPU 时钟、架构与 ABI 均沿用被选硬件包。

`board-extension` schema 1 必须指定 `id`、`board`、`revision` 和 `soc`。可增加 `pins`、`peripherals`、`routes` 三张表的条目。相同资源 ID 即使值相同也只允许一个来源。解析器先合并扩展，再应用 Part 引脚与外设白名单、检查引脚复用及选择器唯一性。扩展的源文件进入锁，IR 的 `hardware.extensions` 保存其 ID 到输入路径的映射。

Provider 的 `provides` 声明 `"device.digital-output": 1`，`headers` 声明 `portb.h`。实例绑定的声明如下。

```json
{
  "device_bindings": {
    "device.digital-output@1": {
      "header": "portb.h",
      "type": "portb_binding",
      "init": "portb_output_init",
      "fields": ["selector", "pin.out", "function", "param.initial_high"]
    }
  }
}
```

- `header` 是该 Provider 的实际公开 include 名称。若 `headers` 含 `include/board/portb.h` 且 `include_dirs` 为 `["include"]`，应填 `board/portb.h`。同名导出冲突、相对上溯、未导出头或未知契约在配置阶段报错。
- `type` 必须是已导出的完整 C 结构类型。`init` 的签名为 `int init(const type* config)`，成功返回非零。产品初始化入口按依赖逐项调用它，首次返回零便停止后续调用。启动代码负责进入安全状态；此前已初始化的设备仍需由产品处理。
- `fields` 是 C 聚合初始化器的成员顺序。可读取 `selector`、`function`、`clock_hz`、`pin.<signal>` 和 `param.<key>`。每个已使用引脚和每个产品配置参数都要有对应成员。数值范围为 0 到 4294967295，布尔映射为 0 或 1。Provider 必须为允许的值选取足宽的 C 整数成员，并用边界输入运行其契约测试。字符串、负数及超宽整数需要版本化的其他表示。
- `abi` 限定可直接访问寄存器的 Provider 使用的 SoC 和架构。SoC 定义参数范围与可行的引脚复用，Board 选择电路上的连线，产品指定所需的逻辑实例及初始电平。解析器保留实例、引脚和时钟的所有者，检查独占冲突、依赖环以及能力和参数不匹配。
- 构建生成 `xp_devices.h` 和 `xp_devices.c`。例如 `xp_port_product_indicators_enable` 指向产品所选静态对象。Provider 的 C 源码先写 PORTB 输出锁存值，再使能 DDRB，并在更新共享寄存器时恢复调用前的本地中断状态。

实例的配置对象在该镜像的生命周期内有效。产品启动时单次调用 `xp_devices_init()`，成功以后才把端口交给业务。每个设备契约另外规定任务、ISR、DMA 或跨核使用条件。对 PORTB 的模型验证只覆盖本示例的两个普通 GPIO 输出。配置、Provider 源码、编译输入和生成的绑定都能通过相应锁及 IR 核对。[Provider 头文件](../../examples/hardware/pin-output/portb/portb.h) · [产品清单](../../examples/hardware/pin-output/project.json)

## 使用有界流传输

引入 `io.stream-transfer` 及其依赖。调用者初始化 `xp_transfer_t op = {0}`，再调用 `xp_transfer_read` 或 `xp_transfer_write`，传入缓冲区、总长度、起始毫秒快照和超时时长。随后在任务或主循环中反复调用 `xp_transfer_step(&op, port, now_ms, budget)`。同一上下文由单个执行者串行驱动，整个操作使用同一端口。独立上下文可以交错推进。[公共头文件](../../platform/components/stream-transfer/include/xp_transfer.h)

| 返回值 | 对调用者的约定 |
| --- | --- |
| `READY` | 操作有效，后续步进可以继续 |
| `WAIT` | Provider 暂时无法接受或提供字节，保留原缓冲区，等待对应读写事件再推进 |
| `DONE` | `count == size`，交还缓冲区。零长度读写立即完成且允许空指针 |
| `TIMEOUT`、`LOST`、`END`、`FAULT`、`CANCELLED` | 终止本次传输，`count` 记录收到或已经交给发送端的前缀长度。允许重新使用或释放缓冲区 |
| `BUSY`、`INVALID` | 开始操作时已有活动传输或参数无效。已有状态及进度保留 |
| `IDLE` | 零初始化后的上下文，还没有开始过传输 |

表中常量在 C 代码中带 `XP_TRANSFER_` 前缀。每一步最多发起 `budget` 次非阻塞的单字符读写，遇到 `WAIT` 即交回执行权。接收端只将成功的字节写入业务缓冲区。读写缓冲在活动期间由该操作独占，发送缓冲的内容须保持有效且不变。终止后再步进返回同一终态。同步取消交还当前借用，已经由 UART 接受的字节可能仍在移位寄存器中。

时钟使用毫秒、32 位无符号回绕。传入的 `now_ms` 是本步开始时的快照，每步在第一次 I/O 前判断 `(uint32_t)(now_ms - start_ms) >= timeout_ms`。预算为零也会检查时间。即使过了一次计数器回绕，只要从开始到观察时的实际时长小于一个完整计数周期，结果仍然有效。必须在活动期间及时唤醒任务。硬件完成时间和调用中途跨过截止时刻属于上层调度与目标端口的测量范围。

使用系统现有的内存与 ABI 分层。该组件要求 8 位 C 字节、32 位无符号计数器、可寻址的普通数据缓冲和同步单字符流。长度为目标的 `size_t`，无分配器、线程或全局注册表。组件可按源代码移植，链接不同语言的消费者使用兼容的 C ABI。MCS-51 独立 CODE 访问由专用 ROM Provider 提供。该数据缓冲接口的适用范围限于同步访问普通数据空间。[8051 ROM Provider 接口](../../platform/providers/bsp/mcs51-rom/include/xp_mcs51_rom.h)

[仓外回显示例](../../examples/stream-transfer/app/main.c) 等待第一个字节后开始 250 ms 接收窗口，收到剩余三字节再进入 250 ms 发送窗口。接收超时丢弃残缺记录并等待新的首字节，发送超时终止业务以报告截断的输出。接收端空闲时可无限等待。业务每次步进最多尝试两次传输。POSIX 使用管道，AVR 使用 USART0，FreeRTOS 使用 G474 的 USART2。这个固定四字节样例是普通数据流的消费者，已发布的 Link 协议保留其原有编码与测试向量。

## 可执行验收

在源码树中执行以下命令。独立 C 契约只要求 C99 编译器和 Make，sanitizer 目标需要具有 AddressSanitizer 和 UndefinedBehaviorSanitizer 的宿主编译器。

```sh
make -C platform/components/stream-transfer test
make -C tests/device/runtime sdk-sanitize HOST_CC=gcc
python3 -m unittest discover -v -s tests -t . -p test_sdk_extensions.py
```

仓外客户也可在有锁定平台的环境中直接执行完整产品测试。例如 `examples/stream-transfer` 的副本可用下面的命令复测 G474。另两个目标使用 `host`、`avr`。在 `examples/hardware/pin-output` 的副本运行同样的 `avr` 命令，即可观测 PORTB 与 DDRB。

```sh
xplat configure --target g474-freertos
xplat test --locked --target g474-freertos
```

流向量每步声明输入十六进制串、观察窗口 `wait_ms` 以及该窗口的预期输出。每步限于 1 至 64 个输入字节、最多 64 个输出字节与 1 至 2,000 ms，整个语料限于 32 步、累计 5,000 ms。Host 使用墙钟与 POSIX 管道，模型推进模拟时间。示例送入残缺记录后等待 400 ms，再送入一条新记录，验证 250 ms 期限后实际恢复。成功的 `current/test-result.json` 记录证据级别、语料摘要和每步实际输出。读取、格式校验、结果比对或模型运行失败会终止此次发布，先前成功的执行证据可继续核查。[跨目标测试向量](../../examples/stream-transfer/vectors.json)

| 测试 | 检查方法 |
| --- | --- |
| 独立 C 契约 | 2,048 组确定性读写输入和调度，逐次核对接受前缀、预算和缓冲哨兵，另测零长、双实例、取消、EOF、丢字节、错误及跨回绕截止 |
| Host 业务 | 向真实 POSIX 管道写入含零值和高位的记录，确认完整回显和残缺记录的错误退出 |
| AVR 设备装配 | AVR-GCC 编译仓外产品，两次改变逻辑灯初始电平，simavr 读取 DDRB 与 PORTB；同时验证旧锁拒绝变化且保留先前 ELF |
| AVR 与 G474 业务 | AVR-GCC/Arm GCC 交叉编译，分别在 simavr USART0、Renode USART2 分两段注入同一记录，检查第一段的静默和第二段结束后的实际输出 |
| 拒绝路径 | 无效头文件导出及冲突、未声明静态契约、越界参数、遗漏引脚和参数、非法 C 名称 |

MCU 测试需要对应编译器及模型。在工具缺席时 Python 用例显示 `skipped`，发布流水线应对承诺目标提供这些工具并核实实际执行。物理电平、中断延迟、外设电气特性、硬实时和量产资格由独立实板验收覆盖。[模型及负向测试](../../tests/device/test_sdk_extensions.py)
