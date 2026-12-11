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

执行器的 `execute(plan, image, platform_root, env)` 返回 JSON 对象。成功需要执行级别、实际观测和明确状态（布尔值 `passed: true` 或进程退出整数 `exit_code: 0`）。两项同时出现时均须成功。预期失败的子用例可在各自观测中记录非零状态。失败、超时、信号终止和解析异常应抛出错误。执行器可提供 `tool_identity(plan, env)` 将其工具摘要纳入锁，执行前后复核。测试期间镜像只读。默认 Host 测试超时为 30 秒，可在相应测试项中用整数 `timeout_seconds` 设置为 1 至 3600 秒。[回执检查](../../xplat_engine/executors/__init__.py)

测试开始会撤销该输出目录的当前测试资格。失败会保留上一代镜像和先前已发布的归档。单镜像 `verify` 校验字节完整性并输出 `test_current`，需要当前成功回执时增加 `--require-test`。产品打包要求本次产品锁下所有成员完成一次成功的产品测试，发布精确执行过的镜像与回执。对历史归档使用独立可信摘要验证原始记录。实物和生产资格另行核验。[单镜像事务](../../xplat_engine/build.py) · [产品验证](../../xplat_engine/product.py)
