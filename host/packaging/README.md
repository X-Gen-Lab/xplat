# XPlat Python 发行包

`host/packaging/files.txt` 逐行列出 Host Engine 模块和随包 SDK 的仓库相对路径。发行文件包括 wheel 和 PEP 517 源码包。GitHub 指定提交的源码归档也包含这份文件。构建两种发行文件时均从该清单复制输入到新目录，开发者自己的工程、缓存和编译产物留在开发目录。

在已安装 Python 3.10+、setuptools 64+、wheel、pip 的离线环境中，将源码归档解开并在该目录执行以下命令。安装已经构建好的 wheel 只需要 Python 和 pip。

```sh
export SOURCE_DATE_EPOCH=315532800
python -m pip wheel --no-index --no-deps --no-build-isolation . -w dist
python -m pip install --no-index --no-deps dist/xplat_engine-*.whl
```

使用相同的 Python、setuptools、wheel 版本与 `SOURCE_DATE_EPOCH`，可重建相同字节的 wheel 和 sdist。源码包的文件所有者、权限、tar 与 gzip 时间在打包时规范化。

wheel 的 `host/src/xplat_engine/_platform/` 保留 SDK 相对路径，含工具、契约、板卡、Provider、已登记包、工程和测试向量。Python 模块在 `host/src/xplat_engine/`。使用以下命令查看本机安装的文件、第三方许可及每个发行文件的摘要。第一条命令输出的路径下有 `host/packaging/files.txt` 和 `licenses/`。wheel 的 `RECORD` 记录文件的 SHA-256、长度和安装路径。

```sh
python -c "from importlib.resources import files; print(files('xplat_engine') / '_platform')"
python -c "from importlib.metadata import distribution; print(distribution('xplat-engine').read_text('RECORD'))"
```

| 实物或引用 | 交付方式 | 来源与适用范围 |
| --- | --- | --- |
| FreeRTOS-Kernel 与 G474 Boot 的源码归档 | `platform/dependencies/cache/` 内两份冻结的归档 | G474 采用 MIT 授权的 FreeRTOS 内核子集。完整 FreeRTOS 源归档的 RP2040 和 AVR32 等端口带有 BSD-3-Clause 条款，Xtensa ESP32 端口以 Apache-2.0 授权，全文随包保存在 `licenses/Apache-2.0.txt`。Boot 源归档保留 Universal Boot、BearSSL 的原始通知。 |
| AVR 工具链运行库 | 由产品构建机提供，已链接对象随相应固件交付 | `licenses/avr-libc.txt` 和 GCC 条款适用于相应组件。每镜像的锁和链接图记录使用情况。 |
| SDCC 8051 运行库 | 构建机提供；XP-032 参考镜像链接八个库对象 | `licenses/SDCC-MCS51-runtime.json` 记录两版 Debian 包、SHA-256、对象、来源文件和许可文本路径。 |
| M5 外部组件 | 通过固定提交和文件摘要在消费者工作区恢复 | `platform/components/adapters/upstream.lock.json` 记录 Nexus、XLink、Universal Boot 的原始来源与许可状态。XLink 已登记为 `NOASSERTION`，本发行闭包只收录本仓适配器与引用。 |
| 上游交付件与证据 | 通过发布资产或固定提交的仓库查阅 | `engineering/records/` 下的二进制与记录位于原仓。ESP-IDF 原生后端需要的工具版本清单随 SDK 安装。生态复验脚本从原仓 `engineering/records/g474boot/` 读取 `app.ufi`、`recovery.ufi` 和 `test-public.sec1`。 |

目前无法核验 XPlat 自有源码和产物的对外授权文件，**公开发行保持 BLOCKED**。SPDX 对自有内容使用 `NOASSERTION`。表中列出的第三方许可适用于对应上游材料。仓库内的代码评审、候选的本地重建和校验可以继续。

解除限制需要权利人或其授权代表提供可核验的文件，明确签发主体及权限、覆盖的版本或文件、许可的交付形式（源码、SDK、安装包和固件等）、下游使用与再分发条件。发行负责人将文件版本或摘要及适用范围归档；独立审查人员核对文件与候选实际内容，再验证相应 SPDX 声明、随包通知和发布门。任何豁免也需要有权主体给出覆盖范围和条件。

新增 SDK 或 Host 模块时，先将应发布的文件加入 Git 索引，运行 `python host/packaging/xplat_dist.py --update` 并一同评审清单变更。运行 `python host/packaging/xplat_dist.py` 检查登记情况。源码归档使用已经评审的清单，构建全过程可在没有 Git 的机器上运行。调试用的 editable 安装按 Python 惯例指向开发者工作目录。

平台版本由根目录的 `VERSION` 决定，产品版本取自产品描述。独立 C 源码包依据已审阅的发行清单选出 `sdk`、公共契约及 stream-transfer 的源文件。每份归档和两个安装后消费者都对应独立 SHA-256。[C SDK 消费方式](sdk-README.md) · [v0.4 迁移与发行资产](../../docs/releases/0.4.0.md)
