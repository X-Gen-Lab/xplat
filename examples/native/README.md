# 通过原生 SDK 构建并执行产品

[IDF 5.5.6 与仓外消费者](../../docs/guides/esp-idf.md) · [芯片矩阵](../../docs/releases/0.6.0.md) · [组件与计量](../../docs/specifications/native-sdk.md)

| 工程 | 原生 SDK 与执行环境 | 本例实际观察 |
| --- | --- | --- |
| `zephyr` | Zephyr v4.2.0，`native_sim/native/64`，Linux x86-64 | 真实 Zephyr 内核运行 XPlat Link v1 解码器，校验载荷三个字节后打印 `XPlat native received abc` 并退出 |
| `esp32s3` | ESP-IDF v5.4.2，ESP32-S3，Espressif QEMU | 编译现有网关、启动引导和分区表，在模拟 UART 重放五组冻结向量，包含坏 CRC 的无回复时限 |

两个仓外示例使用同一组组件清单。XPlat 解析并快照可达的应用和组件源码，将源码、头文件搜索路径及配置交给 CMake。原生 SDK 负责启动、内核和驱动。Zephyr 启动标识取 SDK 提交的前 12 位。ESP-IDF 从应用组件取得产品版本，生成配置中的 SDK 版本与产品版本入锁。声明的 SDK 使用干净的 Git checkout。Backend 核对 SDK 提交、子模块、实际编译单元和编译器工具，并通过 CMake File API 记录本次配置读取的 SDK 文件与 CMake 模块摘要。锁还记录原生 Python 环境中已安装发行包的版本和文件内容摘要。构建后，Backend 从 Ninja 读取各编译单元的头文件依赖。

Zephyr 每次在私有构建目录重新探测工具能力。对于目标声明的 Kconfig 文件，Backend 将显式赋值与 SDK 生成的最终配置逐项比较。板级依赖把请求的值改为另一个值时，`configure` 会指出符号、请求值和生效值并终止。`simulate --locked` 核对执行器身份。ESP32-S3 的执行器核对 QEMU 程序和启动 ROM 摘要，记录每个 UART 用例的实际回显或静默时长，并检查模型进程正常结束。

`resources.json` 提供 ELF 已分配段的地址、大小和加载标志。Zephyr 另记录宿主模拟器可执行文件大小，ESP32-S3 以 `application_bytes` 记录应用镜像长度。物理内存区映射由原生 SDK 管理。ESP-IDF 后端依据烧录计划和 MAP 记录实际载荷与物理银行。物理映射不完整时，要求对应数字的预算将被拒绝。实板中断延迟、DMA 电气行为、运行栈峰值和量产资格需要对应的实物测试。[计量规则](../../docs/specifications/system-invariants.md)

## 从空目录复验

在 XPlat 工作树根目录执行。发行模型使用 Ubuntu 24.04 x86-64、Git、GNU C/C++、binutils、Make、CPython 3.12.16（含 venv）、unzip、tar 和 curl。首次准备依赖需要对应上游或已核验的归档缓存。此组合的 Python 构建与 SDK 依赖均有归档摘要。Espressif 模型还使用系统 SDL2 和 libslirp 运行库。两个 SDK 使用单独的环境目录及锁。

```sh
sdk=$(mktemp -d)
work=$(mktemp -d)
bash engineering/ci/ci/native-environment.sh zephyr "$sdk"
. "$sdk/environment"
cp -R examples/native/zephyr "$work/consumer"
python3 xplat.py configure --project "$work/consumer/project.json" --out-dir "$work/result"
python3 xplat.py simulate --locked --project "$work/consumer/project.json" --out-dir "$work/result"
cat "$work/result/current/test-result.json"
```

在新 shell 中将准备命令的参数换成 `esp-idf`，示例目录换成 `examples/native/esp32s3`，即可运行 ESP32-S3。CI 将 SDK 重定位到第二个目录，为每种框架在两个独立产品目录各构建和执行一次，并逐文件比较完整输出。第二份 Zephyr 同时取回上游标签并验证其指向约定提交。链接图将本机的 SDK、工具链与工作目录前缀映射为固定路径，保留地址、符号和目标文件信息。Zephyr 还实际编译一个引用外部未声明头文件的应用，检查发布入口拒绝该产物。各次产物中的 `platform.lock`、`build-ir.json`、`resources.json`、`test-result.json` 和 `manifest.json` 可用于核对输入、结果和镜像摘要。ESP32-S3 的工件还包含 `app.bin`、`bootloader.bin`、`partition-table.bin` 及其烧写偏移。

首次引入的源码必须声明在组件或目标中。ESP-IDF 本例的 `sdkconfig.defaults` 固定可复现构建选项，直接依赖的原生组件由 `config.requires` 指定。Zephyr 由应用的 Kconfig 和目标 board 选择内核功能。平台级接入边界及测试输入可查阅 [ESP32-S3 目标](../../platform/targets/esp32s3-idf.json) 与 [Zephyr 目标](../../platform/targets/zephyr-native.json)。

## 复建宿主依赖与适用范围

上述发行宿主使用各框架清单中的原始 PyPI 文件。准备脚本按固定 HTTPS 地址下载并逐件校验 SHA-256，保存到 SDK 目录的 `python-archives/`。接着在关闭 pip 索引的临时环境中安装固定的 pip 26.3 和构建工具、将源归档构建成 wheel，再安装到目标 venv。最后检查实际包名、版本的完整集合、包间依赖及原生 SDK 的约束。其他宿主组合沿用 SDK 对该主机的依赖选择。[Zephyr 输入](../../engineering/ci/ci/zephyr-python312-ubuntu24.txt) · [ESP-IDF 输入](../../engineering/ci/ci/esp-idf-python312-ubuntu24.txt) · [构建工具](../../engineering/ci/ci/wheel-build-python312-ubuntu24.txt)

离线复装时，预置 SDK 和工具链，并将构建工具及相应框架的原始 wheel、源归档放入本地目录。从包含这些文件的机器运行 `PIP_NO_INDEX=1 PIP_FIND_LINKS=/path/to/archives bash engineering/ci/ci/native-environment.sh zephyr "$sdk"`。缺件或校验失败时脚本退出。`v0.4.0` 的历史复建使用对应标签及其已有记录，历史回执保留原依赖身份。

ESP-IDF v5.4.2 的宿主约束保留 `cryptography 44.0.3`、`ecdsa 0.19.2` 和 `urllib3 1.26.20`。已知受影响功能包括部分证书及密文处理、P-256 私钥签名以及部分 HTTP 场景。此模型运行本仓已固定的工程与输入，禁用 IDF 组件管理，托管运行使用只读仓库权限。涉及外部网络输入或生产密钥的用途需由产品安全负责人另审。SDK 维护者负责在上游约束允许后迁移依赖并重跑两个原生模型与两条独立发行构建。相关公告按所用版本复核。[PyCA 公告](https://osv.dev/vulnerability/GHSA-537c-gmf6-5ccf) · [python-ecdsa 公告](https://osv.dev/vulnerability/GHSA-wj6h-64fc-37mp) · [urllib3 公告](https://osv.dev/vulnerability/GHSA-8988-9cw3-xx77)
