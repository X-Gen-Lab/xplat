# 迁移到 XPlat 0.5

## 从源码或 wheel 开始

在要求的 Linux、Python 与工具链环境中安装同一候选的 wheel。源码开发可在仓库根使用
`python3 xplat.py`，也可使用 `python3 -m pip install -e .` 提供的 `xplat`。两者调用同一
入口和相同的清单解析。示例项目缺省生成 schema 2。

| 原路径 | 0.5 位置 |
| --- | --- |
| `xplat_engine/` | `host/src/xplat_engine/`，已安装包名仍为 `xplat_engine` |
| `hardware/targets/` | `platform/targets/` |
| `hardware/` 的架构、核、SoC、Part 和板卡 | `platform/hardware/` |
| `components/`、`contracts/`、`providers/` | 按权威所有者放入 `platform/` |
| `sdk/`、`runtime/`、`ports/` | 设备源码随组件、Provider、BSP 和示例维护，C SDK 独立生成 |
| `examples/robot/` | `products/robot-lab/` |
| `tools/check.sh` | `engineering/ci/check.sh` |

## 更新仓外清单

更新清单中的平台路径，例 `@xplat/contracts/service/crc16/component.json` 改为
`@xplat/platform/contracts/service/crc16/component.json`。CRC Nibble Provider 的路径现在是
`@xplat/platform/providers/service/checksum/nibble/provider.json`，能力及 Provider ID 保持。
项目内相对引用继续相对于声明文件所在目录解析。若以前设置了 `XPLAT_ROOT`，使它指向
包含 `platform/targets/` 和 `platform/profiles/` 的分发根。查看随仓库交付的逐文件台账以定位单独迁移或归档的内容。

在空输出目录运行以下命令，并对产品分支运行实际支持的测试或模型：

```sh
xplat resolve --project project.json
xplat configure --project project.json --out-dir build/v05
xplat build --project project.json --out-dir build/v05 --locked
xplat test --project project.json --out-dir build/v05 --locked
xplat verify --out-dir build/v05 --require-test
```

0.5 使用 `xplat-build-ir-v2` 和 `xplat-build-lock-v3`。锁标识实际数据布局、工具和 Host 源码，
目标版本之间重新配置。旧版构建目录及已经封包的产物可继续由原始工具链复验。模型目标按描述使用
`xplat simulate --locked`。

## 继续验证历史版本

schema 1、`restore`、`cross-build` 和历史板级资源接口由旧版源码提供。用已发布标签或冻结的
恢复提交建立隔离工作区。维护者可执行 `python3 engineering/history/recovery.py regressions`，
其中从冻结树装载原代码、原清单和原测试。
[0.4.1 恢复版本](../releases/0.4.1.md)
