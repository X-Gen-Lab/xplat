# XP-024 离线工单与目录型工位

在 Linux 使用 Python 3.10+ 标准库、SQLite、本仓的产品清单和镜像即可运行。工位接受产品打包器已经校验的板型、修订、角色和输入摘要，按节点把实际镜像字节冻结在工单中。每个订单绑定批次、目标和整个产品包摘要。目录模型的 `fw-app.bin` 保存输入镜像原始文件字节，AVR 的 Intel HEX 也按其归档字节读回比对。真实探针需要单独处理地址解码、擦除粒度及 Flash 读回范围。

## 重放一张三镜像工单

在仓库根运行。以下序列会在新建的私有临时目录使用工程虚拟身份。第一次 run 在写完一个镜像、提交写入检查点之前终止进程，退出码为 75；后续 run 从 SQLite 中的持久化阶段恢复。

```sh
work=$(mktemp -d)
station() { python3 tools/factory.py --db "$work/work.sqlite" "$@"; }
station order --order LAB-01 --batch MODEL-01 --target gateway
station device-init --device "$work/board" --board esp32-s3-devkitc-1 --revision contract-v1
station run --order LAB-01 --serial MODEL-001 --device "$work/board" --power-cut after-first-write || test "$?" = 75
station status --serial MODEL-001
station run --order LAB-01 --serial MODEL-001 --device "$work/board"
station status --serial MODEL-001
station refusals --order LAB-01
```

`order` 默认读取 `examples/product-three-node.json`，可用 `--manifest` 指定本仓产品打包器支持的其他输入。`target` 取节点 ID，同一工单的批次、目标或产品摘要发生变化时拒绝复用。重复创建完全相同的工单返回同一冻结版本。S3 工单同时包含 Bootloader、分区表和 App。目录首次初始化生成虚拟设备 ID，身份文件、位置和工单在首次登记时绑定序列号。

## 失败、重试与回退

|边界|可观察结果与复原操作|
|---|---|
|板型或修订错误，或重复身份绑定另一设备、序列号或订单|写入前拒绝，按 `refusals --order` 查询。序列号、虚拟设备身份及目录在台账中分别唯一。所有并行工位应连接同一份本地受控账本。|
|部分镜像已替换，检查点尚未提交|检查点仍为 `reserved`。再次运行会用工单中的同一组字节重写所有角色，再逐个读回。|
|读回完成但尚未提交|`--power-cut after-readback` 可重放该边界。恢复后重新计算每个角色的 SHA-256。|
|读回不匹配或功能测试失败|记录 `failed` 事件，状态中的 `outcome` 为 failed，`stage` 保留最后一个已完成阶段。排除故障后在原命令增加 `--retry`，重新写入同一版本。可把目录的 loopback-mode 改为 disconnected 演练失败，再改回 connected。|
|恢复进工位前的镜像状态|对中断或失败单元执行 `rollback --order ... --serial ... --device ...`。按首次预约时的快照逐角色恢复原字节，原先空的角色恢复为空。中途重启继续 rollback，直到 `rolled_back`。再开工需要 `--retry`；序列号归属和事件保留。已通过且未发现读回故障的产品拒绝回退。|
|合格结果重复提交|核对身份及读回，不重复发号或写入 PASS；若此时镜像已变化，记录失败，转显式返工。|

目录使用操作系统排他锁串行化同一设备。SQLite 使用外键、唯一约束、立即写事务及同步提交，保存不可变工单输入、阶段、失败原因和 UTC 事件时间。每个角色写入临时文件，经 fsync 和替换后同步目录。DB 和多镜像文件之间采用重放恢复，实际回退涉及旧固件的保存，真实工站需要按设备的恢复策略和授权单独实现。在同一台 Linux 机的本地文件系统操作，受控账本及模型目录应避免外部并发修改。

虚拟功能测试对固定协议帧使用 CRC 对照，检查虚拟通道拒绝坏帧、回显合法帧。其物料为现有工程镜像，参考修订 contract-v1 代表工程配置。虚拟机未执行写入的 MCU 指令。实板功能工装、物理读回、生产身份系统、节拍和实际良率仍由对应 XP 收集真实证据。[S3 断点演练记录](../../evidence/factory/s3-crash-recovery.txt)

## 回归

```sh
python3 -m unittest discover -s tests -p test_factory.py -v
```

覆盖两个前向中断点、回退中断、多个进程竞争、错板及序列号碰撞、功能失败、读回损坏和数据库中受损的镜像快照。共享 CI 的 tests 自动发现该套用例。
