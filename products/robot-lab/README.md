# 四板产品工程

一个 `product.json` 描述四个逻辑节点和各自的工程、镜像、执行域、板及修订。remote 使用 AVR 裸机；controller 在 STM32G474 上运行 FreeRTOS，依赖 remote 的构建顺序；同型号的 power-io 节点运行裸机双 UART；sensor 检查 AT89S52 的 CODE/IRAM/XRAM。各自的执行回执分别记录通信向量、UART 观测或内存状态。四个回执涵盖分别执行的固件。多节点互联的总线场景另见 [通信仿真](../../tests/system/models/update/)。

从任意工作目录使用已安装的 CLI。四板构建需要 GNU AVR、GNU Arm、SDCC、simavr、Renode、uCsim，具体版本可查看各镜像的锁。Linux Host 可在其他配置中作为产品成员。

```sh
xplat init field-robot --template robot
cd field-robot
xplat configure --product product.json --out-dir out
xplat build --product product.json --out-dir out --locked
xplat test --product product.json --out-dir out --locked
xplat package --product product.json --out-dir out --locked
archive=$(python3 -c 'import json; p = json.load(open("product.json")); print("out/{}-{}.zip".format(p["id"], p["version"]))')
xplat verify --product product.json --out-dir out --archive "$archive"
```

每个节点提供一个或多个命名镜像。路径相对于产品文件；`@xplat/` 引用已安装的只读 SDK。相同节点可以有 Boot 和 App 两个不同名字的镜像，板和修订须一致。候选锁由全部镜像的 IR、工具和输入摘要确定。改动源码后重新 configure 和 test。重测开始即撤销候选的旧回执；全部成员通过且映像摘要相符才发布 ZIP。失败保留上一代发布包及其独立回执。

交付给其他团队时，将 ZIP 和从发布渠道取得的 SHA-256 一并交付。在没有工程源码、编译器和本地构建目录的机器上，将 `RECEIVED_ARCHIVE` 设为收到的 ZIP 路径，用包内的产品描述核验全部成员。

```sh
unzip -p "$RECEIVED_ARCHIVE" product.json > product.json
xplat verify --product product.json --archive "$RECEIVED_ARCHIVE" --sha256 "$TRUSTED_SHA256"
```

包中 `product.lock` 固定依赖顺序和每个镜像摘要，`inventory.json` 将执行回执关联到固件，`images/<id>/` 保存可执行文件、链接图、资源及实际构建输入。镜像的可烧录格式随目标变化。该工程只有软件执行证据，实板供电、通信时序、调试授权和量产资格按具体产品验收。

产品维护者在 `notices` 中登记随固件交付的声明。键是 ZIP 内 `notices/` 下的文件名，值可指向产品工程文件或已安装的 `@xplat/` 文件。configure 冻结正文摘要，package 随固件写入原文。打包时从选中的归档 SHA-256 和成员、链接图及运行库锁检查已登记的 FreeRTOS、avr-libc、GCC 与 SDCC 通知。缺件或同名异文会报出镜像及所需文件。仓外工程使用相同检查，新加入或更换的第三方输入仍需评审其条款和相应通知。[已评审源码归档](../../licenses/source-archive-notices.json)

同一归档中的端口可能适用不同条款。使用已登记归档的新成员时，先按成员原文补充已评审的通知映射，再打包。例如，G474 目前使用的 24 份 FreeRTOS 源码及头文件共享 Amazon 的 MIT 权利声明。独立 verify 使用交付包、产品描述及可信摘要，依照所用 XPlat 版本内置的通知原文核验 v2 产品锁。v1 历史包沿用当时的完整性契约。XPlat 自有代码的公开发行和下游使用范围见[分发授权](../../host/packaging/README.md)。
