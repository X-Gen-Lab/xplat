# 四板产品工程

一个 `product.json` 描述四个逻辑节点和各自的工程、镜像、执行域、板及修订。remote 使用 AVR 裸机；controller 在 STM32G474 上运行 FreeRTOS，依赖 remote 的构建顺序；同型号的 power-io 节点运行裸机双 UART；sensor 检查 AT89S52 的 CODE/IRAM/XRAM。各自的执行回执分别记录通信向量、UART 观测或内存状态。四个回执涵盖分别执行的固件。多节点互联的总线场景另见 [通信仿真](../../simulation/)。

从任意工作目录使用已安装的 CLI。四板构建需要 GNU AVR、GNU Arm、SDCC、simavr、Renode、uCsim，具体版本可查看各镜像的锁。Linux Host 可在其他配置中作为产品成员。

```sh
xplat init field-robot --template robot
cd field-robot
xplat configure --product product.json --out-dir out
xplat build --product product.json --out-dir out --locked
xplat test --product product.json --out-dir out --locked
xplat package --product product.json --out-dir out --locked
xplat verify --product product.json --out-dir out --archive out/field-robot-0.3.0.zip
```

每个节点提供一个或多个命名镜像。路径相对于产品文件；`@xplat/` 引用已安装的只读 SDK。相同节点可以有 Boot 和 App 两个不同名字的镜像，板和修订须一致。候选锁由全部镜像的 IR、工具和输入摘要确定。改动源码后重新 configure 和 test。重测开始即撤销候选的旧回执；全部成员通过且映像摘要相符才发布 ZIP。失败保留上一代发布包及其独立回执。

交付给其他团队时，将 ZIP 和从发布渠道取得的 SHA-256 一并交付。在没有工程源码、编译器和本地构建目录的机器上，用 ZIP 自带的产品描述核验全部成员。

```sh
unzip -p robot-lab-0.3.0.zip product.json > product.json
xplat verify --product product.json --archive robot-lab-0.3.0.zip --sha256 "$TRUSTED_SHA256"
```

包中 `product.lock` 固定依赖顺序和每个镜像摘要，`inventory.json` 将执行回执关联到固件，`images/<id>/` 保存可执行文件、链接图、资源及实际构建输入。镜像的可烧录格式随目标变化。该工程只有软件执行证据，实板供电、通信时序、调试授权和量产资格按具体产品验收。

产品维护者在可选的 `notices` 中登记随固件交付的声明。键是 ZIP 内 `notices/` 下的文件名，值可指向产品工程文件或已安装的 `@xplat/` 文件。configure 冻结正文摘要，package 随固件写入原文。独立 verify 只需要交付包、产品描述及可信摘要。本例包含该四板组合使用的 FreeRTOS、AVR、SDCC 和 GCC 声明。XPlat 自有源码的使用及再分发许可仍需取得权利人授权。
