# Host 能力契约与组件目录 v1

Host 解析器从仓库读取能力、已编入当前程序的 Provider 以及应用所需资源。组件依赖、项目显式请求和 Provider 绑定在 configure 阶段核对，build、test、package 重用同一入口。

| 输入文件 | 维护者 | 对本工程的含义 |
|---|---|---|
| `platform/contracts/host-v1.json` | Host 后端维护者 | 声明 Linux x86-64 GCC 目标、应用 ID、独占资源、能力主版本、行为说明和实际编译绑定 |
| `platform/components/frame.demo/component.json` | 组件维护者 | 声明组件版本 0.1.0、依赖的能力主版本和独占资源 |
| `examples/host.json` | 应用集成者 | 选择受支持的组件、补充能力、可选地固定 Provider，并给资源指派持有者 |

目录随仓库发布，解析采用 Python 标准库。在此版本中，一个 Host Make 应用对每个所用能力具有一个编入二进制的 Provider。增加另一套 CRC 实现需要先接通构建选项、源文件和契约测试，再扩展目录格式表达备选绑定。发布核查应使用黄金向量和契约测试验证行为说明与源码一致。

## 字段和版本

| 字段 | 规则 |
|---|---|
| 两种元数据中的 `schema` | 格式版本，当前为整数 1。解析器拒绝未知字段、重复 JSON 键和未知格式 |
| 组件 `id` | 与目标的 `application` 及 `platform/components/<id>/component.json` 路径一致 |
| 组件、Provider 的 `version` | 稳定的 `major.minor.patch` 三段数字。Provider 版本对应平台绑定实现，宿主 libc 和 sysroot 依赖另行管理 |
| 能力 `major` 与 `contract` | 正整数行为主版本及必需的行为说明。改变 CRC 多项式、字节范围或初值等不兼容语义时，维护者须升级此主版本 |
| 组件 `requires` | 能力 ID 到所需主版本的映射。项目额外的 `requires` 采用目标目录给出的主版本 |
| Provider 的 `provides`、`contract_major` | 指向存在的能力并与其行为主版本精确一致。每项绑定记录独立稳定版本 |
| Provider 的 `binding_source` | 规范化仓库相对路径，须指向 `sdk/` 下现有的 C 绑定源码。源文件包含在 SDK 源码锁定范围内 |
| `exclusive_resources` | 目标列出可用资源，组件声明需要独占的子集。项目须把资源分给所选组件，多人争用在编译前报错 |

## 运行示例

从仓库根目录执行。这份项目 schema 1 原样适用于新目录。

```sh
python3 xplat.py configure --project examples/host.json --out-dir build/catalog-demo
python3 xplat.py package --project examples/host.json --out-dir build/catalog-demo --locked
python3 -m unittest discover -s tests -p 'test_catalog.py' -v
```

应用清单的两个依赖为 `"requires": {"checksum.crc16": 1, "host.console": 1}`。项目即使把附加能力列表设成 `[]` 并将 Provider 固定项设为 `{}`，这两个需求依然生效，绑定结果分别为 `crc.bitwise` 与 `libc.stdio`。缺失绑定、主版本不匹配、双重绑定、缺失源码和资源冲突都会终止配置。

## 迁移和追溯

项目文档继续使用 schema 1。新的 `platform.lock` 格式号为 2；它保留源码和工具摘要，增加 `metadata_sha256` 记录本次解析读取的两个清单的原始字节摘要，`resolution` 增加组件版本、选定 Provider 版本和能力主版本。原始字节参与哈希，因此单独调整清单排版也会产生锁漂移。

保留旧版本发布包及其锁文件。在新的输出目录运行 `configure` 并审阅解析结果，再以 `--locked` 执行测试和打包。复现旧包时使用原版本的 CLI 和源码。当前 Host 实现使用确定的本地目录与精确的契约主版本匹配，跨组件传递依赖、远端下载、版本范围和跨 MCU 图求解仍属后续工作。
