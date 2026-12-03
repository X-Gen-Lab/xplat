# XP-008 / XP-013 采集器的合成证据

基线为 f44b088b78aa。9 项采集测试与 6 项身份测试通过；共享检查另包含协议运行时、工具和产品封包复验（94 项 Python 测试及 7 项升级模型测试）。目录内三个 JSON 都标记 synthetic-pty 且 hil_qualified 为 false。报告中的板号、修订和探针字符串是合成夹具名称，目标固件字段存放此次 PTY 对端的 Linux 可执行文件摘要。

| 原始报告 | 对端 | 观测结果 |
|---|---|---|
| synthetic-pass.json | 编译本提交 Linux C 事件循环，执行成帧与 CRC | 发 35 octet、收 22 octet，合法三帧逐字节相等，两个坏帧均静默 |
| synthetic-bad-crc-echo.json | 原样回显所有输入的独立进程 | 发 35、收 35 octet，两条坏 CRC 都发生不期望回显 |
| synthetic-disconnect.json | 收到首个字节后结束进程 | 已向驱动提交 5 octet，接收 0，首例失败，后续四例标为 not-run |

文件记录实际观测到的主机侧输入输出及时间戳。使用新目录重跑时，UTC、调度时刻、PTY 名和临时文件名随运行而异。[接线、边界和复现](../../../docs/engineering/serial-bench.md)
