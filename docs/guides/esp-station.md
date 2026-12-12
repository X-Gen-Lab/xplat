# ESP-IDF 工作站与 VS Code

本页以 Linux x86-64 上的 ESP32-C3 工程为例。先完成[离线安装与工程构建](sdk-install.md)，保留构建时的 SDK 注册路径或同一个供应商环境。工作站读取 `--out-dir` 指向的生成目录，核对当前镜像、冻结 IR、配置锁、SDK 有效配置、板载 Flash 容量、分区表、镜像偏移和每份载荷摘要。旧镜像与重新 configure 后的锁不一致时，应先重新构建并复核。

## 先检查计划

以下标识仅用于生成演示计划。实际操作前必须从资产清单、板卡标签及已授权的设备记录确认所选设备，替换示例中的端口、序列号和 MAC。每个命令均可用 `--help` 查看参数。

```sh
out="$PWD/build/esp32c3-idf"
xplat flash --out-dir "$out" --target esp32c3-idf \
    --port /dev/ttyTEST --device 02:00:00:00:00:01
xplat monitor --out-dir "$out" --target esp32c3-idf \
    --port /dev/ttyTEST --device LAB-USB-01 --baud 115200
xplat debug --out-dir "$out" --target esp32c3-idf \
    --device LAB-JTAG-01 --interface builtin --timeout 600
```

缺省只输出 `PLAN_ONLY`，不会打开串口或建立 JTAG 会话。先阅读 `operation` 中的板号、修订、目标、镜像代次、命令、工具与配置摘要，再核对 `current/flash-plan.json`。授权范围包含操作类型、设备、目标、镜像、超时及当前工作站代码。确认后给**同一条命令**追加 `--execute` 和人工复核过的 64 位 `sha256`。不要将计划输出自动传给执行命令。计划摘要用于绑定范围，操作者仍需具备设备权限及现场许可。

- **烧录**使用锁定的 esptool。在同一串口连接内核对 SoC 类型、基础 MAC、受保护状态和实际 Flash 容量。容量由 esptool 依据芯片 Flash ID 解析。无法识别、与板配置不符、ESP32 自定义 SPI 接线或受保护设备都会停止。写入按已核验的分区和偏移进行，可能替换现有应用与部分数据。生产签名、加密和硬件安全配置应另走授权流程。
- **串口监视**使用 ESP-IDF Monitor，以 USB 串口序列号核对端口归属，默认 115200 波特。启动时请求 `--no-reset`，关闭自动 GDB 和快捷构建入口。串口控制线仍可能随驱动打开而发生变化。终端输入会发送到设备。按 Monitor 输出的退出组合键正常结束。未能打开、端口重新分配或断开会判失败，重连前需重新核对设备。
- **调试**使用与 SDK 架构对应的 Espressif GDB 和 OpenOCD。选择 `builtin`、`ftdi` 或 `bridge`，并给出适配器序列号。内置 USB Serial/JTAG 仅适用于具有相应硬件、路由和官方配置的板。缺少 `board/<chip>-<interface>.cfg` 会在生成计划时报错。当前官方包中 ESP32、S2、C2 均没有 builtin 配置。ESP32 和 S2 也没有通用 ftdi 配置。选用 bridge 前应核对实际探针与接线。GDB 通过本地管道连接 OpenOCD，关闭对外 TCP 服务。连接成功才能进入受检查的调试会话。调试可能暂停目标，应先让业务处于允许暂停的状态。

执行前重新核对原生 SDK、工具链、Python 环境和依赖、工作站代码与操作专用工具。OpenOCD 还会核验板配置和脚本目录。串口路径或 JTAG 适配器序列号用于同一用户的互斥锁，不能防止其他工作站或其他用户访问物理设备。驱动权限不足时应由设备管理员配置相应串口或 USB 访问权限。

## 中断与回执

进入执行事务后，`<out-dir>/operations/*.json` 保存独立回执，包含开始与结束时间、计划及状态。计划失败发生在执行事务之前时只返回诊断。操作超时默认 300 秒，按 `Ctrl+C` 中断时清理子进程组。锁定环境检查耗时独立于供应商进程的超时限制。

|状态|处理方式|
|---|---|
|`STARTED`|仍在执行或进程异常终止。先确认进程和设备状态。|
|`FAILED`|检查端口、身份、容量、SDK 与工具摘要、连接或超时诊断。|
|`CANCELLED`|操作被中断。重新确认设备状态后再授权。|
|`COMPLETED`|供应商操作按预期退出。还需按项目要求另行验证实板功能。|

烧录被中断时可能已经写入部分数据，释放锁也不会自动回滚 Flash。记录保留设备标识与本地路径，公开前应审阅。无板测试覆盖了计划、拒绝条件、互斥和失败回执。GDB 本地拒绝连接测试验证失败退出，不能证明 JTAG、串口或烧录实板成功。

## 在 VS Code 的集成终端调试

从激活了 XPlat 及 SDK 注册路径的终端打开 `instrument` 工程。以下示例保存为 `.vscode/tasks.json`。两个任务均使用 process 类型，参数逐个传给已安装的 `xplat`。先执行 **ESP32-C3 debug plan**，复核后再执行 **ESP32-C3 GDB** 并分别输入同一序列号和已核对的摘要。保留任务终端与 GDB 交互。

```json
{
  "version": "2.0.0",
  "tasks": [
    {
      "label": "ESP32-C3 debug plan",
      "type": "process",
      "command": "xplat",
      "args": [
        "debug", "--target", "esp32c3-idf",
        "--out-dir", "${workspaceFolder}/build/esp32c3-idf",
        "--device", "${input:probe}", "--interface", "builtin", "--timeout", "600"
      ],
      "problemMatcher": []
    },
    {
      "label": "ESP32-C3 GDB",
      "type": "process",
      "command": "xplat",
      "args": [
        "debug", "--target", "esp32c3-idf",
        "--out-dir", "${workspaceFolder}/build/esp32c3-idf",
        "--device", "${input:probe}", "--interface", "builtin", "--timeout", "600",
        "--execute", "${input:reviewed}"
      ],
      "presentation": {"reveal": "always", "focus": true, "panel": "dedicated"},
      "problemMatcher": []
    }
  ],
  "inputs": [
    {"id": "probe", "type": "promptString", "description": "JTAG adapter serial"},
    {"id": "reviewed", "type": "promptString", "description": "Reviewed operation SHA-256"}
  ]
}
```

会话载入复制并校验后的 `app.elf`，可在 GDB 内用 `info files`、`info threads` 和 `bt` 查看符号与线程。对采用路径映射的工程，可在 GDB 中用 `set substitute-path /XPLAT/project /绝对路径/instrument` 关联当前源码。用 `detach` 后 `quit` 结束。该示例使用 VS Code 任务终端中的官方 GDB，未验证其他 IDE 插件、Windows 或 macOS 工作站。
