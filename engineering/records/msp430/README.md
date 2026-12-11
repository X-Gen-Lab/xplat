# MSP430 16 位候选 ABI 验证

交付物 `xplat_link.o` 是协议核心对通用 MSP430 小地址空间 ABI 的首次目标编译。目标文件使用 ELF32 容器，Machine 字段为 Texas Instruments msp430 microcontroller。编译器报告指针、int 和 size_t 均为 2 字节，CHAR_BIT 为 8。接收状态结构大小为 10 字节，对齐要求为 2 字节，另加调用者提供的负载缓冲区。

GNU size 按节统计值为 .text 744 字节、.rodata 22 字节。目标对象含编码、初始化和接收三个公共函数。链接脚本、启动代码、堆栈、Flash 总量和实际运行时序需要在指定型号、工具链及板卡选定后验证。本次证据级别为“组件目标对象交叉编译”，命名的板级支持矩阵与此分开维护。

## 复现

从交付包根目录执行，需提供 Debian clang-19 19.1.7（构建版本 1:19.1.7-3+b1）、binutils 以及含 MSP430 后端的 LLVM。此版本将 MSP430 标注为 experimental。使用 `-ffreestanding` 使整型头文件取自目标编译器。目标模块仅使用编译器基础头文件，无需安装目标 libc。

```sh
clang-19 --print-targets | grep msp430
clang-19 --target=msp430-unknown-elf -ffreestanding -std=c99 -Os \
    -Wall -Wextra -Wpedantic -Werror -I sdk/include -c sdk/src/xplat_link.c \
    -o /tmp/xplat_link_msp430.o
readelf -h /tmp/xplat_link_msp430.o
size -A /tmp/xplat_link_msp430.o
readelf -sW /tmp/xplat_link_msp430.o
clang-19 --target=msp430-unknown-elf -ffreestanding -std=c99 \
    -Xclang -fdump-record-layouts -I sdk/include -fsyntax-only sdk/src/xplat_link.c
sha256sum /tmp/xplat_link_msp430.o evidence/msp430/xplat_link.o
```

`measurement.txt` 保存实际工具输出和源码、目标对象的 SHA-256。`toolchain-debs.sha256` 保存本次从 Debian 软件池下载的 clang-19、libclang-cpp19、libclang-common-19-dev 三个包的 SHA-256。构建环境已有同版 libllvm19，工具包本身未打入交付件。来源见 [Debian LLVM 19 软件池](https://deb.debian.org/debian/pool/main/l/llvm-toolchain-19/)。
