# ESP32-S3 原生工程

本工程向 ESP-IDF 注册两个组件。xplat_link 直接引用仓库 Link 和 CRC 组件的公共头与 Link 的 C99 实现，main 中的 app_main 在 IDF 主任务中等待 UART1 数据，收到完整、CRC 正确的帧后原样回送载荷。该实例上限为 32 octet，过长帧或坏帧被丢弃，遇到帧边界后可继续接收。由 IDF 提供启动、FreeRTOS、UART 驱动、分区生成与烧写。驱动安装使用 IDF 的内存管理。

## 目标和接线

目标配置为 ESP32-S3-DevKitC-1（ESP32-S3-WROOM-1），ESP-IDF 基准版本 v5.4.2。该构建采用默认 2 MB 逻辑 Flash 布局、DIO 80 MHz，不使用 PSRAM。实板模组的实际容量、Flash 模式和板修订须核对。业务链路使用 UART1，115200 baud，8N1，无流控。将板上 GPIO17（TX）接 3.3 V USB-UART 适配器 RX，GPIO18（RX）接适配器 TX，两者共地，以开发板 USB 接口供电。开发板板载 USB-UART 接口用于下载和系统日志，外接适配器专用于业务链路。自定义板需确认这两个引脚均引出并可独占。

## 原生构建和上板

在已安装 v5.4.2 的环境执行。下列工作目录为仓库根下的 examples/native/esp32s3/idf，set-target 会重建当前项目的 IDF 配置，首次执行使用干净目录。

```sh
cd examples/native/esp32s3/idf
. "$IDF_PATH/export.sh"
idf.py --version
idf.py set-target esp32s3
idf.py build
idf.py size
idf.py -p /dev/ttyUSB0 flash monitor
```

将 /dev/ttyUSB0 替换为板载下载端口，退出 monitor 使用 Ctrl+]。下载工具按 build/flasher_args.json 的参数写入 IDF 生成的镜像。归档 sdkconfig、IDF Git 提交、工具版本、ELF/map、分区表以及下载记录，作为该板修订的证据。

## 协议互通检查

下面的探针在 IDF Python 环境中运行，使用 pyserial，业务适配器的端口按实际枚举替换。已知帧的三个载荷 octet 为 ASCII abc，CRC-16/CCITT-FALSE 覆盖长度和载荷，结果为 0x82CA。探针先发送坏 CRC 再发送合法帧，预期收到一次合法回显。在主机上先用同一核心编码该向量，可独立检查固定字节值。

```sh
python - /dev/ttyUSB1 <<'PY'
import sys
import serial

good = bytes.fromhex("7e 03 61 62 63 82 ca 7e")
bad = bytes.fromhex("7e 03 61 62 63 82 cb 7e")
with serial.Serial(sys.argv[1], 115200, timeout=1) as port:
    port.reset_input_buffer()
    port.write(bad + good)
    got = port.read(len(good) + 1)
    if got != good:
        raise SystemExit(f"unexpected wire bytes {got.hex()}")
    print(got.hex(" "))
PY
```

## 本次验证状态

ESP-IDF v5.4.2 与官方 Xtensa GCC 14.2.0 已实际编译链接本工程，生成 20,928 B Bootloader、3,072 B 分区表、206,016 B 应用镜像。完整镜像已在 Espressif QEMU 的 esp32s3 机型上从 Flash 启动；UART1 收到坏 CRC 后无回显，随后正确回显合法帧。已归档原生构建、内存分段、映像与 QEMU 记录。[目标证据](../../../../engineering/records/esp32s3/README.md)

装有 Espressif QEMU esp_develop_9.0.0_20240606 后，从仓库根目录执行回放：

```sh
python3 platform/providers/native/esp-idf/tests/qemu_probe.py --qemu qemu-system-xtensa \
  --evidence engineering/records/esp32s3
```

实板刷写、物理串口互通、真实栈堆峰值与现场 OTA 尚待验证。此开发工程采用 IDF 默认单应用分区。产品 OTA、安全启动与签名密钥配置需要单独实现和签收。

官方版本依据：[ESP-IDF v5.4.2 UART 接口](https://github.com/espressif/esp-idf/blob/v5.4.2/components/esp_driver_uart/include/driver/uart.h) · [ESP-IDF v5.4.2 构建系统](https://docs.espressif.com/projects/esp-idf/en/v5.4.2/esp32s3/api-guides/build-system.html) · [ESP32-S3-DevKitC-1 引脚定义](https://docs.espressif.com/projects/esp-dev-kits/en/latest/esp32s3/esp32-s3-devkitc-1/user_guide.html)
