# Host Engine 迁移入口

当前 Host Engine 的分层及依赖见[Host Engine 架构](../architecture/host-engine.md)。0.5
重构的目录、入口、锁格式和仓外消费者操作集中在[迁移指南](../guides/migrate-to-v05.md)。
旧版本的输入、脚本和交付记录保留于原 Git 修订，可从恢复分支执行
`python3 engineering/history/recovery.py regressions` 回放已冻结的 schema 1 测试。
[0.4.1 恢复候选](../releases/0.4.1.md)
