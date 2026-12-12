# 在 ESP-IDF 中使用 XPlat 组件

此包供内部软件评估。先按交付清单核对 ZIP 的 SHA-256，再解压到空目录。保持 `components/` 的层次和文件名。组件与示例可直接由 ESP-IDF 构建，无需 XPlat 源码、Python 包或 SDK 注册表。

## 在空目录验证

以下命令从解压根目录执行，使用 Linux x86-64 和已激活的 ESP-IDF 5.5.6 环境。确认 `IDF_PATH` 指向该 SDK，`python`、CMake、Ninja 与 RISC-V 工具来自相应环境。示例固定 ESP32-C3，在本地编译，无需连接开发板。

```sh
set -eu
python - <<'PY'
from hashlib import sha256
import json
from pathlib import Path

base = Path("components")
inventory = base / "xplat-components.json"
expected = json.loads(inventory.read_text())["files"]
actual = {p.relative_to(base).as_posix(): sha256(p.read_bytes()).hexdigest()
          for p in base.rglob("*") if p.is_file() and p != inventory}
if actual != expected:
    raise SystemExit("component inventory differs")
print("Verified", len(actual), "files")
PY

export IDF_COMPONENT_MANAGER=0
export SOURCE_DATE_EPOCH=315532800
cmake -S . -B build -GNinja -DIDF_TARGET=esp32c3 -DPYTHON="$(command -v python)" \
    -DCCACHE_ENABLE=0 -DPROJECT_VER=0.6.0 -DCMAKE_EXPORT_COMPILE_COMMANDS=ON
cmake --build build --parallel 2
riscv32-esp-elf-nm --defined-only build/xplat_consumer.elf | grep xplat_link_encode
```

核对 `build/compile_commands.json` 中的 `frame.cpp`、`xplat_link.c` 和 `link_packet.c`。C++ 应用通过 C 语言链接调用编解码器。链接产生 `build/xplat_consumer.elf`、`build/xplat_consumer.map` 和 `build/xplat_consumer.bin`。程序对含转义字节的载荷编码、逐字节解析并比较原文，成功时输出 `XPLAT PASS` 及长度。构建完成只证明编译和链接成功。

## 接入现有工程

1. 保留现有工程的入口、目标选择、硬件配置与分区表。选择空组件目录解压本包，避免覆盖同名组件。在现有工程的 `project.cmake` 引用之前加入 `list(APPEND EXTRA_COMPONENT_DIRS "/absolute/path/to/unpacked/components")`，将路径替换为实际解压位置。
2. 为使用编解码器的组件在 `idf_component_register(...)` 的 `PRIV_REQUIRES` 中加入 `xp_link_codec`。若公共头对外暴露编解码器类型，将依赖置于 `REQUIRES`。参考随包 `main/` 下的 CMake 声明和 C++ 示例，无需复制示例入口。
3. 保留 `xp_contract_io`、`xp_contract_core` 与 `xp_foundation_crc16` 等传递依赖。每个组件目录的 `CMakeLists.txt` 指定源文件和包含路径。避免重复添加 `tree/` 下的源文件。清理原构建缓存后重新配置，在链接映射中检查来源。

组件目录还包含时间、执行、基础编码和连接服务模块。实际编译集合由工程依赖决定。独立示例只验证链路编解码器及其依赖。许可状态见 `components/xplat-components.json`，对外分发和生产使用需另行审查授权。
