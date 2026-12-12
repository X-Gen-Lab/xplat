# 网关的上游组件与升级适配

第三方源码保留在上游。以下操作以仓库根目录为起点，使用本地临时目录。首次获取依赖需要网络和相应授权。版本指公开的上游版本，XPlat 离线包编号单独由 [upstream.lock.json](../../platform/dependencies/upstream.lock.json) 和 [components.lock](../../examples/ecosystem/components.lock) 固定。

| 上游 | 本次使用的提交与版本 | 契约和权利 |
| --- | --- | --- |
| [Nexus](https://github.com/X-Gen-Lab/nexus/tree/8b4f02e2148182da67cd1b037222ce8b9206484e) | `8b4f02e2148182da67cd1b037222ce8b9206484e`，0.2.1 | MIT，C 接口 `nx_crc_update` |
| [XLink Compact](https://github.com/X-Gen-Lab/xgen-link/tree/122d8c5a4cf34b08b94a1e25b4c244529e93dc8f) | `122d8c5a4cf34b08b94a1e25b4c244529e93dc8f`，4.0.0 | NOASSERTION，C 接口 `xlink_compact_decode`，仅本地恢复 |
| [Universal Boot](https://github.com/X-Gen-Lab/universal-boot/tree/b588e18903eca978e1d438ea93dd88b8b2bba709) | `b588e18903eca978e1d438ea93dd88b8b2bba709`，1.0.0-rc.2 | MIT，C 状态机和 `uff_native` 文件模型 |
| [Universal Boot Host](https://github.com/X-Gen-Lab/universal-boot-host/tree/410327c75a242110b90e45535d2ac90ad797e214) | `410327c75a242110b90e45535d2ac90ad797e214`，1.0.0-rc.9 | MIT，`uff-update` 事务、能力、状态与镜像读回 |
| [Universal Boot Tools](https://github.com/X-Gen-Lab/universal-boot-tools/tree/9b8e04ffbe2e73445fb49ab37900dc0b70279b9b) | `9b8e04ffbe2e73445fb49ab37900dc0b70279b9b`，1.0.0-rc.5 | MIT，`uff-image` 生成与校验 UFI1 |

## Linux 采集链路

在有权获取上游源码的工作区运行。以下第一条 Python 命令将锁定文件按摘要写入缓存。后面的仓外构建从缓存恢复，不需要在本产品目录创建 `vendor`。

```sh
P=products/esp-robot-gateway
WORK=$(mktemp -d)
python3 engineering/scripts/ecosystem.py cache --registry "$WORK/registry"
python3 engineering/scripts/replay_ecosystem.py --registry "$WORK/registry" --work "$WORK/replay"
python3 "$P/tests/compact.py" --registry "$WORK/registry" \
    --lock examples/ecosystem/components.lock --cli python3 "$PWD/xplat.py"
```

[桥接器](compact/receive.c)的输入恰好十字节。前八字节是 XLink Compact 速度样本，后两字节为本地传输层的 CRC-16 大端值，由 Nexus 检查。桥接器解出序号、线速度和角速度，将线速度的 16 位补码作为底盘节点遥测字转发。角速度只输出到本地日志。没有运动执行命令。配套测试要求验证 ELF 中的上游符号、拒绝过短、过长或校验错误的输入，并通过实际 UDP 网关和 TCP 采集端核对 `sequence=16909060`、`value=65336`。

本次还核对了 [XLink 5.0.0](https://github.com/X-Gen-Lab/xgen-link/tree/a4dbed56d1d3559f3f6c1e10382632be769bdf80)。所用公开头、状态头、Compact 实现和两个内部头共五个文件，逐文件 SHA-256 与锁定版本完全相同。该检查只覆盖这个 C 源码子集。重新评审其他 API 或改变许可状态后才应更新离线包。未取得再分发授权，基础产品包不含 XLink 源码或桥接 ELF。

## Universal Boot 文件模型

要求 CMake、Ninja、Git、Python venv 和支持上游依赖的编译器。使用独立虚拟环境，在上游固定的子模块版本安装两条 CLI。脚本只创建临时测试身份，所有镜像和文件介质都存于临时目录。

```sh
P=products/esp-robot-gateway
WORK=$(mktemp -d)
git clone https://github.com/X-Gen-Lab/universal-boot.git "$WORK/boot"
git -C "$WORK/boot" checkout --detach b588e18903eca978e1d438ea93dd88b8b2bba709
git -C "$WORK/boot" submodule update --init ext/bearssl tools/image tools/update
git -C "$WORK/boot" submodule status
cmake -S "$WORK/boot" -B "$WORK/model" -G Ninja -DUFF_BUILD_TESTS=OFF -DUFF_BUILD_NATIVE=ON
cmake --build "$WORK/model" --target uff_native
python3 -m venv "$WORK/client"
"$WORK/client/bin/python" -m pip install "$WORK/boot/tools/image" "$WORK/boot/tools/update"
```

按[Linux 系统测试](README.md)步骤取得本地 `ARCHIVE` 和已验证的构建输出。设置 `TRUSTED_SHA256` 为可信构建或发布渠道提供的 ZIP 摘要。下方仅给子进程设置工具路径，以免替换 XPlat 的 Python 环境。

```sh
PYTHON=$(command -v python3)
PATH="$WORK/client/bin:$PATH" "$PYTHON" "$P/tests/boot_host.py" \
    --native "$WORK/model/ports/native/uff_native" --archive "$ARCHIVE" \
    --sha256 "$TRUSTED_SHA256" --cli "$PYTHON" "$PWD/xplat.py"
```

[测试脚本](tests/boot_host.py)首先核对 ZIP 摘要并运行 XPlat 独立验证，随后由 Host 查询 SWAP 与回滚能力。对 peer 的事务 11 应返回 `CONFIRMED` 和退出码 0，对 gateway 的事务 12 刻意要求回滚，应返回 `ROLLED_BACK` 和退出码 1。每轮重新打开文件介质，核对事务号、清单摘要、活动载荷摘要、阶段及防降级计数。两轮结束时都应保持第一个载荷及计数 1。

此处运行的是 Universal Boot 原生 C 模型，两个 Linux ELF 只作为不透明的传输载荷。模型不会运行收到的 ELF。该验证不覆盖 MCU 实际上电、量产密钥或 ESP OTA。ESP 设备始终使用 IDF 自身的引导、分区格式和升级接口。
