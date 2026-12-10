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
