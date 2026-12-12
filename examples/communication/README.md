# 将 Link 服务装配到三个执行域

产品目录中的 `app/main.c` 分配一组 RX/TX 缓冲及服务上下文，将有界工作函数交给执行器。所有目标共用该文件。`link.session` 按 `transport.stream@1`、`time.monotonic@1`、`gpio.activity@1` 和 `wire.link-v1.packet@1` 选择实现。产品使用 `execution.work@1` 进入 POSIX 事件循环、AVR 超级循环或 FreeRTOS 静态任务。五条 UART 向量来自仓库冻结的参考产品 link-v1。[组件实现](../../platform/components/link.session/) · [向量](../../tests/vectors/link-v1.json)

从平台源码根目录建立仓外工程。可将下列命令的 `host` 换成 `avr` 或 `g474-freertos`。目录名 `$consumer` 可以包含空格。每个目标使用自己的输出目录和构建锁。

```sh
cli="$PWD/xplat.py"
consumer=$(mktemp -d)
python3 "$cli" init "$consumer" --template link
cd "$consumer"
python3 "$cli" configure --target host
python3 "$cli" build --target host --locked
python3 "$cli" test --target host --locked
```

`build/<target>/current` 中的 `build-ir.json` 记录组件、Provider、实际编译输入及测试计划。`resources.json` 给出链接后静态段统计。`test-result.json` 保存本次宿主或模型的输出。测试通过正常的串口或管道入口发送坏帧、空帧、转义帧和有效载荷，再向一个未完成的帧注入 150 ms 间隙并检查恢复。

| 目标 | 所选 Provider | 执行和观测 |
|---|---|---|
| host | runtime.posix | 真正的 Linux 非阻塞管道，校验输入结束、回包和 CLOCK_MONOTONIC 超时 |
| avr | runtime.avr | ATmega328P、16 MHz、USART0 9600 8N1，simavr 注入串口和读回 PB5 活动输出 |
| g474-freertos | runtime.freertos | Nucleo-G474RE 模型、USART2 115200 8N1；Renode 验证原 FreeRTOS V11.1.0 的任务、IRQ 通知、UART 和 GPIOA5 |

AVR 模型需要宿主 C 编译器和 libsimavr 开发包，自定义安装可通过 `XPLAT_SIMAVR_PREFIX` 指向含 `include/simavr`、`lib` 的前缀。G4 模型需要 Renode 1.17.1，`RENODE` 可指向其可执行文件。两个 MCU 还需相应的 GNU 交叉编译器、Binutils、AVR libc / Arm newlib 头文件。FreeRTOS 来自仓内锁定归档。构建器校验整包和每个指定成员，仅编译目标声明的内核源文件。[目标声明](../../platform/targets/g474-freertos.json)

安装所需工具后，可在平台根目录用一个命令重放三端并比较实际源文件摘要。

```sh
python3 examples/communication/verify.py --out /tmp/link-results.json
```

[版本验收记录](../../engineering/records/xp030-link/README.md)
