# XP-021 工程验证记录

本次在 Espressif ESP32-S3 QEMU（模拟芯片 revision v0.3）及 2 MiB 持久文件 Flash 上运行三份 ESP-IDF 应用。构建目标为 esp32s3。物理模组、PCB 修订、生产公钥和 eFuse 状态待现场确认。真实重启与掉电验收属于 XP-021/XP-022 的现场部分。

设备在签名缺失时拒绝新镜像；成功试启动并确认 ota_1；随后拒绝另一份签名正确但健康检查失败的 ota_0。换一个全新 QEMU 进程、使用原有 Flash 冷启动时，ota_1 仍为 VALID。两份 otadata 的 CRC 与实际槽位字节均由主机独立读回，预留区保持全 0xff。临时测试签名私钥已在构建脚本退出时删除。原始 UART 日志中包含故意注入的缺签错误和模型启动时的校准提示。[逐步结果](qemu.txt) · [公开签名身份与镜像 SHA-256](manifest.json) · [独立验签](host-signatures.txt) · [构建与复测](../../ports/esp32s3/ota/README.md)

工具链为 Xtensa ESP GCC esp-14.2.0_20241119，发行归档 SHA-256 为 `e3e6dcf3d275c3c9ab0e4c8a9d93fd10e7efc035d435460576c9d95b4140c676`。SBOM 工具未自动识别本地解包的工具链，以上记录补充其身份。QEMU 归档 SHA-256 为 `fbc3bffa9fa71192847969a627a584aabe2e86d85bed4902a096ff06c2b8a815`。ESP-IDF v5.4.2 对应提交 `f5c3654a1c2d2a01f7f67def7a0dc48e691f63c0`。[IDF SDK](https://github.com/espressif/esp-idf/tree/f5c3654a1c2d2a01f7f67def7a0dc48e691f63c0) · [Espressif QEMU](https://github.com/espressif/qemu/releases/tag/esp-develop-9.2.2-20261109)

早期试验中，旧版 9.0.0 模型未完成硬件 SHA/GDMA 路径，新工程选择 IDF 软件 SHA-256 并继续使用 RSA/PSS 验证。默认 3584 字节主任务栈的试验也未通过全流程，最终构建配置 16 KiB。确认版和基础版执行签名验证后，任务栈最小剩余量分别为 12028 和 12476 字节，属于该次模型运行的观测量。签发测试使用的随机工程身份、RSA 签名随机盐会影响重新构建的文件摘要。用于复跑归档工件时，以本次 manifest 为准。
