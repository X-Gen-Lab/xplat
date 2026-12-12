# 产品模型

产品清单描述节点、板卡、修订、目标、Profile、镜像角色及节点间的构建依赖。节点各自声明
项目和资源约束，板包描述可达的物理资源。产品级计划只组合已经存在的 XPlat 单目标流程。

`xplat configure --product` 验证拓扑顺序，逐节点生成冻结配置并以事务发布产品锁。
构建和测试引用同一产品锁。每个节点验证实际图像及其身份，一次成功尝试要求所有必要节点
完成。节点终止、旧证明、缺失镜像或替换文件使当前尝试失去封包资格。归档的历史产品仍可
按其产品锁、工件摘要和原格式的验证合同读取。当前 IR v2 与 Lock v3 的归档在本地及
离线核验时均按冻结执行计划复核每个节点的回执，包括观察与执行层级。

Robot Lab 的正式清单包含 AVR 遥控、G474 FreeRTOS 控制、AT89S52 采样触发和 G474 裸机
I/O。控制节点依赖遥控节点。实现复用 repo 中已有的通信和外设最小工程。仓外 `init --template robot`
传递同一拓扑并验证同一来源。支持声明以当前候选的实际回执给出。

[Robot Lab](../../products/robot-lab/README.md) · [产品 Schema](../../platform/schemas/product.schema.json)
· [构建与交付合同](build-and-delivery.md)
