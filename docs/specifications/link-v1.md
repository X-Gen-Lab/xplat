# 静态协议组件样例

`include/xplat_link.h` 和 `src/xplat_link.c` 提供 C99 流式成帧接口。实现通过 `include/xplat_crc16.h` 复用逐位 CRC 组件。当前线格式为样例 link-v1。历史 xgen-link 的资产授权、版本和互操作向量由 XP-007 追踪。[独立组件、安装与验证](../guides/foundation-components.md)

## 运行

在交付包根目录执行下列命令。主机示例打印三字节负载的编码、接收和校验结果。

```sh
make -C sdk test
make -C sdk app OUT=/tmp/xplat-link-demo
/tmp/xplat-link-demo
```

公共实现仅使用 C 标准整型、大小和空指针定义。主机例程另外使用 stdio 和 string.h。接口要求 CHAR_BIT 等于 8，且编译器提供精确的 8 位及 16 位无符号整数。不符合时，构建会报告错误。针对非八位字节目标，需要增加 octet 提供者，并重跑相同的线格式向量。

## 线格式和恢复

| 字段 | 长度 | 约定 |
|---|---:|---|
| 起始标记 | 1 | 0x7E |
| 负载长度 | 1 | 解码后的 octet 数，范围 0 到 255 |
| 负载 | 0–255 | 可含任意 octet |
| CRC | 2 | CRC-16/IBM-3740，亦称 CCITT-FALSE。poly 0x1021，init 0xFFFF，refin 和 refout 均为 false，xorout 0，高 octet 在前；覆盖解码后的长度和负载 |
| 结束标记 | 1 | 0x7E，可同时充当下一帧起始标记 |

长度、负载和 CRC 中的 0x7E 写作 0x7D 0x5E，0x7D 写作 0x7D 0x5D。接收端仅接受这两种转义。连续标记表示空闲，零负载帧有长度和 CRC。对于负载 61 62 63，完整帧为 `7E 03 61 62 63 82 CA 7E`。CRC 用于传输检错。对端身份、授权和防重放需要另外的协议能力。

接收器在首个标记前忽略噪声，在长度超出实例容量时报告一次 OVERSIZE。CRC、转义或长度边界错误产生 BAD_FRAME。丢弃当前帧后，下一个标记开启新帧。截断帧在后续标记到来时才有可观察结论。传输层若要求超时重置，可在独占访问接收器时重新初始化。

## 内存与调用约定

- 每个实例拥有独立的 `xplat_link_rx` 和调用者提供的接收数组。常驻接收预算为 `sizeof(xplat_link_rx) + 配置容量` 个 C 字节，另计调用栈和传输层缓存。容量为 0 时可传空缓冲区。
- 同一实例的访问必须串行化。中断与任务共同消费时，由集成方选择唯一消费者或同步方式。多个实例不共享可变状态。
- 仅在 FRAME 事件后消费缓冲区的前 `frame_length` 个 octet。更早的写入可能来自尚未完成校验的帧。结果借用期到下一次输入调用为止。长度出参可为空。
- 编码器要求输入与输出存储区互不重叠，先精确计算容量，容量不足返回 0，保留原输出内容。假设负载长 n，保守预留 `2*(n+3)+2` 个 octet，255 字节负载的上界为 518。
- 接收端单 octet 的工作量有界；CRC 按固定八轮移位迭代，无查表空间、堆分配或全局实例。发送侧对负载扫描两遍，时间复杂度为 O(n)。
- 本次 Linux x86-64、GCC 14.2.0 实测接收上下文为 16 字节。独立源文件使用下列编译参数时，GNU size 输出 text=890、data=0、bss=0，nm -u 输出为空。该数字属于可重定位的主机对象文件，目标固件的 Flash、RAM 和栈预算以各自链接和板测证据为准。

```sh
gcc -std=c99 -Os -ffreestanding -fno-builtin -I sdk/include \
    -c sdk/src/xplat_link.c -o /tmp/xplat-link.o
size /tmp/xplat-link.o
nm -u /tmp/xplat-link.o
```

## 契约测试覆盖

测试含独立黄金向量、受保留 octet 的转义、所有分片边界、0 到 255 的全部负载长度、重复及共享标记、损坏 CRC、截断、非法转义、缓冲区保护值、输出容量失败以及两个交错实例。还可使用 GCC 的地址和未定义行为检测重跑。

```sh
make -C sdk test CFLAGS='-O1 -g -fsanitize=address,undefined'
```
