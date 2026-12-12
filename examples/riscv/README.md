# CH32V203C8T6 的 RV32IMAC 装配验证

该扩展使用 GNU RISC-V 的 ILP32 ABI、64 KiB Flash 和 20 KiB SRAM。轮询启动入口初始化栈、gp、.data 和 .bss，然后执行通信遥测示例。硬件内存布局可与 WCH 此型号的 Link.ld 对照。Renode 验证 RV32 CPU、内存和 C 应用；本配置尚未验证 QingKe PFIC、外设、中断和物理板。[WCH 型号资料及源码](https://github.com/openwch/ch32v20x/tree/b375bbbc7dfe8642d6fb7c17e6d3207ee1c3c9c1)

在 PATH 提供 riscv64-unknown-elf-gcc、配套 binutils 及 Renode，执行以下命令。

```sh
python3 xplat.py configure --project examples/riscv/project.json --out-dir build/ch32
python3 xplat.py simulate --project examples/riscv/project.json --out-dir build/ch32 --locked
python3 -m unittest discover -s tests -t . -p test_rv32.py
```

在 Debian GCC 14.2.0、Renode 1.17.1 的记录中，内存观测为 complete=1、CRC=0xe3b3，静态段占用 282 B Flash 和 4 B SRAM，栈另计。负例让模型检查不同的 CRC，执行失败并保留上次成功产物。来源与生成输入随 build-ir.json、platform.lock 和 resources.json 归档。

硬件包按 RV32IMAC、QingKe V4B、CH32V203、具体器件 CH32V203C8T6 和参考板的层次记录。器件条目拥有 64 KiB Flash 与 20 KiB SRAM 的容量。这里选用地址零处的 Flash 启动映射，一份镜像只计入一次 Flash。GNU 工具链选用 ILP32；启动文件会检查指令集、编译器数据类型与端序。已安装的解析器会把这五份硬件文档的摘要写入工程锁。[器件地址与容量](../../platform/hardware/parts/ch32v203c8t6.json) · [参考板](../../platform/hardware/boards/ch32v203c8t6-flash-ref/cpu-memory-v1.json)

WCH 的 C8 参考工程列出该映射的链接范围。平台链接脚本描述此镜像的链接窗口，并从 SRAM 顶部保留 256 B 给启动栈。Renode 文件描述整个物理地址空间。链接超出允许的静态 SRAM 窗口时会拒绝。实际栈峰值另行测量。当前模型的观测项是 CPU 执行结果、SRAM 完成标志与 CRC。PFIC、外设及实物运行留待独立验收。[WCH 的 C8 链接脚本](https://github.com/openwch/ch32v20x/blob/b375bbbc7dfe8642d6fb7c17e6d3207ee1c3c9c1/C%2B%2B/Use%20MRS%20Create%20C%2B%2B%20project-example/CH32V203C8T6%2B%2B/Ld/Link.ld) · [WCH 器件资料](https://github.com/openwch/ch32v20x/blob/b375bbbc7dfe8642d6fb7c17e6d3207ee1c3c9c1/README.md) · [校验与执行用例](../../tests/device/test_rv32.py)
