# 消费 Nexus、XLink 和 Universal Boot

这个仓外工程包含两个实际调用的上游 C 组件。XPlat 的 CRC Provider 将调用方的 16 位寄存器交给 Nexus 的 `nx_crc_update`，指定 IBM-3740 的多项式、初值和反射规则。应用将序列号 0x01020304、线速度 −200 mm/s 和角速度 300 mrad/s 编为 XLink 4.0.0 Compact 的八个字节 `04 03 02 01 38 ff 2c 01`，检查截短输入、借用期限及越界输出，再解码回原值。XLink Compact API 只承担此记录编解码，路由、鉴权、传输和重试有各自的上游契约。XPlat 自有 link-v1 的 0x7e 帧继续使用其原向量。

| 导入项 | 版本与固定提交 | 实际消费 | 许可记录 |
|---|---|---|---|
| Nexus algorithms | 0.2.1，`8b4f02e` | 公开 CRC 头、状态类型、算法源码 | MIT 与原文版权声明 |
| XLink Compact | 4.0.0，`122d8c5` | 公开编解码接口与对应源码 | 固定树无项目级 LICENSE，记录 NOASSERTION。适配器和锁可在本仓分发，上游代码从指定树导入调用方的本地缓存 |
| Universal Boot Tools | 1.0.0-rc.5，`9b8e04f` | 使用原版 `uff-image verify` 验证两个真实工程 UFI1 的签名及载荷 | MIT 与原文版权声明。Universal Boot 1.0.0-rc.2 的 `b588e18` 在 `tools/image` 锁定该工具版本 |

`0.3.0` 是本批导入配方的版本。上游实际版本、Git 对象、每个文件的 SHA-256、许可、原路径与补丁清单分别进入恢复包的 `source.json`。本次三个配方的补丁列表均为空。[上游清单](../../platform/components/adapters/upstream.lock.json) · [Universal Boot 工具版本来源](https://github.com/X-Gen-Lab/universal-boot/tree/b588e18903eca978e1d438ea93dd88b8b2bba709/tools)

从仓库根目录执行下列命令。第一步从固定源码 URL 填充缓存，也可对每个包使用 `--checkout PACKAGE=本地Git检出` 读已有对象。第二步只读取该缓存与随仓的组件锁，可在无网络环境运行。新建的消费者实际编译并执行上游代码，检查 ELF 符号，再对已有 G4 App、Recovery 的封套和载荷复验。示例使用仓库内的工程公钥。

```sh
work=$(mktemp -d)
python3 engineering/scripts/ecosystem.py cache --registry "$work/cache"
python3 engineering/scripts/replay_ecosystem.py --registry "$work/cache" --work "$work/result"
```

单独导入具有登记再分发许可的包时使用 `cache --only nexus.algorithms.crc --redistributable`。传入缺少许可声明的包会在写缓存前得到具体错误。恢复和构建可分别走常规 CLI，`registry restore --registry CACHE --lock components.lock --dest vendor` 后执行 `configure`、`test --locked`。其他消费者可将 `vendor/<包名>/module.json` 放进自己的项目清单。

独立验签入口为 `python3 engineering/scripts/ecosystem.py verify-image --vendor VENDOR --image APP.ufi --public TRUSTED.sec1 --out receipt.json`。收据记录输入镜像和调用方公钥的摘要、上游验证器提交、经验证的载荷摘要和产品字段。验签失败保留前次收据。产品发布授权、批准的硬件范围和设备防回滚另有各自的签收条件。
