# 公开规范与参考

当说明和运行结果不一致时，用本表定位事实的所有者，给相关工作项添加可以复现的输入，再修正实现或批准规范变更。一个说明页只解释如何取得和使用权威输入。

| 读者需要的事实 | 权威输入与验证方法 |
|---|---|
| SDK、组件、Kconfig、镜像与计量 | [原生集成规范](native-sdk.md)及[仓外消费](../guides/esp-idf.md) |
| API 参数、类型、上下文、返回结果 | 当前版本的公开 C 头和对应契约测试，包括 [Universal SDK 能力与消费方式](universal-sdk.md)、[内存](../../platform/contracts/core/rt_memory.h)、[时间](../../platform/contracts/time/rt_time.h)、[流](../../platform/contracts/io/rt_stream.h)、[执行](../../platform/contracts/execution/rt_execution.h)、[UART 实例](../../platform/contracts/device/uart/xp_uart_binding.h)、[CRC](../../platform/contracts/service/crc16/xplat_checksum_crc16.h)。|
| 工程、组件、Provider、Profile、Target 字段 | [Composition Schema](../../platform/schemas/composition.schema.json)；实例使用[最小工程](../../examples/composition/project.json)，真实行为由正反例验证。[Resolver 测试](../../tests/host/test_composition.py) |
| 硬件事实、板修订与资源 | [硬件模型与资源所有权](hardware-model.md)和 [Hardware Schema](../../platform/schemas/hardware.schema.json)定义字段，[具体板包](../../platform/hardware/boards/nucleo-g474re/contract-v1.json)拥有连线；配置期还检查能力、跨字段和物理资源约束。 |
| 产品成员、镜像和交付 | [Product Schema](../../platform/schemas/product.schema.json)定义产品输入，[参考产品](../../products/robot-lab/README.md)给出工件和离线验证。[产品模型](product-system.md) |
| 软件可安装范围、上游权利与来源 | [分发清单](../../host/packaging/README.md)、[外部资产](../../engineering/governance/upstream-assets.json)、[离线注册表](../engineering/registry.md)。 |
| CLI 参数和默认行为 | 已安装版本的 `xplat --help` 和各子命令 `--help` 提供定义；[CLI 参考](cli.md)在本地站点从实际入口生成。 |
| Target 是否支持指定能力 | `xplat target list` 枚举描述；版本化验收按元组链接真实运行回执。[本期验证分级](../development/governance.md#验证和证据) · [v0.3 首批矩阵](../v0.3/acceptance.md) · [资格记录](../../engineering/governance/qualification.json) |
| 命名、ABI 适用性、变更规则 | [技术与版本约定](standards.md)、[术语](terminology.md)、[架构选择](../decisions/README.md)。 |
| 系统不变量、输入闭包、验收边界 | [构建与交付合同](build-and-delivery.md)和[系统不变量](system-invariants.md)规定各层责任、拒绝条件和可执行验收。 |

以下命令式路径在 GitHub 上定位 Schema，在离线版中展开实际字段组与必填项。字段类型、枚举、范围及条件请直接查看对应 Schema。

```xplat-schemas
platform/schemas/composition.schema.json
platform/schemas/hardware.schema.json
platform/schemas/product.schema.json
```
