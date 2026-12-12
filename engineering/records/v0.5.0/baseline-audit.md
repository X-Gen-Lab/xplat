# v0.5 架构迁移审计

审计基于独立工作树中的 `0ec6385cc63e63ac491b93bfad8d736032773e41`。由 Git 树核对到 745 个文件、7,613,991 字节。逐文件台账记录 Git 对象、SHA-256、模块归属、观察到的消费者、输入及公开定义、发行库存、迁移去向和复验方式。依赖图记录 2,814 条关系，每条包含可定位的源码或命令证据。[恢复基线](https://github.com/X-Gen-Lab/xplat/tree/0ec6385cc63e63ac491b93bfad8d736032773e41) · [PR #65](https://github.com/X-Gen-Lab/xplat/pull/65)

## 选型与构建

| 目标 | Backend | Resolver 选择的 Executor | 锁输入文件数 | 资源申请数 |
| --- | --- | --- | ---: | ---: |
| Host x86-64 | GNU | link_posix | 38 | 0 |
| AVR | GNU | link_avr | 39 | 7 |
| STM32G474 FreeRTOS | GNU | link_renode | 45 | 11 |
| STM32G474 Bare | GNU | dual-uart-renode | 18 | 12 |
| AT89S52 | SDCC | ucsim | 14 | 0 |
| CH32V203 | GNU | renode_rv32 | 23 | 0 |
| ESP32-S3 ESP-IDF | Native | esp32s3-qemu | 24 | 8 |
| Zephyr native_sim | Native | zephyr-native | 17 | 0 |

表中数据由恢复基线的 Resolver 直接产出，执行结论由实际执行回执登记。额外解析了 GNU Host 的组合 CRC 和原始记录传输示例。Robot Lab 的清单经正式 Product 读取器按拓扑排序，保留四个镜像和 `controller-app → remote-app` 依赖。STM32 静态 UART 的能力仍为 `device.uart`，AVR 与 FreeRTOS 运行时行配置声明 `device.uart-line`，两者由不同头文件和 C ABI 定义。[权威目标目录](https://github.com/X-Gen-Lab/xplat/tree/0ec6385cc63e63ac491b93bfad8d736032773e41/hardware/targets) · [UART 与资源约束决定](https://github.com/X-Gen-Lab/xplat/blob/0ec6385cc63e63ac491b93bfad8d736032773e41/docs/adr/0008-provider-hardware-claims.md)

实际调用正式构建入口，用 GCC 14.2.0 编译并链接三份 GNU Host 镜像。观察到 14 个 C 翻译单元、73 条 nm 定义或引用、67 条仓库内实际预处理输入边和 23 条跨对象候选符号边。候选符号边保留符号名及强弱属性。已链接镜像的段计量见依赖图的 `gnu_compiler_traces` 字段，栈、堆运行峰值无观测值。原生 SDK、交叉工具链及运行回执由相应目标矩阵核验。[GNU 实际输入验证](https://github.com/X-Gen-Lab/xplat/blob/0ec6385cc63e63ac491b93bfad8d736032773e41/xplat_engine/backends/gnu.py)

| 本地实际构建 | 装载字节 | 静态 RAM 字节 | 镜像 SHA-256 |
| --- | ---: | ---: | --- |
| communication | 4,908 | 752 | `caf489c39dd2fc3e253e47f64415b628d6729ce8bd4e02fcee28ac206bb28101` |
| composition | 1,497 | 464 | `081c3b0ff837804568cbaa25a4fceb831ec59837e7430dac4e92f14dc2f16952` |
| stream-transfer | 4,025 | 672 | `8c2350a1add261a57c618de3b4468c00e3378ae4e3319dfc5c7360c73bbbc8c0` |

## 迁移决策依据

- 恢复版的静态 AST 发现 255 条 Python 导入，Host 包内未出现静态强连通分量。实际历史桥接通过 `xplat_engine.sdk.__path__` 将平台数据根加入包查找，并按路径载入旧 `xplat.py` 和锁工具。源码脚本本身也能进入现代 Engine，所以单凭静态导入图会漏掉环形访问。正式 Engine 应由公开 CLI 调用分层服务，历史回放采用对应的源码修订和工具链。[桥接实现](https://github.com/X-Gen-Lab/xplat/blob/0ec6385cc63e63ac491b93bfad8d736032773e41/xplat_engine/sdk/__init__.py) · [历史调用](https://github.com/X-Gen-Lab/xplat/blob/0ec6385cc63e63ac491b93bfad8d736032773e41/xplat_engine/legacy.py)
- PEP 517 基线库存有 348 个成员，其中包含 26 个工具、7 个治理文件、47 个 ports 文件、22 个 runtime 文件、8 个 Fleet 文件、3 个 simulation 文件及一份原生工具指纹。C SDK 从同一库存筛出另 46 个发行路径。文件留档、正式平台输入、Host 编译依赖与开发专用探针需要各自的闭包规则。保留正式构建和执行实际读取的夹具与通知，迁移历史路径时核对原有 Git 对象和摘要。[PEP 517 库存](https://github.com/X-Gen-Lab/xplat/blob/0ec6385cc63e63ac491b93bfad8d736032773e41/distribution/files.txt) · [C SDK 选件](https://github.com/X-Gen-Lab/xplat/blob/0ec6385cc63e63ac491b93bfad8d736032773e41/tools/release_layout.py)
- POSIX Provider 清单由 Host Target 选择，实际编译单元和私有头在 `runtime/linux`。Link 会话清单位于 `runtime/common`，另有 Link 类型和实际 C 实现在 `sdk`。G474 启动和链接输入来自选定 Target，Renode 模型来自用途明确的测试文件。设备迁移以实际 Build IR 的模块边、编译单元和文件摘要决定源码归属，保留目标的初始化和资源申请。[POSIX Provider](https://github.com/X-Gen-Lab/xplat/blob/0ec6385cc63e63ac491b93bfad8d736032773e41/providers/runtime/posix/provider.json) · [Link 会话](https://github.com/X-Gen-Lab/xplat/blob/0ec6385cc63e63ac491b93bfad8d736032773e41/runtime/common/component.json) · [G474 Target](https://github.com/X-Gen-Lab/xplat/blob/0ec6385cc63e63ac491b93bfad8d736032773e41/hardware/targets/g474-bare.json)
- 旧 `foundation.crc16` schema 1 是历史能力描述，schema 2 的 CRC 是正式装配的头文件组件。调用路径还包含两种 CRC 服务 Provider 和上游 Nexus 适配。目标是归并同一组件的权威声明和 C 实现，并保留实际不同 ABI、版本及授权语义。[schema 1 声明](https://github.com/X-Gen-Lab/xplat/blob/0ec6385cc63e63ac491b93bfad8d736032773e41/components/foundation.crc16/component.json) · [schema 2 声明](https://github.com/X-Gen-Lab/xplat/blob/0ec6385cc63e63ac491b93bfad8d736032773e41/sdk/include/crc16-component.json)
- 逐文件依赖优先使用正式 Resolver、GNU 预处理和目标文件观测。语法层只记录显式导入、相对引用和字面路径。构建生成头、外部 SDK 头及任意安装插件分别由真实构建闭包补上。静态图中的未解析头含标准库、编译器库和模型库，也含生成的 `xp_devices.h`。图中的潜在无观察消费者文件须结合公开入口、测试发现和发行兼容性解释。

## M2 独立回归

检查恢复提交 94 个 Pandoc Markdown 页面，未发现缺失链接。检查物理迁移提交 `b0cf50d` 的 95 个页面时，52 处链接缺失都位于移动后仍保留原字节的历史记录。直接构建离线文档先在 `docs/specifications/cli.md` 遇到 src-layout 的模块发现故障。使用 Host 源路径重跑后在第一条历史相对链接失败。文档测试四项中的 Schema/CLI 夹具仍建旧 `schemas` 目录，导致一项文件写入失败。已将精确位置和建议送开发者处理。最终候选还需单独复验。

## 复现

在基线的干净独立工作树之外执行审计。参数 `--compile-host` 启用三个真实 GNU Host 构建，并记录编译器身份、镜像及 C 依赖。候选只用于核对台账目标路径实际是否存在。逐文件策略体现拟议的职责迁移。实际漂移、拆分或历史归档应当以对应阶段的路径图和 Git 修订补充。

```sh
git worktree add --detach /tmp/xplat-recovery-audit 0ec6385cc63e63ac491b93bfad8d736032773e41
records=engineering/records/v0.5.0
candidate=$(git rev-parse HEAD)
python3 engineering/quality/audit/audit_repository.py /tmp/xplat-recovery-audit /tmp/xplat-baseline-graph \
  --compile-host --policy engineering/quality/audit/migration-policy.json \
  --physical-map "$records/physical-paths.json" --host-map "$records/host-paths.json" \
  --final-map "$records/device-paths.json" --test-map "$records/test-paths.json" --candidate "$candidate"
```

复跑相同检查后，`baseline-dependencies.json` 和 `migration-ledger.jsonl` 逐字节相同。依赖图还登记 `unittest` 在主测试和更新模型目录发现的 352 和 7 个测试 ID，发现错误为 0。测试执行及跳过状态以对应运行报告为准。
