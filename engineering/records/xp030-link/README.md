# XP-030 通信产品三端联合验证

基线 `56fe8d9775854b52f575f6dcadadecec013ed5d0` 的 Composition 不接受产品测试计划与 G474 FreeRTOS 目标。本次从仓外产品分别执行 `configure`、`build --locked` 与 `test --locked`。三份 ELF 中均可找到实际调用的 `rt_link_dispatch`、`rt_step`、`rt_read`、`rt_write` 和 `xplat_link_feed`，G4 镜像具备内核的 `vTaskStartScheduler`。原有 Link C 源、可移植 session 和产品 main 的三个摘要在所有目标各自一致。[输入与执行器清单](../../examples/communication/project.json) · [逐目标摘要和观测](results.json)

| 目标 | 执行与比较 | 本次链接结果 |
|---|---|---|
| Linux x86-64 | 五条冻结输入通过实际 POSIX 管道，过期碎片无响应，完整后继帧正确，EOF 有序退出 | 宿主装载段统计见 JSON |
| ATmega328P 裸机 | simavr 重放五向量，Timer0 的 150 ms 间隙使部分帧失效，恢复后 PB5 与 USART0 回包吻合 | 2226 B Flash，101 B 静态 SRAM |
| STM32G474 FreeRTOS | Renode 重放五向量、过期和恢复，实际 USART2 中断通知驱动 RTOS 任务，逐条检查 GPIOA5 | 4997 B Flash，1984 B 静态 SRAM |

宿主使用 GCC 14.2.0、AVR-GCC 14.2.0、Arm GNU 12.2.1、simavr 1.6（Debian 1.6+dfsg-3+b3）及 Renode 1.17.1。G4 的锁定目标会从 FreeRTOS 归档取 `tasks.c`、`list.c` 和 Cortex-M4F 的 `port.c`，编译启动代码和实际执行器。静态 SRAM 取链接段，包含静态任务栈的预留空间。运行栈峰值、物理时序、吞吐和电气特性须以相应工位测量。实物 HIL 待设备就绪。[Linux 与模型复跑命令](../../examples/communication/README.md) · [实板验收项](https://github.com/X-Gen-Lab/xplat/issues/13)
