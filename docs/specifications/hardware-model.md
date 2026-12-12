# 硬件模型与资源所有权

Architecture 登记 ISA、字节顺序、位宽和地址空间。Core 描述核心特性。SoC 提供实际物理
存储、外设、总线、时钟、引脚复用和中断拓扑。Part 限定具体型号与封装内可用的引脚和
外设。Board 只描述 PCB 连线、板修订和可用路由。Target 选择 ABI、执行域、编译器、
Backend、Provider 及模型执行器。Product 申请逻辑设备和共享资源。

所有硬件选择从可跟踪的声明进入 Resolver。独占资源绑定唯一持有者。显式共享条件涵盖
同一计数器的基频、通道、物理地址窗口和模型观测权限；不兼容的申请返回双方所有者。
固定资源使用要登记到 IR，执行器只能在已授予的范围内改变或读取模型状态。

计量依据已链接图像和物理区域区分 VMA、LMA、别名和不同 SRAM 银行。资源报告保留
无法核验的范围。GNU 物理预算须有相应的物理银行和链接计量窗口。Flash 中的 VMA 需要只读节，已初始化数据的独立 Flash LMA 仍计入装载占用。只读 Flash 保留区应声明为只读节。原生 SDK 有权继续进行实际布局，未解析物理占用时拒绝强制预算。

[硬件 Schema](../../platform/schemas/hardware.schema.json)
· [硬件输入](../../platform/hardware/) · [所有权决定](../decisions/0008-provider-hardware-claims.md)
