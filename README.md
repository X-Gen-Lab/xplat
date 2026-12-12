# XPlat

你可以在自己的仓库编写 C 组件，在产品清单中选定板卡、执行环境和 Provider，由开发机生成构建计划、链接固件、执行测试并打包。小型 MCU 可以静态调用所选实现，高性能目标可以保留厂商 SDK 和 RTOS 的启动、调度及驱动所有权。[项目愿景](docs/vision.md) · [总体架构](docs/architecture/overview.md)

当前源码为 0.7.0 工程候选。可从六款 STM32 的仓外示例起步，或接入现有 Cube CMake、Zephyr、ESP-IDF 工程。[目标与迁移](docs/releases/0.7.0.md) · [STM32 快速开始与移植](docs/guides/stm32.md) · [安装 SDK](docs/guides/sdk-install.md) · [ESP-IDF 工程](docs/guides/esp-idf.md) · [六节点机器人](products/stm32-robot-controller/README.md) · [公开发行](https://github.com/X-Gen-Lab/xplat/releases)

## 在 Linux 上运行第一个工程

准备 Linux x86-64、Python 3.10+、venv、GCC、GNU Binutils、系统 C 开发文件，准备已校验的 XPlat wheel，在一个空目录运行以下命令。[从源码构建 wheel](host/packaging/README.md)

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --no-index ./xplat_engine-*.whl
xplat init instrument
cd instrument
xplat configure --target host
xplat build --target host --locked
xplat test --target host --locked
xplat inspect --target host --memory
```

测试执行刚刚链接的 Linux 程序。工程目录的 `build/host/current/` 保存冻结的 IR、ELF、静态资源统计及测试回执。[安装、开发组件、移植硬件等九条路径](docs/guides/developer.md)

## 文档与支持

| 要完成的工作 | 权威入口 |
|---|---|
| 理解设计选择和演进顺序 | [设计原则](docs/principles.md) · [架构决策](docs/decisions/README.md) · [长期路线图](docs/roadmap.md) |
| 查接口、配置格式、术语与命名 | [技术规范和参考](docs/specifications/README.md) |
| 选择已验证的目标与执行器 | [构建与验证合同](docs/specifications/build-and-delivery.md) · [当前目标描述](platform/targets/) · [资格记录](engineering/governance/qualification.json) |
| 组装实例或多板产品 | [双 UART](examples/hardware/dual-uart/README.md) · [同源通信服务](examples/communication/README.md) · [四板参考产品](products/robot-lab/README.md) |
| 查找现行文档、版本记录与早期资料 | [知识库入口](docs/README.md) · [历史 v0.4.0 迁移与发行范围](docs/releases/0.4.0.md) |
| 参与开发或复核证据 | [维护入口](AGENTS.md) · [贡献指南](CONTRIBUTING.md) · [GitHub Issues](https://github.com/X-Gen-Lab/xplat/issues) |

物理 HIL 和生产资格按产品、板修订与工位单独验收。源码和第三方材料的许可状态见发行范围说明。[验证边界](docs/engineering/qualification.md) · [分发与许可](host/packaging/README.md)
