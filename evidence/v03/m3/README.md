# XP-031 板包、静态绑定与模型复核

基线 `56fe8d9775854b52f575f6dcadadecec013ed5d0` 的仓外项目加入 `hardware` 后，执行 configure 返回 1，并报告 `unknown ['hardware']`。表中两行各从仓外工程执行统一 CLI 的 configure 和 simulate --locked，使用 Arm GNU 12.2.1、Renode v1.17.1 与随平台锁定的板模型/探针。每次均由加载 ELF 后的 CPU 实际执行生成初始化函数，探针读取独立的 USART1/2 BRR 寄存器，并在两个串口后端捕获字节。交换的输入仅为产品两个路由值。[复跑命令与应用源码](../../../examples/hardware/dual-uart/README.md)

| 配置 | ELF SHA-256 | USART1 字节 / BRR | USART2 字节 / BRR | Flash / 静态 RAM |
|---|---|---|---|---|
| bare | `e0808b8c4f85351abb121b3986adc8e45a9adaca96237aab4ea27aa35ff45d4b` | `4d` / 278 | `44` / 139 | 988 / 0 B |
| swapped | `bc70a984c176c4a13914335e3de3e6fb17e8734dd3379e53ba535d2bf51aa5fa` | `44` / 139 | `4d` / 278 | 988 / 0 B |

两个产物的业务源码摘要相同，为 `30e4a50e4aea7c3dc989d27c72d166913ea8342a7c6ad14c3b05ea284ec87411`。Flash、静态 RAM 数据来自每个镜像的 `resources.json`，未计运行栈。运行记录的等级是模型，实物 HIL 待验。

```sh
python3 -m unittest discover -s tests -p test_hardware_composition.py
python3 -m unittest discover -s tests -p test_resources.py
python3 -m coverage run --branch --source=xplat_engine -m unittest discover -s tests -p test_hardware_composition.py
python3 -m coverage report --include='*/devices.py,*/resource_claims.py,*/hardware.py'
```

在含 GNU Arm 工具链的环境中，24 项实例/硬件包测试与 7 项原资源测试通过。coverage.py 7.18.0 在上述实例测试上记录 `devices.py` 56/56、`hardware.py` 62/62、`resource_claims.py` 10/10 条分支。Linux 产品仅请求全局 UART 服务时，也会在 configure 因 STM32G4 Provider 的 SoC 约束而被拒绝。独立复核发现并已增加拒绝路径，覆盖错误 GPIO/信号/AF、重复物理 selector、Part 禁用的 DMA 来源和跨通道的请求重复消费。即使强行使用相同板 ID 与修订，GNU 目标也会拒绝与其编译架构不一致的板包。其余负例包括父计数器 20 kHz/50 Hz 冲突、同一 GPIO 或 DMA 双占、错误触发源与未分配的触发定时器、时钟频率约束、类型/分频失败、C 名冲突、初始化环及本地板文件变更后锁定构建拒绝。最后一种失败保留上次成功 ELF。
