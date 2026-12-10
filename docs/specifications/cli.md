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

## 测试插件回执

外部 Backend 或 Executor 若依赖其他 Python 发行包，应在 wheel 的 `Requires-Dist` 声明实际使用的依赖。从本地 wheel 仓安装 `xplat-engine[plugins]` 可启用 PEP 508 解析。工程锁记录当前环境、入口及其所选 extras 对应的各级依赖版本与安装文件摘要。依赖变化后需重新 configure。插件如用额外的本机编译器、SDK 或模型，仍须由后端探测实际工具或由执行器记录实际运行环境。

执行器的 `execute(plan, image, platform_root, env)` 在验证观测后返回 JSON 对象。成功回执须包含 `level`（`host`、`model` 或 `physical`）和实际观测，例如进程的 `exit_code` 或串口返回值。可选的顶层 `passed` 表示整个用例的判定，`exit_code` 表示整个运行的退出状态；成功时分别为布尔值 `true` 和整数 `0`。预期失败的子用例可在各自观测中记录非零状态。执行器可抛出异常报告失败。缺失回执或顶层状态失败时，工程保留上一代镜像，产品须经成功重测才能打包。实物和生产资格另行核验。[回执检查](../../xplat_engine/executors/__init__.py)
