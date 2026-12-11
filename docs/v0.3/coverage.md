# v0.3 主机契约覆盖率

发布门逐文件检查四个 Host Engine 模块的分支覆盖率及四个可移植 C 模块的可执行行覆盖率。每个文件至少达到 90%。判定使用原始计数，任何一项未达到阈值都会使整门失败。该项证据级别为 Host。芯片指令模型、物理 HIL、时序和栈余量分别登记。

## 重放

在仓库根目录运行。需要 Python 3、同一解释器下的 coverage.py 7.x、GNU GCC 和配套 gcov。Debian 可安装 `python3-coverage python3-yaml gcc`，使用 `/usr/bin/python3`。安装 GNU Arm 工具链和对应 C 头文件后，硬件测试还会执行已锁定目标的链接回归。

```sh
python3 engineering/history/v03_coverage.py --output build/qualification/core-coverage.json
```

省略 `--output` 会将 JSON 写到标准输出。测试日志走标准错误，报告按原子替换发布。退出码 0 表示全部达标，1 表示至少一个文件低于阈值，2 表示依赖、用例或测量失败。报告包含每份源码 SHA-256、工具版本、执行的用例文件、分子、分母和缺失行或分支端点。覆盖率工具的版本会影响 Python 分支计数，跨版本比较请同时核对原始计数和源码摘要。

| 受测文件 | 指标 | Host 实测 |
| --- | --- | ---: |
| `host/src/xplat_engine/resolver.py` | 分支 | 152 / 160 |
| `host/src/xplat_engine/devices.py` | 分支 | 56 / 56 |
| `host/src/xplat_engine/hardware.py` | 分支 | 62 / 62 |
| `host/src/xplat_engine/resource_claims.py` | 分支 | 10 / 10 |
| `platform/sdk/src/xplat_link.c` | 可执行行 | 100 / 100 |
| `platform/runtime/common/session.c` | 可执行行 | 43 / 43 |
| `platform/runtime/common/link_packet.c` | 可执行行 | 9 / 9 |
| `platform/runtime/common/link_work.c` | 可执行行 | 14 / 14 |

表中采用 Python 3.12.14、coverage.py 7.18.0、GCC/gcov 14.2.0。相同源码在 coverage.py 7.4.4 下四项结果分别为 153/161、60/60、82/82、10/10。

## 关键拒绝路径

| 契约 | 输入和可观测结果 |
| --- | --- |
| 组件解析 | 不满足 ABI、错误契约主版本、多个 Provider 或未知链接检查导致配置失败。归档选入的 FreeRTOS 源码、头文件和执行向量须出现在 IR 和输入摘要中。 |
| 设备与资源 | 错误外设型号、互斥的引脚复用、DMA 请求或通道冲突、同一计数器的不兼容频率、错误时钟和触发链、存储区重叠、初始化环各有拒绝用例。资源冲突测试校验申请者诊断。 |
| Link 帧与包 | 越界长度、缓冲区容量不足、错误转义、CRC 高低字节损坏和无效接收状态触发各自的错误结果。复位到下一有效帧后能够继续解析。 |
| Session 与执行器 | 短写保持未发数据，时钟回绕时帧间隙超时回到等待状态，传输失联清除会话，编码缓冲区违规返回故障且不得写端口。调度器分别核对等待读、等待写、结束与失败。 |
| 覆盖率门 | 9/10 达标，显示值四舍五入到 90.00% 仍低于阈值的原始分数失败，空计数或缺失计数失败。 |

完整命令与纳入测量的测试文件由脚本维护。[覆盖率门](../../engineering/history/v03_coverage.py) · [构建策略拒绝用例](../../tests/qualification/test_v03_coverage_cases.py) · [帧和会话故障用例](../../tests/coverage/test_refusal_paths.c)
