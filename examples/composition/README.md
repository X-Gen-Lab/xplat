# 用外部产品组件组装固件

`app/main.c` 读取 `telemetry.reading` 计算的校验值。该组件定义一个四字节的传感器记录，依次以小端序编码传感器 ID 和读数。例中两个字段为 `0x1234` 和 `0x7e01`，线上字节为 `34 12 01 7e`，CRC-16/IBM-3740 的结果为 `0xe3b3`。记录格式属于本示例，应用与传感器记录组件均可位于 SDK 仓库之外。

`telemetry/component.json` 依赖 `contract.crc16` 的公共头文件，并声明需要 `checksum.crc16` 的第 1 版契约。产品清单 `project.json` 选择 `crc.bitwise`。链接时由选中的 Provider 提供 `xplat_checksum_crc16_update` 函数。还可以把该清单中的值改为 `crc.nibble`，其余源文件和契约保持一致。后者使用 16 项的只读表，在经典 AVR 上默认会占用 32 字节 SRAM 存放表，Nano 策略会拒绝这项配置。

## 运行 Host 产品

从仓库根目录执行以下命令。可将整个示例复制到外部目录并把 `--project` 改为副本中的文件。清单内的相对路径以该文件所在目录为基准，`@xplat/` 从平台根目录解析。

```sh
python3 xplat.py configure --project examples/composition/project.json --out-dir build/composition-host
python3 xplat.py build --project examples/composition/project.json --out-dir build/composition-host --locked
build/composition-host/current/app.elf
```

Host 应用在 CRC 命中预期值时返回 0。两种实现共享一组独立的 C99 契约测试，覆盖 `123456789 → 0x29b1` 的每一个分段位置、空输入、指针错误、独立寄存器及含全部 256 种字节值的二进制输入。另一个测试在仓库外构建同一产品的两种配置，运行后检查 ELF 中的实现符号及查找表。

```sh
python3 -m unittest discover -s tests -t . -p test_composition_examples.py -v
```

## 在 MCU 指令模型中运行

从仓库根目录开始。将 `avr-gcc` 或 `arm-none-eabi-gcc` 及其相应的 Binutils 放入 PATH。使用同一个产品清单和应用源码，只覆盖目标及资源档位。

```sh
python3 xplat.py configure --project examples/composition/project.json --target avr --profile nano --out-dir build/composition-avr
python3 xplat.py build --project examples/composition/project.json --target avr --profile nano --out-dir build/composition-avr --locked

python3 xplat.py configure --project examples/composition/project.json --target g474-bare --profile standard --out-dir build/composition-g474
python3 xplat.py build --project examples/composition/project.json --target g474-bare --profile standard --out-dir build/composition-g474 --locked
```

ATmega328P 使用 simavr 1.6 的开发头文件和主机库。以下命令适用于 Debian 的 libsimavr-dev 安装布局。

```sh
cc -std=c99 -O2 -I/usr/include/simavr examples/composition/checks/avr.c -lsimavr -o build/composition-avr/check-model
build/composition-avr/check-model build/composition-avr/current/app.elf
```

Nucleo-G474RE 使用仓库内的 Cortex-M4 平台描述和 Renode 1.17.1，可用 `--renode` 指定可执行文件。

```sh
python3 examples/composition/checks/g474.py build/composition-g474/current/app.elf --board platform/ports/g474/simulation/nucleo-g474re.repl
```

两个探针都运行产出的 ELF，从目标 SRAM 的 `xplat_example_complete` 和 `xplat_example_crc` 读取结果，仅在完成标志为 1、CRC 为 `0xe3b3` 时成功。模拟记录提供启动与计算的执行证据，实物 HIL 结果另行登记。

在 ATmega328P、AVR-GCC 14.2.0、`-Os` 下，按 `avr-objdump -h` 的装载地址和运行地址统计，本示例得到以下结果。Flash 包含初始化数据的装载副本，静态 SRAM 包含 `.data` 和 `.bss`，运行栈另计。

| Provider | 代码段 | 初始化数据段 | 零初始化数据段 | Flash 合计 | 静态 SRAM 合计 |
| --- | ---: | ---: | ---: | ---: | ---: |
| `crc.bitwise` | 350 B | 0 B | 3 B | 350 B | 3 B |
| `crc.nibble` | 434 B | 32 B | 3 B | 466 B | 35 B |
