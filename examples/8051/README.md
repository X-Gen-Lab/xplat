# AT89S52 分离地址空间与指令模型回放

参考目标为 AT89S52，使用 SDCC 的 MCS-51 small 内存模型。芯片有 8 KiB 程序 Flash 和 256 B 内部 RAM。本参考板描述另选外接 256 B XDATA，地址从 0 起。硬件包是链接范围的权威输入。参考板的实际供电、外部总线接线及烧录仍待实物验证。[器件手册](https://ww1.microchip.com/downloads/en/DeviceDoc/doc1919.pdf) · [SoC](../../platform/hardware/socs/at89s52.json) · [板卡](../../platform/hardware/boards/at89s52-xram-ref/contract-v1.json)

工程从 CODE 空间显式读取 ROM 向量，CRC 运算复用 `foundation.crc16`。编译器在翻译时检查 CODE/DATA/IDATA/XDATA 专用指针分别占 2/1/1/2 字节，通用指针占 3 字节。程序从一个 16 位 DATA 对象中读取低位与高位字节，检查当前编译器的小端 ABI。结果高字节落在 DATA，低字节落在 IDATA，输入包和终态位于 XDATA。DATA 和 IDATA 的低 128 字节共用物理存储。[ROM Provider 接口](../../platform/providers/bsp/mcs51-rom/include/xp_mcs51_rom.h) · [业务源码](check.c)

## 仓外构建与测试

`configure` 使用实际 SDCC 与产品构建的同一组目标参数编译 ABI 探针，从 Intel HEX 读出 C 字节位数、五种指针宽度及 16 位常量的字节顺序，并将测量值写入构建锁。仓外目标声明的宽度、地址空间或端序与编译器冲突时，配置会报告具体属性及两侧的值。后端也会拒绝未知的构建参数和缺少实现依据的 ABI 属性。

Linux 主机需安装 SDCC、MCS-51 small 模型标准库及 uCsim 的 8051 核执行器。Debian 对应软件包为 `sdcc`、`sdcc-libraries`、`sdcc-ucsim`。执行器可识别 `ucsim_51` 或 `s51`。从 XPlat 源码根执行下列命令。

```sh
sdk_dir=$(pwd)
work_8051=$(mktemp -d)
cp -R examples/8051 "$work_8051/reader"
cd "$work_8051/reader"
python3 "$sdk_dir/xplat.py" configure
python3 "$sdk_dir/xplat.py" build --locked
python3 "$sdk_dir/xplat.py" simulate --locked
python3 "$sdk_dir/xplat.py" inspect --out-dir build/at89s52 --memory
```

`build/at89s52/current` 内的 `app.ihx` 是 Intel HEX 镜像，`link.map` 给出 SDCC 符号及空间，`memory.mem` 是链接器的内存表，`test-result.json` 记录执行器版本、摘要和每条向量的观测结果。锁记录源、头文件、硬件包、测试向量、编译器、汇编器、链接器和运行库的输入摘要。使用 `project.json` 的 `budget.flash_bytes` 与 `budget.static_ram_bytes` 可设每个产品的静态门槛。

## 向量与证据

每条向量均在新建的 uCsim C52 模型上从复位开始。程序完成启动并到达 `xp_test_ready` 后，执行器通过链接符号向 XDATA 写入指定帧。程序运行到 `xp_test_halt` 时，执行器读取 XDATA 状态及适用的 DATA/IDATA CRC 字节，与输入清单中的期望逐项核对。错误状态代表固件实际走过该项拒绝路径。C52 在此验证 8052 指令及所使用的内存空间，覆盖范围不含 AT89S52 专属外设。[五条冻结向量](vectors.json) · [两组工具链实测](../../engineering/records/v0.3/xp032/record.json)

| 用例 | 观测终态 | 观测 CRC |
| --- | --- | --- |
| `123456789` 与正确校验字 | 0xA5 | 0x29B1 |
| 空负载 | 0xA5 | 0xFFFF |
| 二进制 `00 FF 7D 7E A5` | 0xA5 | 0x0EEF |
| 故意损坏校验字 | 0x5A | 0x29B1 |
| 声明长度 17，超过容量 16 | 0xE1 | 拒绝后跳过计算 |

在真实工具可用的环境执行 `python3 -m unittest discover -s tests -t . -p test_sdcc_backend.py`。回归用例验证 ABI 拒绝、真实链接的堆入口、仓外路径搬迁、向量变更导致锁失效、故意给错预期后保留上一份成功镜像。Nano 的堆检查读取最终链接表中标准分配函数及 SDCC 的堆符号。静态 RAM 数值包括内部寄存器组、静态分配及外部对象；运行栈峰值需要另测。
