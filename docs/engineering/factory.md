# XP-024 离线工单与目录型工位

在 Linux 使用 Python 3.10+ 标准库、SQLite、本仓的产品清单和镜像即可运行。工位接受产品打包器已经校验的板型、修订、角色和输入摘要，按节点把实际镜像字节冻结在工单中。每个订单绑定批次、目标和整个产品包摘要。目录模型的 `fw-app.bin` 保存输入镜像原始文件字节，AVR 的 Intel HEX 也按其归档字节读回比对。真实探针需要单独处理地址解码、擦除粒度及 Flash 读回范围。

## 重放一张三镜像工单

在仓库根运行。以下序列会在新建的私有临时目录使用工程虚拟身份。第一次 run 在写完一个镜像、提交写入检查点之前终止进程，退出码为 75；后续 run 从 SQLite 中的持久化阶段恢复。

```sh
work=$(mktemp -d)
station() { python3 engineering/scripts/factory.py --db "$work/work.sqlite" "$@"; }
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

虚拟功能测试对固定协议帧使用 CRC 对照，检查虚拟通道拒绝坏帧、回显合法帧。其物料为现有工程镜像，参考修订 contract-v1 代表工程配置。虚拟机未执行写入的 MCU 指令。实板功能工装、物理读回、生产身份系统、节拍和实际良率仍由对应 XP 收集真实证据。[S3 断点演练记录](../../engineering/records/factory/s3-crash-recovery.txt)

## 回归

```sh
python3 -m unittest discover -s tests -p test_factory.py -v
```

覆盖两个前向中断点、回退中断、多个进程竞争、错板及序列号碰撞、功能失败、读回损坏和数据库中受损的镜像快照。共享 CI 的 tests 自动发现该套用例。

## XP-025 批次报表

```sh
python3 engineering/scripts/factory.py --db "$work/work.sqlite" report --batch MODEL-01
python3 engineering/scripts/factory.py --db "$work/work.sqlite" report --batch MODEL-01 --model-min-samples 4
```

`report` 使用只读 SQLite 连接，在同一快照中汇总该批次的所有工单、设备、事件及拒绝记录，可与运行中的工位并行查询。已有工单且尚未登记单元的批次返回 0 台及空良率；查不到批次会返回错误，避免把错误批次号解释成正常零产量。

**首测与当前结果。** 分母 `measured_units` 为至少有一条 passed 或 failed 事件的去重设备。分子 `passed_first_time` 为第一个结果为 passed 且此前只运行过一次、未经返工的设备。已登记、部分写入、单纯回退而尚未产生测试结果的设备在 `no_test_result_yet` 单列。首次中断后恢复成功会计入已测分母，首过分子不增加。测试后又发现镜像损坏时，原始首测记录和历史通过时间可回查，当前合格数随实际状态减少。报表以事件自增号确定先后，相同秒内的事件也能排序。

**阶段、返工与镜像。** 当前通过、失败、已回退和处理中四项合计等于已登记单元数。失败仍可能返工。返工单元数按序列号去重，返工次数统计显式 retry 事件；工位断电后正常续作可由 run_count 区分。拒绝计尝试次数，按工单归属批次，拒绝发生时设备可能尚未建档。每台记录绑定工单、模型设备 ID、当前/历史结果、首次入站/首测/最近事件/最近通过的 UTC 时间。工单列出冻结镜像及产品包摘要，只有当前合格单元的 accepted_images 填写已验收镜像。时长从首次登记到当前合格事件，包含停顿和返工，时间分辨率为 1 秒；时钟倒退或尚未合格时该字段为空。实际产线节拍应单独测量。

**样本门槛。** `--model-min-samples` 是查询者设置的正整数，用已产生测试结果的台数比较，未提供时显示 minimum_unspecified，数量不足时显示 insufficient。达到模型设定数目时仅显示 model_minimum_observed。现有工位后端的资格为 directory_model_only，G0 样本、良率与节拍阈值的验证状态为 not_verified；两种模型比较结果都不能触发生产放行。

**实际演练。** 两张同批工单使用归档 AVR 镜像登记五个模型单元，另有一个其他批次单元不参加统计。当前状态为 2 台通过、1 台失败、1 台写入中、1 台已回退。3 台已有首测结果，其中 1 台首次通过，首测良率为 1/3；1 台返工一次，另有 1 次错板拒绝。按查询者假设的 4 台模型样本下限，状态为 insufficient，G0 批准阈值仍待提供。演练使用随机模型设备 ID 和 SQLite 实际写入的时间戳。[批次原始 JSON](../../engineering/records/factory/batch-model.json)

```sh
python3 -m unittest discover -s tests -p test_factory_report.py -v
```
