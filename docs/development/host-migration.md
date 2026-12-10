# Host Engine 迁移与历史回放

开发者安装 wheel 后可在仓库外运行 `xplat`。仓库入口 `python3 xplat.py` 也使用包内调度器。安装命令的 `init` 默认生成 schema 2 组件工程，仓库脚本的默认模板仍为历史 Host 样例。安装入口的工程操作要求当前目录含清单，或通过 `--project`、`--product` 指定输入。在空目录使用仓库脚本可复跑历史默认示例。自动化可显式传入 `--template component`、`--template link` 或 `--template host`。

## 代码、平台资料和产品的归属

| 职责 | 权威入口 | 输入与输出 |
| --- | --- | --- |
| CLI 及工作区 | `xplat_engine.cli`、`xplat_engine.workspace` | 查找用户选择的工程，执行命令，生成仓外工程 |
| 能力和源码选择 | `xplat_engine.resolver.resolve` | 读取板卡、组件、Provider 及产品清单，输出 Build IR 和输入摘要 |
| 冻结、编译和检验 | `xplat_engine.build` | 暂存 IR 指定的源码，核对锁，调用注册的 Backend 和 Executor，原子发布镜像 |
| 多板产品 | `xplat_engine.product` | 检查板卡与镜像身份，按依赖顺序将每个镜像交给同一构建入口 |
| 工具链与插件 | `xplat_engine.toolchain`、`xplat_engine.backends` | 记录编译器子程序、运行库、插件身份，按 IR 编译和检查产物 |
| 离线包和旧资源清单 | `xplat_engine.registry`、`xplat_engine.reference_resources` | 发布、恢复组件包，读取已有板级资源计划 |
| 历史回放 | `xplat_engine.legacy`、`xplat_engine.reference` | 选择 schema 1 参考工程或分离的 `target.lock`，使用配套的历史构建工具 |

`XPLAT_ROOT` 可指向另一份平台资料。Host 引擎和插件从 Python 安装环境加载。解析器从选定资料目录读取硬件、组件、SDK 和测试输入。普通工程可使用只装有这些资料的目录。嵌入式源码、自定义插件和模型探针仍执行项目授权的代码，应从已验证的来源获取。

`tools/composition_build.py`、`tools/workspace.py`、`tools/registry.py` 和 `tools/resources.py` 保留旧工具入口并委托给包实现。新增 Host 功能直接依赖包内的职责模块。架构回归检查普通包模块对仓库脚本的反向导入和包内的静态依赖环。

## 仓外迁移

以下命令在 Linux x86-64 GNU 环境执行。将环境变量 `WHEEL` 指向下载的发行文件。安装后可在平台仓库以外运行工程命令。

```sh
python3 -m pip install "$WHEEL"
```

```sh
xplat init telemetry --template component
cd telemetry
xplat resolve --target host
xplat configure --target host --out-dir build/v04-host
xplat test --target host --out-dir build/v04-host --locked
xplat inspect --target host --out-dir build/v04-host --memory
xplat verify --target host --out-dir build/v04-host
```

实际工程升级可直接对已有的 schema 2 工程运行 `configure`。保留旧版 `build-ir.json`、`platform.lock`、镜像和生成这些文件的工具版本。新目录的锁包含安装引擎的源码摘要、选中的后端和执行器、配置与编译器输入。引擎变化会使 `--locked` 失败，显式配置后才采用新版。读入冻结 IR 后，已配置的构建沿用其中的源码和资源分配。

## 回归与证据

```sh
python3 -m unittest discover -s tests -p 'test_host_boundaries.py' -v
python3 -m unittest discover -s tests -p 'test_installed_engine.py' -v
python3 tools/replay_targets.py --runtime --evidence /tmp/xplat-replay/evidence --assets /tmp/xplat-replay/assets
bash tools/check.sh
```

边界测试把引擎、SDK 资料和消费者分别放入三个临时目录。它在资料根放入会报错的同名脚本，执行工程创建、解析和配置，随后移除该脚本并进行锁定执行、单镜像检验和产品构建。修改引擎代码后须观察到锁拒绝。安装测试从 wheel 创建独立的 Python 环境，核对仓外消费者与源码检出得到的 IR。

历史回放命令在独立目录中重建 Host、AVR 和 G474 共七种目标与运行时组合，逐一比较初次构建、分离锁重建所得的镜像摘要，并为 MCU 生成烧录计划。复现过去已经发布的锁时，应检出证据记录中的提交并使用对应的工具链。每一代锁保留对应源码、工具、元数据的原始摘要。芯片模型结果、实际板卡试验和产线签收各自登记。
