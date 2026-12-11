# CLI 参考

从已安装版本读取命令与参数。用 `xplat target list` 获取当前注册的 Target；`xplat doctor --target host` 探测宿主。只执行 `--help` 即可查看下面的命令，无需交叉工具链或板卡。离线站点在构建时捕获当前检出中相应入口的帮助文本。[安装入口定义](../../pyproject.toml) · [消费者操作步骤](../guides/developer.md)

```xplat-cli-help
xplat --help
xplat init --help
xplat resolve --help
xplat configure --help
xplat build --help
xplat test --help
xplat simulate --help
xplat inspect --help
xplat package --help
xplat verify --help
```

## 构建锁与外部工具

冻结 IR 记录目标、ABI、组件关系、生成代码、选定源码和板级支持文件。GNU 构建记录前端实际读入的预处理文本、C 选项、预定义宏、逐编译单元和链接阶段的工具与有序实参。构建时再次观察实际驱动命令、汇编依赖与链接器打开的文件。指纹包括编译器助手、解释器和 ELF 宿主共享库。构建子进程收到固定的语言区域、时区及源日期，PATH 中的相对项按调用者工作目录解释。预处理文本中的源码诊断行标记可以随工具链根目录迁移；应用使用的路径字符串保留在输入摘要中。旧锁遇到有效输入变化会拒绝，显式 configure 接受新输入。[GNU 后端](../../xplat_engine/backends/gnu.py)

编译或执行依赖额外命令、宿主文件或环境变量的已安装 Python 插件，可以在入口所在模块或入口对象提供下列声明。第三方工具用 `subprocess` 及方法收到的 `env` 调用。传入附加环境变量时只传声明的键与实际值。优先通过冻结的目标或组件清单声明项目文件。

```python
import os

XPLAT_INPUTS = {
    "commands": {"calibrator": "board-calibrate"},
    "files": {"board-table": os.environ["BOARD_TABLE"]},
    "environment": ["BOARD_PROFILE"],
}
```

锁记录命令及解释器、宿主动态库、外部文件与环境值摘要。导入插件源码时读取的环境键也参与锁定。常规 Python 文件读取仅可使用 wheel 文件、声明的文件或当前阶段的暂存文件。第三方插件委托内建后端时沿用该后端的验证。Python 扩展模块和独立本机工具的内部文件、子程序、网络、硬件、时钟等访问属于插件作者的资格范围，须声明全部影响产品的输入，并在固定的操作系统、Python/标准库、CPU 与 SDK 环境内独立复验。开放式本机命令或依赖外部服务的插件须单独取得可复现环境的资格。引擎发现自身已安装源码与可用 Python 缓存不一致会拒绝运行，可重新安装对应 wheel 或运行 `python -m compileall -f <引擎目录>` 后重验。[插件输入边界](../../xplat_engine/plugin_actions.py)

## 测试插件回执

外部 Backend 或 Executor 若依赖其他 Python 发行包，应在 wheel 的 `Requires-Dist` 声明实际使用的依赖。从本地 wheel 仓安装 `xplat-engine[plugins]` 可启用 PEP 508 解析。工程锁记录当前环境、入口及其所选 extras 对应的各级依赖版本与安装文件摘要。依赖变化后需重新 configure。插件如用额外的本机编译器、SDK 或模型，仍须由后端探测实际工具或由执行器记录实际运行环境。

执行器的 `execute(plan, image, platform_root, env)` 返回 JSON 对象。成功需要执行级别、实际观测和明确状态（布尔值 `passed: true` 或进程退出整数 `exit_code: 0`）。两项同时出现时均须成功。预期失败的子用例可在各自观测中记录非零状态。失败、超时、信号终止和解析异常应抛出错误。执行器可提供 `tool_identity(plan, env)` 将其工具摘要纳入锁，执行前后复核。测试期间镜像只读。默认 Host 测试超时为 30 秒，可在相应测试项中用整数 `timeout_seconds` 设置为 1 至 3600 秒。[回执检查](../../xplat_engine/executors/__init__.py)

测试开始会撤销该输出目录的当前测试资格。失败会保留上一代镜像和先前已发布的归档。单镜像 `verify` 校验字节完整性并输出 `test_current`，需要当前成功回执时增加 `--require-test`。产品打包要求本次产品锁下所有成员完成一次成功的产品测试，发布精确执行过的镜像与回执。对历史归档使用独立可信摘要验证原始记录。实物和生产资格另行核验。[单镜像事务](../../xplat_engine/build.py) · [产品验证](../../xplat_engine/product.py)
