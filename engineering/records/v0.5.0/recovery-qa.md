# v0.4.1 恢复基线独立 QA

观察绑定 `0ec6385cc63e63ac491b93bfad8d736032773e41`，Git 树 `eaacf91cd3b4190bbc58a0ab82298b812f86e73c`。独立 QA 使用分离的工作树和固定 Ubuntu 环境中的两次冷检出。测试、资源、工件、命令和日志摘要可逐项查阅。[机器可读记录](recovery-qa.json)

## 固定环境与回归

使用仓库指定 Ubuntu 镜像、签名软件包快照 `20261201T000000Z`、Renode 1.17.1。原生 SDK 经过锁定归档校验，分别使用 Zephyr 4.2.0、ESP-IDF 5.4.2 和 CPython 3.12.16。固定环境执行 `XPLAT_STYLE_BASE=v0.4.0 bash tools/check.sh`，主回归 352/352、模拟单元 7/7，无跳过。另一次 Debian 13 主机条件基线发现 352 项，通过 335 项，按项目原有条件跳过 17 项，模拟 7/7 通过。

| 目标 | 实际执行观察 | 已加载代码或 Flash（字节） | 静态 RAM（字节） |
| --- | --- | ---: | ---: |
| Host x86-64 | POSIX 进程观察到协议向量、丢弃坏帧和超时恢复 | 5,368 已加载 | 760 |
| AVR | simavr USART0 连续会话与超时恢复通过 | 2,284 Flash | 101 |
| STM32G474 Bare | Renode 观察到 UART1 和 UART2 分频与发送字节 | 980 Flash | 0 |
| STM32G474 FreeRTOS | Renode 观察到 UART 向量、IRQ 通知和超时恢复 | 4,980 Flash | 1,980 |
| AT89S52 | uCsim CRC-16 的标准、空、二进制、坏校验和超长输入结果一致 | 811 Flash | 46 |
| CH32V203 | RV32IMAC CPU/内存模型观察到完成符号及 CRC `58291` | 278 Flash | 4 |
| ESP32-S3 ESP-IDF | QEMU 观察到全部五条冻结 UART 向量，退出 0 | 206,080 应用二进制 | 实体银行归集未解析 |
| Zephyr native_sim | 进程输出 `XPlat native received abc`，退出 0 | 390,728 可执行文件 | 实体银行归集未解析 |

资源来自各自实际链接工件。8051 报告 230 字节可用栈空间。运行栈和堆峰值均未测。物理 HIL 执行 0 次。

## 仓外消费与可复现性

- 两个冷检出在同一固定本地容器内分别构建并执行两种原生 SDK。两套同目标的原生回执逐字节一致。两次软件包组装均运行八目标、从 sdist 构建并安装 wheel、验证已安装 CLI 交付的四镜像 robot-lab 产品、编译运行独立 C SDK 并生成 SPDX 2.3。每次九件资产全部通过 `sha256sum -c`。两份 SHA256SUMS 逐字节一致，摘要为 `a2cbb1924e2350ee791d3894324a51e7184445596bbe340bfded6b26ce97ab6a`。
- Debian 环境中，从 sdist 构建的 wheel 在仓外安装并实际执行全部八目标。独立 field-meter 验证仓外组件、Provider、板卡、Target 与后端插件。两处目录下七件工件逐字节相同。实际 POSIX 输出 `meter first=15 second=55`、改变并重新冻结输入后输出 `meter first=35 second=55`。六个失败场景按预期拒绝。
- 离线文档验收检查 244 个页面、1,848 个本地链接和资产、10 条实际安装 CLI 的帮助，观察到 0 个外部请求。

## 资格

公开分发授权为 `BLOCKED`。在真实候选资产上调用发布验收，退出 1，诊断为 `public software distribution authorization BLOCKED`。缺陷台账保留 73 条，70 条 `FIXED` 待符合规则的独立关闭，3 条 `BLOCKED`。本报告是独立工程观测。项目正式审查、QA、发行签收、物理 HIL 与生产资格继续分别受项目规则约束。
