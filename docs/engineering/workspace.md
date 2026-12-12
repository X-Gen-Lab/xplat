# 创建工作区与调试参考板

将下例的 `/abs/xplat.py` 替换为检出仓库中 CLI 的绝对路径。Host 样例依赖 Linux x86-64、Python 3.10+、GNU Make 和 GCC。

```sh
python3 /abs/xplat.py init ./robot-lab --name robot-lab
cd ./robot-lab
python3 /abs/xplat.py configure
python3 /abs/xplat.py build --locked
python3 /abs/xplat.py test --locked
```

`init [DIR] [--name NAME]` 创建 `project.json`。在该项目目录运行命令会使用本项目配置，将 Host 可执行文件和锁写入 `build/host/`。更改配置后重新执行 `configure` 并核对锁的差异。从其他目录操作时可以用 `--project /path/to/project.json` 明确选择项目，也可以用 `--out-dir /path/to/build` 明确指定输出目录。

```sh
python3 /abs/xplat.py board list
python3 /abs/xplat.py target list
python3 /abs/xplat.py doctor --target host
python3 /abs/xplat.py doctor --target avr
python3 /abs/xplat.py doctor --target g474-bare
python3 /abs/xplat.py doctor --target g474-freertos
python3 /abs/xplat.py doctor --target esp32s3
```

目标列表标识软件和工具链组合，板列表标识工程参考板。doctor 从运行命令的环境检查开发工具。ESP32-S3 端口由 ESP-IDF 管理启动、FreeRTOS、构建及探针服务；先激活对应版本的 IDF 环境，再执行该目标的检查。

## G474 的 ST-LINK 调试

需要 NUCLEO-G474RE、已获准访问的 ST-LINK/SWD、OpenOCD 的 ST-LINK 和 STM32G4 配置、Arm GDB，以及板上镜像对应的 ELF。源码级断点还需要保留调试信息。在终端一设置 `PROBE_SERIAL` 为实际探针序列号，启动服务。

```sh
openocd -f interface/stlink.cfg -c "adapter serial $PROBE_SERIAL" -f target/stm32g4x.cfg
```

终端二使用本次构建的 ELF，连接探针并在复位后停到 main。以下命令会暂停和复位目标。

```sh
arm-none-eabi-gdb /path/to/app.elf -ex 'target extended-remote localhost:3333' \
  -ex 'monitor reset halt' -ex 'break main' -ex continue
```

## ESP32-S3 的 USB-JTAG 调试

需要 ESP-IDF v5.4.2、配套 Espressif OpenOCD、Xtensa GDB、可用的 USB-JTAG 接口和对应主机 USB 权限。对于内建 USB-JTAG 的参考接线，将调试主机连接到板上原生 USB 端口。两个终端均从检出仓库的 `platform/ports/esp32s3` 目录运行，并先执行 `. "$IDF_PATH/export.sh"`。首次为干净工程构建时执行 `idf.py set-target esp32s3` 和 `idf.py build`，随后使用与板上镜像匹配的构建目录。

```sh
# 终端一
openocd -f board/esp32s3-builtin.cfg
# 终端二
idf.py gdb
```

GDB 中可以用 `break app_main`、`monitor reset halt` 和 `continue` 观察应用入口。两条实板调试流程仍待在登记的板修订、探针及固件上实测。[G474 端口](../../examples/hardware/g474-link/README.md) · [ESP32-S3 端口](../../examples/native/esp32s3/idf/README.md)
