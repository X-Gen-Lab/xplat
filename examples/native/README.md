# 通过原生 SDK 构建并执行产品

| 工程 | 原生 SDK 与执行环境 | 本例实际观察 |
| --- | --- | --- |
| `zephyr` | Zephyr v4.2.0，`native_sim/native/64`，Linux x86-64 | 真实 Zephyr 内核运行 XPlat Link v1 解码器，校验载荷三个字节后打印 `XPlat native received abc` 并退出 |
| `esp32s3` | ESP-IDF v5.4.2，ESP32-S3，Espressif QEMU | 编译现有网关、启动引导和分区表，在模拟 UART 重放五组冻结向量，包含坏 CRC 的无回复时限 |

两个仓外示例使用同一组组件清单。XPlat 解析并快照可达的应用和组件源码，将源码、头文件搜索路径及配置交给 CMake。原生 SDK 负责启动、内核和驱动。Zephyr 启动标识取 SDK 提交的前 12 位。ESP-IDF 从应用组件取得产品版本，生成配置中的 SDK 版本与产品版本入锁。Backend 核对 SDK 提交、子模块状态、本机工具摘要、Python 包版本清单摘要、Kconfig 结果及实际编译单元，构建后从 Ninja 读取编译器记录的头文件依赖。声明的 SDK 必须是干净的 Git checkout。

两条路径都通过模型执行验收。Zephyr 记录宿主模拟器可执行文件大小，ESP32-S3 记录应用镜像长度。实板中断延迟、DMA 电气行为、运行栈峰值和量产资格需要对应的实物测试。产品声明的静态 RAM 限额在本后端取得度量前会被拒绝。

## 从空目录复验

在 XPlat 工作树根目录执行，主机需要 Linux x86-64、Git、GCC、binutils、Python 3.12（含 venv）、unzip、tar 和 curl。首次准备依赖需要访问对应上游。Espressif 模型还使用系统 SDL2 和 libslirp 运行库。两个 SDK 使用单独的环境目录及锁。

```sh
sdk=$(mktemp -d)
work=$(mktemp -d)
bash tools/ci/native-environment.sh zephyr "$sdk"
. "$sdk/environment"
cp -R examples/native/zephyr "$work/consumer"
python3 xplat.py configure --project "$work/consumer/project.json" --out-dir "$work/result"
python3 xplat.py simulate --locked --project "$work/consumer/project.json" --out-dir "$work/result"
cat "$work/result/current/test-result.json"
```

在新 shell 中将准备命令的参数换成 `esp-idf`，示例目录换成 `examples/native/esp32s3`，即可运行 ESP32-S3。CI 将 SDK 重定位到第二个目录，为每种框架在两个独立产品目录各构建和执行一次，并逐文件比较完整输出。第二份 Zephyr 同时取回上游标签并验证其指向约定提交。链接图将本机的 SDK、工具链与工作目录前缀映射为固定路径，保留地址、符号和目标文件信息。Zephyr 还实际编译一个引用外部未声明头文件的应用，检查发布入口拒绝该产物。各次产物中的 `platform.lock`、`build-ir.json`、`resources.json`、`test-result.json` 和 `manifest.json` 可用于核对输入、结果和镜像摘要。ESP32-S3 的工件还包含 `app.bin`、`bootloader.bin`、`partition-table.bin` 及其烧写偏移。

首次引入的源码必须声明在组件或目标中。ESP-IDF 本例的 `sdkconfig.defaults` 固定可复现构建选项，直接依赖的原生组件由 `config.requires` 指定。Zephyr 由应用的 Kconfig 和目标 board 选择内核功能。平台级接入边界及测试输入可查阅 [ESP32-S3 目标](../../hardware/targets/esp32s3-idf.json) 与 [Zephyr 目标](../../hardware/targets/zephyr-native.json)。
