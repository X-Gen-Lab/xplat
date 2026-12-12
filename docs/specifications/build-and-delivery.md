# 构建与交付合同

## 装配及事务

`resolve` 确定模块图、ABI、硬件资源所有者、生成绑定、应用和执行计划。配置阶段绑定 IR v2，
冻结文件、工具和插件的真实内容、选定环境及运行输入，发布 Lock v3。Backend 接收冻结计划及
已声明输入。GNU、SDCC 和原生后端核验编译或链接实际使用情况。原生 SDK 拥有自身启动、调度及链接实现。

`build` 在私有目录暂存，成功后原子更新当前工件指针。不可变历史工件保留其各自的摘要。
`test` 或 `simulate` 开始时撤销当前资格。成功需要从当前镜像得到完整观测并写入同锁回执。
错误、超时、部分输出、被中断的尝试及旧回执会使当次封包失败。`package` 重验冻结输入，
从当前合格的镜像和回执生成归档。Product 对多个节点复用同一配置、构建、执行和验证事务，
以一次成功产品测试中的各成员镜像和尝试作为封包依据。

[系统不变量](system-invariants.md) · [Host Engine](../architecture/host-engine.md)
· [产品模型](product-system.md)

## 工件与权利

wheel 和 sdist 使用维护者审阅的源库存。Platform Bundle 使用同一库存的设备、目标、配置、
声明、运行输入、示例与通知，通过 `XPLAT_ROOT` 独立定位。C SDK 的 archive 路径映射到当前
权威 C 实现，覆盖 Makefile、契约、选定实现、示例和直接测试。参考产品包含四份已执行的镜像及
摘要，验证包保留绑定同一候选的八目标记录、编译身份和试验层级。SPDX 和 SHA256SUMS 核对实际工件。

同修订的第二套隔离构建需要独立原生回执，两个构建者比对完整资产和摘要。签收引用这批真实
资产及明确的发布权利决定。资格记录中的软件验证、物理 HIL、生产状态和公开授权各有独立条件。

[分发规则](../../host/packaging/README.md) · [工程门](../architecture/dependencies.md)
· [授权记录](../../engineering/governance/distribution-authorization.json)
