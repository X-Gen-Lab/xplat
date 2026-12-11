# XP-011 工程目标锁与烧录入口

本工程登记 Linux x86-64/GCC、ATmega328P 16 MHz/AVR-GCC、NUCLEO-G474RE/Arm GNU 裸机及 FreeRTOS 四种构建身份。板修订 `contract-v1` 指仓库中参考设计的配置契约，量产时的板卡序列号和 PCB 修订须由工位采集。三个有运行适配器的组合可以追加 `--runtime` 选择 XP-012 的流式应用。同一 G474 板的两种执行环境由目标 ID 明确区分。

| 目标 | 默认演示产物 | 运行适配器产物 |
|---|---|---|
| `host` | `host-demo`（ELF）、`host.map` | `linux-event-loop`（ELF）、对应 map |
| `avr` | `link-echo.elf/.hex/.map` | `avr.elf/.hex/.map` |
| `g474-bare` | `app.elf/.bin`、`link.map` | 仅登记默认演示 |
| `g474-freertos` | `app.elf/.bin`、`link.map` | `g474.elf/.bin/.map` |

## 从干净输出恢复

使用含 Python、GNU Make 和相应编译器的 Linux 开发机。将各工具链 bin 目录加入 PATH。G474 的 newlib 头文件如分离安装，可设 `CPPFLAGS=-I/path/to/newlib`。内核由仓内上游归档恢复，SHA-256 校验后只复制实际后端及内核所需源码。设置 `KERNEL=/absolute/path` 时，该目录的选定源码必须与归档内容一致。G474 工具可用 `CROSS` 更换前缀，AVR 可用 `AVR_CC`、`AVR_SIZE`、`AVR_OBJCOPY` 映射已安装工具。

```sh
python3 xplat.py configure --target g474-freertos --board nucleo-g474re --revision contract-v1 --out-dir build/first
python3 xplat.py build --target g474-freertos --locked --out-dir build/first
python3 xplat.py restore --lock build/first/target.lock --out-dir build/clean
```

`configure --target` 在临时区实际编译、链接，记录用于复核的产物摘要，成功后原子写入 `target.lock`。构建和恢复均从独立临时源码和独立编译目录启动，校验完成后发布到 `current/`。从归档锁恢复时，另一份 checkout 需具备同版本源码、依赖归档和工具链；锁记录输入身份，不包含工具本体。变更源码或工具后用 `configure` 建立新的候选锁。带 `--target host` 的默认演示沿用原有 Host 配置与能力目录解析，支持 `--project FILE`。省略目标的 Host 四条命令以及 `cross-build` 仍可按现有工程手册运行。

锁记录实际 GCC triple、驱动与内部 cc1/汇编器/链接器/collect2 摘要、GNU Make、objcopy 和 size 等所用工具、后端与源码摘要、预处理器实际读取的外部头文件、映射文件列出的外部链接输入和最终产物摘要。Makefile 及构建工具源码均纳入输入。实体锁、证据、输出目录和提交编号均不参与锁自身计算。实际工具链安装布局有可能出现在 GNU ld 原始 map 中，因此跨开发机复现还需兼容的系统头文件、运行库和工具链布局。更换构建目录和源码 checkout 路径的重放由验证脚本实际执行。

同一输出目录由 Linux 文件锁串行写入。已验证的一代产物以内容摘要命名，`current` 通过一次符号链接切换完成发布。需要同时读取多个文件的消费者应先解析一次 `current` 到物理目录，再读取其中的锁与工件。校验或工具失败会返回非零，已有一代产物仍可读取。新 generation 按需清理应由明确的归档策略执行。

## 烧录计划与执行接线

命令默认输出 JSON，包括目标身份、已验证的镜像 SHA-256、工作目录及逐项参数。以下参数示范用测试探针序列号。实际部署时，维护者要按板卡接线和工位库存填写真实序列号。

```sh
python3 xplat.py flash --target avr --board atmega328p-16mhz-ref --revision contract-v1 \
  --from-dir build/avr --programmer atmelice_isp --device usb:TESTONLY
python3 xplat.py flash --target g474-freertos --board nucleo-g474re --revision contract-v1 \
  --from-dir build/clean --programmer stlink --device 000000000000000000000001
```

验证板型、修订、执行环境、变体、generation 身份与镜像摘要后，明确传 `--execute` 才会调用对应烧录器。运行适配器的镜像须同时传 `--runtime`。AVR 使用 avrdude 的 ATmega328P ISP Flash 写入及默认校验；G474 使用 OpenOCD 的 ST-Link、stm32g4x 配置和校验/复位流程。工具故障返回非零。单元测试用参数记录程序覆盖两个执行分支，实板连接、芯片识别、真实烧写、复位后的串口和工位安全流程需另留台架证据。历史已签封包与当前工程 generation 的摘要分别管理。

## 验证与证据

```sh
python3 -m unittest discover -s tests -p test_locked_targets.py -v
python3 engineering/history/replay_targets.py --evidence build/verification/targets --assets build/assets/targets --runtime
```

脚本先由当前源树配置并锁定构建，再复制一份干净源码至另一目录，携带同一把锁恢复，逐文件读取比较输出。每一行归档锁、构建日志、重放记录、输出摘要及适用的烧录计划。传 `--runtime` 时共覆盖七个目标与变体组合。资产目录保存实际镜像和 map，可在交付时单独打包。
