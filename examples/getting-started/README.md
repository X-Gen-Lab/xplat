# Host 入门示例

在安装 XPlat 的 Linux x86-64 环境中运行。构建需要 GCC 和 GNU Binutils。

```sh
xplat init hello --template host
cd hello
xplat configure
xplat test --locked
xplat verify --require-test
```

测试执行实际 POSIX 进程。程序输出 `xplat host ready`，核验命令返回已测试工件的 SHA-256。
