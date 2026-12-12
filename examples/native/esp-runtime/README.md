# ESP-IDF 工作步进与任务回收

本例复用执行、单调时间和字节流契约。ESP-IDF v5.5.6 的主任务运行同步工作，再启动并回收静态和动态工作任务。目标可选 ESP32-C3 单核 RISC-V 或 ESP32-S3 双核 Xtensa。需加载对应工具链和 Espressif QEMU，在仓库根目录执行。

```sh
python xplat.py test --project examples/native/esp-runtime/project.json --target esp32c3-idf
python xplat.py test --project examples/native/esp-runtime/project.json --target esp32s3-idf55
```

成功后查看 UART0 的 `XPLAT PASS runtime`、核心数、静态任务剩余栈最低值和系统最小空闲堆。测试覆盖无效核号、零等待参数、重复启动、周期、工作失败、取消、截止时间、回收超时、静态存储复用、任务唤醒和一次真实的 esp_timer 中断唤醒。最后 32 轮交替复用静态和动态任务，并逐核核对实际运行位置、首次回调中的句柄、自回收拒绝和回收后的总空闲堆。栈与堆数值是当前镜像和路径的观测，不能直接用于设定产品预算。

## 执行语义

- `rt_execute` 同步运行，不绑定设备。用 `xp_idf_execute` 或 `xp_idf_task_config.stream` 传入非阻塞读写回调和设备指针，缺少流时读写返回 RT_FAULT。`xp_idf_uart_read/write` 可以直接用作这对回调。
- 单步工作必须及时返回。READY 允许继续，正的 period_ms 以单调时钟为基准跳过错过的周期。WAIT_RX 和 WAIT_TX 等待合并通知或一次 idle_ms 轮询。idle_ms 取 1–32767。实际等待受 FreeRTOS tick 和调度影响，正的亚 tick 等待使用一 tick。时间契约使用毫秒低 32 位，调度与截止时间用 64 位微秒。
- `timeout_ms` 限定工作任务的协作式期限，0 关闭。任务所有者用 `xp_idf_task_cancel` 在步进之间请求取消。超时与取消均不能抢占阻塞中的业务代码。工作函数不得自行挂起或删除任务，也不得使用默认通知槽。同步模式下同样需将此槽留给 Runtime。
- `xp_idf_task_notify` 在任务中调用。中断入口只允许可调用 FreeRTOS FromISR 的中断级别、启用缓存的上下文。将 `BaseType_t` 唤醒标志传给 `xp_idf_task_notify_from_isr`，由调用方根据所属驱动请求切换。示例在 ESP_TIMER_ISR 回调中调用 `esp_timer_isr_dispatch_need_yield`。唤醒可以合并，数据仍须由生产者通过独立队列或驱动缓冲保证。
- ESP-IDF 的任务栈按**字节**设置并报告高水位，静态模式同时提供对齐的 StackType_t 数组和 StaticTask_t，要求长度至少为 configMINIMAL_STACK_SIZE 且按 portBYTE_ALIGNMENT 对齐。堆模式将两个指针都设为空。任务对象初始清零，运行中禁止复制或移动。并发回收保护在对象尾部新增了内部字段，旧使用者保留原函数签名并重新编译。任务复制配置，设备、上下文和静态区保持有效直到成功回收。core 使用 tskNO_AFFINITY 或可用 CPU 下标。
- 由同一所有者串行启动并回收任务。高优先级工作任务等待所有者发布句柄后才可执行首次工作，发布期间合并的取消通知仍然有效。工作完成后记录结果和栈观测，关闭新通知并挂起。由所有者调用 `xp_idf_task_join`。0 表示仅查询，超时后保留全部所有权，稍后重试。回收会等待已取得句柄的任务和中断通知结束。释放或复用任务对象之前仍必须注销并排空旧事件源，防止旧回调访问失效地址或下一代任务。IDF v5.5.6 的 FreeRTOS-Kernel/tasks.c 在内核锁下先检查各核当前任务，再报告挂起状态。只有确认工作任务已挂起并离开运行核后才执行 vTaskDelete，避免自删后等待 Idle 释放期间过早复用静态内存。禁止外部挂起、恢复和删除工作任务。切换 SDK 或调度器实现时须再次核实这些条件。

## 故障注入

在仓库根目录运行 `python3 -m unittest tests.device.test_idf_faults.IDFProviderFaults.test_smp_publication_quiescence_and_reuse`。测试在受控的 SDK 边界上编译实际 Runtime，强制注入创建失败、创建返回前抢占、通知途中回收、32 位毫秒回绕和挂起后尚未离核的窗口。最后一项针对可选的上游 SMP 内核，需额外检查每核当前任务。上述两款 QEMU 目标使用 IDF 默认内核，模型结果不外推到可选内核、实物中断延迟或硬实时保证。
