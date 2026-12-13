# STM32G474 独立 Boot/App 开发交付

## 当前开发交接

本目录的历史表格记录原始测试批次。旧版应用 ELF 的首个装载段覆盖 512 字节 UFI 头，仅供历史回放。当前入口为每次开发构建生成独立的测试材料，保留包内 UFI 与 ELF 的同批校验。分区由 update-layouts.json 决定，加载器只写明示的初始化字节，保留 mailbox。运行下列命令生成并核实同批交接包。

```sh
python3 examples/hardware/g474-boot/build.py --out build/g474-current
python3 examples/hardware/g474-boot/package.py --products build/g474-current/products --output build/g474-current/kit.zip
```

省略 `--products` 时会重新构建。不同开发密钥批次不能混用。软件模型只覆盖启动、协议和更新状态机，未核实实板写入。

本工程为 **NUCLEO-G474RE / STM32G474RET6 / g474-copy-v1** 构建独立 Boot、应用和恢复应用。交付的两个 UFI1 均使用本次生成的测试身份；用开发板参考料号和工程修订号 1 选择目标。Boot 使用单槽执行加暂存复制，支持 UART 维护。实体板修订、现场参数和生产签名公钥另行冻结。当前物理 HIL 状态为 `not_executed`。

## 交付文件与进入条件

| 文件 | 位置及大小 | 用途 |
|---|---|---|
| boot.bin、boot.elf、boot.map | 0x08000000，裸映像 28,144 B；预算 65,536 B | 含嵌入式开发公钥、签名校验、事务状态、UART 救援和 Cortex-M 跳转 |
| app.ufi、app.elf、app.map | 主槽 0x08010000，UFI1 为 22,784 B，payload 从 0x08010200 执行 | 1.1.0，组件 1，安全计数 6；启动后核对 mailbox 与 VTOR、校验 UFF1 已知帧、确认本次运行并在串口给出启动信息 |
| recovery.ufi、recovery.elf、recovery.map | 相同主槽、相同链接地址，UFI1 为 22,792 B | 1.1.1，组件 1，安全计数 7；一个可重新安装的已签诊断应用。Boot 本身始终保留维护入口 |
| test-public.sec1、records.json | 原始 65 B SEC1 公钥、逐文件 SHA-256 | 核对本批工程测试产物及发布身份；仓内原始 ELF/map 使用 gzip 归档，交付 ZIP 内为解压后的 ELF/map |
| model.txt、renode.txt、toolchain.txt | 实测原始记录 | 查看掉电/确认/恢复结果、目标指令集上的 Boot 只读查询、链接资源 |

以 [update-layouts.json](../../../platform/hardware/update-layouts.json) 及其校验器生成本工程的硬件视图、链接脚本和擦写分区。Flash 为 512 KiB，DBANK=1、BFB2=0、银行映射未交换。每页 2,048 B，数据编程粒度 8 B。主槽和暂存槽分别从 0x08010000、0x08044000 开始，各占 208 KiB；512 B 签名封套后 payload 上限为 212,480 B。双日志页从 0x08078000 与 0x08078800 开始，0x08079000 到 Flash 末尾保留。驱动和事务引擎各自检查范围，运行时擦写排除 Boot 和保留区。

调试链接模型使用 0x20000000 开始的前 16 KiB SRAM；栈顶 0x20003800，mailbox 在 0x20003C00 的 NOLOAD 1 KiB 区。交接结构为本批同一 ARM EABI、同一上游提交的 `UFF_MAIL_MAGIC` 与 `uff_boot_target_t`，可用性仅限于这对匹配构建。Boot 每次跳转前从持久槽验签，检查 MSP 对齐与范围、reset/NMI/hard-fault 入口及 Thumb 边界；切换 VTOR、栈、待决中断状态后转交控制。App 将同一事务及清单身份交给 `uff_app_confirm_running`。试运行最多两次。两页日志保存软件安全计数器；要抵抗整片 Flash 被重写，需要生产端的受保护根、调试访问和独立单调计数设施。

## 工程和测试的复现方式

Linux 需 Python 3.11+、OpenSSL 3、CMake 3.22+、Ninja、GCC 和带标准 C 头的 GNU Arm Embedded 工具链。在仓库根目录执行。私有测试密钥生成在临时目录并在流程结束后清除；交付只含公钥。组件、签名格式和主机工具来源已锁定。本示例输出目录须为空。

```sh
python3 examples/hardware/g474-boot/build.py --out build/g474-qualification
python3 -m unittest discover -s tests -t . -p 'test_g474_boot.py' -v
python3 examples/hardware/g474-boot/check_renode.py --renode renode
```

如交叉编译器从 Debian 包独立提取，可通过 `XPLAT_ARM_NEWLIB_INCLUDE` 指定该工具链的 newlib 头目录。C 库使用本工程的少量无堆实现，整数除法采用 libgcc。希望用归档的开发公钥复核链接时，可运行下列命令。该模式只接受公钥，生成的 ELF/map 和裸应用映像在输出目录的 arm 下。

```sh
python3 examples/hardware/g474-boot/build.py --public-key engineering/records/g474boot/test-public.sec1 \
  --out build/g474-rebuild
```

## 工程镜像的使用顺序

1. 在已授权的开发工位核对板修订、512 KiB、DBANK、映射、供电、已有分区及可恢复入口。Boot 的物理工程授权来自复位时持续按下的低有效 PC13；115200 8N1 的独立 USART2 使用 PA2/PA3。系统从 HSI16 复位时钟进入。开发样机采用测试根，工厂只向专用测试板烧录该 Boot。
2. 将 boot.bin 放入 Boot 区。新器件既可在授权工位预置 app.ufi 于主槽，再在工程维护入口登记，也可由空白 App 的 Boot 接收 UFF1 安装。首次登记要求两状态页是未登记的正确空态；已有产品不能把清空日志作为常规恢复操作。具体擦写需工位先确认现有内容、保护选项与目标身份。
3. 使用匹配的 universal-boot-host 版本 `de0c8ee024708287259ca5df3ac19eb99d1413b2`。正常读取 info/status，维护授权有效时用 prepare 传递完整 app.ufi 或 recovery.ufi，观察设备给出的持久偏移，再执行 activate 和 reboot。放开维护按钮后让 Boot 选择试运行，应用自检通过才确认。串口封装和实体线规需由台架验证。
4. 激活前暂存完整新图；第一处主槽擦除前，仍可对原确认图重新验签。覆盖开始以后，主槽旧图可能已经损坏；设备重开日志、重新验证暂存源、重写尚未提交的页。没有完整副本时不提供旧版本回滚。试用耗尽时进入救援；查询和写入分别授权，恢复包仍须通过板型、签名、固定地址与安全计数门限。应用示例只演示确认合同，产品须增加自身健康判定。

## 证据的适用边界

- Host NOR 使用真实 Universal Boot C 核心、BearSSL P-256/SHA-256、G474 生成分区与签名器输出，覆盖错签、错板、低计数、已签但越界的向量／长度、丢失未提交接收数据和主槽已写入 24 B 后模拟失电。随后恢复安装、确认 floor=6，另一个分支耗尽两次试运行；未授权 BEGIN 被拒，授权安装恢复镜像后确认 floor=7。该模型按程序单元注入中断，不覆盖每一种电气撕裂或 NMI/ECC 行为。
- Renode 从本批 boot.elf 的 Reset_Handler 执行到 UFF1 维护服务，验证 USART2 上两条真实回复和 CRC。模型给定芯片 ID、Cortex-M4 CPUID、Flash 容量、银行选项和 HSI16 寄存器，以及空白介质。此次执行覆盖查询及启动路径。实际更新事务的写擦、IWDG 复位、ECC、读写保护和密钥隔离需要实物验证。
- CMake 分别生成 Boot、App 与恢复应用的 ELF 和 map。归档链接值可追溯至编译器和固定源码。RAM 高水位、最坏执行时间、连续供电扰动与 Flash 耐久度都尚无实体测量。应用确认消息代表工程自检，整机运行成功以产品验收为准。

设备核心源自 [Universal Boot 固定提交](https://github.com/X-Gen-Lab/universal-boot/tree/80816ea110b42855a0f8d4f79ba28f0a16803562)，密码原语源自 [BearSSL 固定提交](https://www.bearssl.org/gitweb/?p=BearSSL;a=commit;h=8ef7680081c61b486622f2d983c0d3d21e83caad)，离线制品工具源自 [Universal Boot Tools 固定提交](https://github.com/X-Gen-Lab/universal-boot-tools/tree/7ba214cfd89ef5e867381e737cdb1c948faf4b9e)。本地源缓存保留工程实际使用的未修改文件和上游 MIT 文本。G4 寄存器参考 ST 的 STM32G474xx CMSIS 头，其核对字节 SHA-256 为 98dddc4a283294e8204116767baf11d9b0cb8e42155da034bfba2528f0aa3d75。GNU 编译器运行库适用随包保留的 GPLv3 和 GCC Runtime Library Exception。发布包用于工程验证，生产发布和密钥授权另行办理。

`check_renode.py` 的启动前提与授权来自 [Renode 夹具](renode-fixture.json)。它用 G474 的板级资源求解 UART2 对端、启动代码占用的引脚、时钟与定时器。命名寄存器表只允许在 CPU 启动前设定模型缺失的身份、时钟与 Flash 选项信息。CPUID 读值由启动时安装的模型钩子提供。脚本记录夹具与模型摘要，随后只从 UART2 观测 DEVICE_INFO 和 STATUS。该记录依赖列出的虚拟硬件状态；真实芯片身份、振荡器、选项位及 Flash 时序需要工位测量。
