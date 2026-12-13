# ADR-0014 以已验证的 SDK 源文件参与统一装配

Proposed，2026-12-13，V07-M0 至 V07-RC。远端 main 及本地起点均为 `b0ef8a23e7c1f065dd5cad66f29ed3aeddc1af54`。查询现有 GitHub Issue 没有找到 V07 工作包。可从[任务图](../../engineering/governance/backlog.json)生成同步预览。

## 基线与问题

扫描该提交 Git 树，逐文件读取字节、计算 SHA-256 并解码 JSON。原稿多计两项，精确数量、树标识与清单摘要见[基线复算](../../engineering/records/v0.7.0/baseline-tree.json)。在仓库根目录运行 `python3 engineering/quality/tree_metrics.py b0ef8a23e7c1f065dd5cad66f29ed3aeddc1af54 --verify engineering/records/v0.7.0/baseline-tree.json`。历史资格以该提交的 [交付报告](../releases/0.6.0-delivery.md)为界。治理 status 和 validate 通过，V06-M0 至 M9 和 QA 已签收。SUP-04、SUP-07、SUP-05 尚未获得权利、原生依赖风险和远端治理决定。实物与生产资格另行取证。

| 原实现与观察 | 迁移验收 |
|---|---|
| model/native_sdk.py 在 Python 中固定 IDF 和 Zephyr 版本，原生适配器拥有自身 CMake、工具链和配置 | 由适配器提供可移动的版本与文件闭包，缺失或漂移拒绝执行 |
| resolver 只为 native 放行 C++，GNU 以 .i 和 cc1 处理全部单元，SDCC 使用独立地址空间 | 在同一 GNU 路径冻结 C++ 与汇编所需的实际子进程、预处理结果和依赖。保留 SDCC 的地址空间合同 |
| G474 startup.c 在复位时把 VTOR 写死为 Flash 起始地址，g474.ld 仅给 16 KiB，物理清单另有 SRAM2 和 CCM 别名 | 板级内存决定容量，产品选择镜像范围。实际核对向量、LMA、VMA 及物理银行，保留旧板范围的回归 |
| 旧 FreeRTOS 同时拥有 PA5、串口与工作调度，资源模型能预留部分定时器和 DMA | 把执行域、驱动和板级申请送入同一裁决，冲突在编译前失败 |
| 原产品按执行回执封包，Nexus、XLink 和 Universal Boot 使用固定输入；托管的双重建要隔离两侧 | 复用组件与产品事务。无执行器成员不能借其他目标的模型结果取得运行资格。PR 影响不确定时回退全量 |

在 Ubuntu 22.04 WSL、Python 3.10.12、GCC 11.4.0 上执行 `bash engineering/ci/check.sh` 首次在系统 jsonschema 缺 Draft202012Validator 失败。隔离安装 4.23.0 后再运行。交叉工具为 Arm GNU 10.3.1，未执行实板操作。

## 决策与代价

```mermaid
flowchart LR
  Product["产品与组件"] --> Resolver["统一装配"]
  Board["硬件事实和板级约束"] --> Resolver
  Registry["版本、来源与安装记录"] --> Adapter["SDK 适配器"]
  Adapter --> Resolver
  Resolver --> IR["Build IR 和 Lock"]
  IR --> GNU["GNU 与 SDCC"]
  IR --> Native["原生工程"]
  GNU --> Verify["镜像、资源和执行回执"]
  Native --> Verify
  Verify --> Delivery["产品事务及交付"]
```

给每个器件复制 BSP 会让型号同时决定硬件事实、启动、任务和外设占用。改由 Target 选择 SDK 与所有者，硬件描述提供 CPU、存储和连线。源码型 SDK 按受审版本和文件摘要进入 IR。安装路径只在构建时恢复。板级生成物绑定计划并暂存到输出目录，适配器承担系列差异。原生工程自行持有启动和中断。保留旧 G474 裸机和协议模型作为既有的无 SDK 消费者。

代价是首次下载、逐文件复核和启动脚本审计。新增芯片在已有适配能力内只增加数据、必要 IP 差异与验证。变化跨越 ABI、授权或生命周期时重新提出 ADR。现有工程换版需重新 configure，原锁由原提交回放。每次以[工程全检](../../engineering/ci/check.sh)及目标正反例验收。软件候选、公开分发、实板和生产结论独立记录。
