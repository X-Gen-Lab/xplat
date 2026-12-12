# XP-026 工程候选物清单

`engineering/release/rc_inventory.py` 从指定 Git 提交的 `engineering/records/xp011-integrated/replay.json` 读取目标配置，逐份核验已提交的 target.lock、交付目录中的同名锁、锁引用的仓内源码以及实际产物字节。七个配置共含 19 个镜像、可执行文件和 map，以及 7 份锁。生成和复验仅用 Python 标准库、Git 和本地文件。真实构建另需对应的编译器与 sysroot。[七行构建及恢复说明](locked-targets.md)

## 生成与验收

在仓库根执行。下例将重编输出、清单与源码分离。也可直接使用已有的七配置资产目录，其结构为 `<variant>/target.lock` 及对应工件。在含历史示例清单的更新提交上，以 `--commit 880a90953464da611b837fc826db03e1dd733e04` 可复验该历史版本。

```sh
python3 engineering/history/replay_targets.py --runtime --assets build/rc-assets --evidence build/rc-replay
revision=$(git rev-parse HEAD)
python3 engineering/release/rc_inventory.py generate --commit "$revision" \
  --assets build/rc-assets --document build/rc.spdx.json
python3 engineering/release/rc_inventory.py verify --commit "$revision" \
  --assets build/rc-assets --document build/rc.spdx.json
```

发布版本选定完整 Git SHA。工具从该提交读取源文件、目标锁及重放索引，复验时根据实际交付文件重新生成 SPDX 并比对完整 JSON。工作树上的未提交改动不参与来源声明。若目标锁记录的源码发生变更，需重新验证目标组合，并随候选提交冻结更新后的锁和重放索引。错误的文件或锁、缺少目标、锁与实际工件不一致均会导致非零退出；失败时保留原有清单。

## 内容与许可口径

- 每个目标配置都含独立 SPDX 包、所属工件、SHA-1/SHA-256、SPDX 包校验码和源码关系。清单创建时间取提交时间，元素和关系稳定排序，同一组输入会产生相同字节。
- 只为目标锁组件解析结果中实际选中的组件记录软件依赖，并核对其已锁定的本地 manifest 及版本。仓库其余可选组件的存在本身不形成产品依赖。
- 两个 G4 FreeRTOS 配置引用固定 FreeRTOS-Kernel 归档，校验上游提交对应的归档 SHA-256 和归档内 LICENSE.md 与本地公开许可记录逐字节相同，据此填 MIT 声明。AVR 记录由锁中的 avr-libc 输入及 Debian 逐文件许可清单支持。存在例外或缺少许可结论时采用 `NOASSERTION`，不据工程构建结果授予再分发权。
- 编译工具名、版本和可执行文件摘要来自冻结的锁，通过 BUILD_TOOL_OF 关联相应目标。锁保有外部编译及链接输入的原始摘要，离线生成 SBOM 时不要求执行或安装这些工具。新固件携带的供应商、芯片 ROM 与工具链隐式库应按实际交付边界补审。SPDX 的 CC0-1.0 描述 **SBOM 元数据** 的许可。
- 工程参考签名、软件供应链核验、实板资格和正式产品发布授权分别留有验收证据。生产前继续执行项目资格门禁。[发布判据](qualification.md)

## 登记额外的 G4 Boot 或 S3 工程资产

将附加工件放在同一资产根下的独立子目录，将索引 JSON 与发布材料一起保存。每行包含 `name`、`file`、`sha256`、`source_repository`、`source_commit` 和 `source_path`。以下命令用一个已实际重建的 AVR HEX 演示格式；登记 G4 或 S3 时将工件和源目录换成相应构建输入。

```sh
mkdir -p build/rc-assets/extra
cp build/rc-assets/avr-demo/link-echo.hex build/rc-assets/extra/example.hex
python3 - <<'PY'
import hashlib, json, subprocess
from pathlib import Path
asset = Path("build/rc-assets/extra/example.hex")
entry = {"name": "Extra engineering image", "file": "extra/example.hex",
         "sha256": hashlib.sha256(asset.read_bytes()).hexdigest(),
         "source_repository": "https://github.com/X-Gen-Lab/xplat",
         "source_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
         "source_path": "platform/ports/avr"}
Path("build/extra-rc.json").write_text(json.dumps([entry]))
PY
python3 engineering/release/rc_inventory.py generate --assets build/rc-assets \
  --extra-manifest build/extra-rc.json --document build/rc-plus.spdx.json
python3 engineering/release/rc_inventory.py verify --assets build/rc-assets \
  --extra-manifest build/extra-rc.json --document build/rc-plus.spdx.json
```

补充项要求完整源提交和实际工件摘要，分别建立来源包与 GENERATED_FROM 关系。本仓来源须可在本地 Git 对象库定位到相应提交和路径；其他仓库的固定来源由发布工程师随受控构建记录复核。额外工程包的许可默认列为 NOASSERTION。

## 验证证据

提交 `880a90953464da611b837fc826db03e1dd733e04` 的实物料样例含 31 个 SPDX 包、26 个文件和 97 条关系。已逐项核对 7 个目标的真实重建目录，并按官方 SPDX 2.3 JSON Schema 验证样例，schema SHA-256 为 `239208b7ac287b3cf5d9a9af23f9d69863971102a5e1587a27a398b43490b89b`。执行 `python3 -m unittest discover -s tests -t . -p test_rc_inventory.py -v` 可复验确定性、来源关系、元数据变更、损坏工件、错误锁与未固定提交等情形。[实际样例](../../engineering/records/xp026/xplat-880a909.spdx.json) · [SPDX 2.3 JSON Schema](https://github.com/spdx/spdx-spec/blob/v2.3/schemas/spdx-schema.json)

旗舰工程预览的 `generate` 和 `verify` 均使用 `--report-dir engineering/records/preview-targets`。工具始终从指定提交读取对应来源和目标锁。早期 SDK 示例使用默认的 `engineering/records/xp011-integrated`。
