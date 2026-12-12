# Host Engine

Host Engine 在开发机和 CI 上处理静态装配、构建和测试。源码检出和 wheel 的命令由同一个 Python 包处理。平台资料根由安装包提供，也可以使用 `XPLAT_ROOT` 指向独立资料目录。引擎代码及受信任扩展从 Python 环境加载。[命令和扩展合同](../specifications/cli.md)

已安装的 wheel 按引擎所在目录的发行元数据核对平台包的 `VERSION`。外置平台包必须与引擎同版，即使内置资料被移走也执行此检查。遇到版本错误时，请选择匹配的包，或重新安装 wheel 并清除 `XPLAT_ROOT`。从源码运行时可使用未声明版本的开发目录。

| 模块 | 所有权 |
| --- | --- |
| `cli`、`workspace` | 解析用户选择、创建工程、显示目录和工具链结果 |
| `model` | 清单字段、ABI 属性、输入文件身份和冻结计划格式 |
| `catalog` | 读取平台模块、目标和硬件事实，拒绝无效声明 |
| `resolver` | 选择能力实现、分配资源、装配设备和固定输入闭包 |
| `build` | 读取或生成冻结计划、暂存输入、调用选定后端和验证服务、原子发布 |
| `backends` | 在冻结依赖的范围内编译、链接和计量实际镜像 |
| `verification` | 执行实际镜像、核验观察内容、管理当前测试资格 |
| `product` | 按产品节点依赖调度同一个单目标入口，封装实测镜像 |
| `plugins`、`infrastructure` | 安装扩展和工具身份，提供文件、环境及子进程操作 |

## 冻结格式

解析器输出 `xplat-build-ir-v2`。IR 的 `project/` 和 `platform/` 标记输入根，后续字段记录相对该输入根的实际布局。锁定构建使用 `xplat-build-lock-v3` 记录 IR 摘要、源码闭包、Host Engine、所选扩展、工具链及实际编译头文件。工程迁移时从更新后的清单显式运行 `xplat configure`。已有锁与镜像保留在原输出目录，使用生成这些文件的版本进行历史复验。[冻结格式](../../host/src/xplat_engine/model/build.py) · [系统不变量](../specifications/system-invariants.md)

## 后端和执行器

后端入口组是 `xplat.backends`，执行器入口组是 `xplat.executors`。扩展通过安装的 wheel 注册，入口及依赖文件的身份纳入锁。GNU、SDCC 和原生 SDK 后端通过同一个构建合同操作暂存输入。构建服务比较阶段前后的冻结 IR，在状态发布前拒绝计划修改。外部后端可以复用现有 GNU 后端的编译和检查逻辑。[后端协议](../../host/src/xplat_engine/backends/__init__.py) · [仓外后端](../../tests/integration/test_registered_backend.py)

执行器在已经链接的镜像上取得宿主或模型观察。进入新尝试时撤销当前资格，成功回执同时绑定该次尝试、镜像文件摘要和冻结 IR。发生失败或中断时，已发布镜像仍可用于历史检查。只有当前成功且未被替换的成员镜像能进入产品封包。[执行与回执](../../host/src/xplat_engine/verification/execution.py) · [产品事务](../../host/src/xplat_engine/product/__init__.py)
