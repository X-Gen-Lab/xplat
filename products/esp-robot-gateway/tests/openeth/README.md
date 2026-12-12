# OpenETH 与 TLS 断线恢复

本目录为独立验收夹具。配合已准备好的 XPlat 源码树、IDF 5.5.6、Espressif Xtensa QEMU 9.2.2、OpenSSL、CMake 和 Ninja 使用。首次安装 Python 依赖需要网络。测试只使用本机回环，AMQTT 的 TLS 监听器允许本机匿名订阅。临时工作目录中生成测试身份，测试结束后自动清理。

从源码根目录运行，`FIXTURE` 指向本目录的绝对路径，`S3_ROM` 指向与模拟器匹配的 esp32s3_rev0_rom.bin。先使 IDF 原生环境生效，再用独立 Python 环境运行夹具，保留命令搜索路径中的 IDF 解释器。

```bash
CLIENT=$(mktemp -d)
python3 -m venv "$CLIENT"
"$CLIENT/bin/python" -m pip install amqtt==0.11.3 paho-mqtt==2.1.0
"$CLIENT/bin/python" "$FIXTURE/openeth.py" --root "$PWD" \
    --qemu "$(command -v qemu-system-xtensa)" --rom "$S3_ROM"
```

原生 CMake 消费者直接编译仓库的连接状态机和 ESP 网络 Provider。仅模型使用 OpenETH，DHCP 取得地址后访问 QEMU 用户网络的本机回环别名 10.0.2.2。第一台临时 TLS 服务端使用名称匹配但不受信任的证书，固件应连续两次拒绝连接。随后从同一固件开启新模型，使用受信任测试证书。独立订阅者和 UDP 接收方必须各自收到 round-1。停止代理后，固件应拒绝新的 MQTT 入队，并通过独立的 IPv4 UDP 传递 offline。恢复代理后，两端都必须收到 round-2。固件随后连续两次停止服务，再重新启动，确认计数器重置并交付 round-3。模型串口还必须观测到三次证书验证、一次断线和 Recovery PASS。

测试用动态端口、时间和 CA 导致按次构建的二进制散列不同。实际验证范围为 ESP-MQTT、TLS、QoS 1、UDP 和 IPv4 单播，未使用生产身份、Wi-Fi、物理网卡或外部网络服务。QEMU OpenETH 不支持多播过滤，IDF 在添加和移除多播过滤器时可能报告相关日志。
