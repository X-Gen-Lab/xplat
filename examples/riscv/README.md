# CH32V203C8T6 的 RV32IMAC 装配验证

该扩展使用 GNU RISC-V 的 ILP32 ABI、64 KiB Flash 和 20 KiB SRAM。轮询启动入口初始化栈、gp、.data 和 .bss，然后执行通信遥测示例。硬件内存布局可与 WCH 此型号的 Link.ld 对照。Renode 验证 RV32 CPU、内存和 C 应用；本配置尚未验证 QingKe PFIC、外设、中断和物理板。[WCH 型号资料及源码](https://github.com/openwch/ch32v20x/tree/b375bbbc7dfe8642d6fb7c17e6d3207ee1c3c9c1)

在 PATH 提供 riscv64-unknown-elf-gcc、配套 binutils 及 Renode，执行以下命令。

```sh
python3 xplat.py configure --project examples/riscv/project.json --out-dir build/ch32
python3 xplat.py simulate --project examples/riscv/project.json --out-dir build/ch32 --locked
python3 -m unittest discover -s tests -p test_rv32.py
```

在 Debian GCC 14.2.0、Renode 1.17.1 的记录中，内存观测为 complete=1、CRC=0xe3b3，静态段占用 282 B Flash 和 4 B SRAM，栈另计。负例让模型检查不同的 CRC，执行失败并保留上次成功产物。来源与生成输入随 build-ir.json、platform.lock 和 resources.json 归档。
