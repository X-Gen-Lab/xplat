# XP-029 仓外组件静态组合执行记录

同一份传感器记录组件将 `0x1234`、`0x7e01` 编码成 `34 12 01 7e`，交给清单指定的 CRC-16/IBM-3740 Provider。业务预期值为 `0xe3b3`。每个配置分别执行 `configure` 和 `build --locked`。同一台 Linux x86-64 主机在两个新目录中重建，六组 ELF 的 SHA-256 逐项一致。[示例源码、清单与契约测试入口](../../examples/composition/README.md)

| 目标 | Profile | Provider | 执行结果 | app.elf SHA-256 |
| --- | --- | --- | --- | --- |
| Linux x86-64 | Host | crc.bitwise | main 返回 0 | `081c3b0ff837804568cbaa25a4fceb831ec59837e7430dac4e92f14dc2f16952` |
| Linux x86-64 | Host | crc.nibble | main 返回 0 | `d8e0a1165934c092f0bd292f42b64c1dcde46022060796d92a7649fada7ef14e` |
| ATmega328P | Nano | crc.bitwise | complete=1，CRC=0xe3b3 | `2311b3fd6715a88d29c0de01016213738c75f8b24c1846e54e8bfb7f050aac75` |
| ATmega328P | Tiny | crc.nibble | complete=1，CRC=0xe3b3 | `4620960ef535a3e6381460bf607757da870bfbed1a4b227d0ee9745cd66147b5` |
| Nucleo-G474RE 裸机 | Standard | crc.bitwise | complete=1，CRC=0xe3b3 | `e7ccfcd9d5a0486115328ccd0312c0a1bcfefb08f78bdfd60bc463132581ed8a` |
| Nucleo-G474RE 裸机 | Standard | crc.nibble | complete=1，CRC=0xe3b3 | `dea7f2774f2458b981906ad2fe68452379aa4b993e6fd262db2fe55e3678be30` |

Host 工具为 Python 3.12.14、Debian GCC 14.2.0-19、GNU ld 2.44。AVR 使用 AVR-GCC 14.2.0、Binutils 2.43.90.20250122、simavr 1.6（Debian 1.6+dfsg-3+b3），模型频率 16 MHz。G474 使用 Arm GNU 12.2.1 20221205（12.2.rel1）、Binutils 2.40、Renode 1.17.1（e91f8232b）。Renode 加载仓库内的板级描述，在模型运行 5 ms 后读取 SRAM 符号。[G474 模型](../../ports/g474/simulation/nucleo-g474re.repl)

`nm -S` 显示每个 ELF 都只定义一份 `xplat_checksum_crc16_update`，三个 nibble 产物都带 32 B 的 `crc16_nibbles` 表，三个 bitwise 产物均无此表。在 simavr 中，从复位到观测到完成标志分别经过 567 和 790 个模型周期，包含启动和初始化。下面按实际 ELF 节的运行及装载地址统计 AVR 使用量，静态 SRAM 不含栈。

| Provider | .text | .data | .bss | Flash（.text + .data 初值） | 静态 SRAM（.data + .bss） |
| --- | ---: | ---: | ---: | ---: | ---: |
| crc.bitwise | 350 B | 0 B | 3 B | 350 B | 3 B |
| crc.nibble | 434 B | 32 B | 3 B | 466 B | 35 B |

**实物 HIL 待验。** 当前无实物台架。MCU 行记录的是模型执行与 SRAM 观测。板级启动、电气特性及真实时序仍待实测。

## 复跑六组配置

在仓库根目录用 Bash 执行。将上述交叉编译器及配套 Binutils、Renode 放入 PATH，并安装 libsimavr-dev。命令会建立两个仓外工程。独立 C99 契约测试还验证标准向量 `31 32 33 34 35 36 37 38 39 → 0x29b1` 的每个切分位置及所有 256 个字节顺序输入的 `0x3fbd` 结果。

```bash
set -eu
work_xp029=$(mktemp -d)
cc -std=c99 -O2 -I/usr/include/simavr examples/composition/checks/avr.c -lsimavr -o "$work_xp029/check-avr"
python3 -m unittest discover -s tests -p test_composition_examples.py

for provider in bitwise nibble; do
    project_dir="$work_xp029/product-$provider"
    cp -R examples/composition "$project_dir"
    python3 - "$project_dir/project.json" "$provider" <<'PY'
import json
import sys
from pathlib import Path
path = Path(sys.argv[1])
project = json.loads(path.read_bytes())
project["providers"]["checksum.crc16"] = "crc." + sys.argv[2]
path.write_text(json.dumps(project, indent=2) + "\n")
PY
    avr_profile=nano
    if [ "$provider" = nibble ]; then avr_profile=tiny; fi
    for pair in 'host host' "avr $avr_profile" 'g474-bare standard'; do
        read -r target profile <<< "$pair"
        out="$work_xp029/$target-$provider"
        options=(--project "$project_dir/project.json" --target "$target" --profile "$profile" --out-dir "$out")
        python3 xplat.py configure "${options[@]}"
        python3 xplat.py build "${options[@]}" --locked
        elf="$out/current/app.elf"
        sha256sum "$elf"
        case "$target" in
            host) "$elf"; nm_tool=nm ;;
            avr) "$work_xp029/check-avr" "$elf"; avr-objdump -h "$elf"; nm_tool=avr-nm ;;
            g474-bare)
                python3 examples/composition/checks/g474.py "$elf" --board ports/g474/simulation/nucleo-g474re.repl
                nm_tool=arm-none-eabi-nm ;;
        esac
        "$nm_tool" -S "$elf" | awk '$NF == "xplat_checksum_crc16_update" || $NF == "crc16_nibbles"'
    done
done
```
