# XP-015 私有组件索引和离线缓存

给一份项目依赖请求，工具在本地索引中选择完整版本组合，把选择与一个不可变快照写入组件锁。消费者只须携带组件锁、快照、相应内容对象和本机工具链，即可在空目录恢复源文件。已有 Host 的 platform.lock 记录实际构建环境。两个锁分别回答「恢复了哪些源包」和「用哪些工具、配置生成产物」。

## 从已有发布物恢复两版

从仓库根目录执行。以下命令使用标准库 Python 3.10+、Linux 本地文件系统和 C99 编译器。先创建一个独立临时目录。两次构建分别消费含饱和转换的 1.0.0 和新增饱和加法的 1.1.0。

```sh
scratch=$(mktemp -d)
sample=docs/engineering/registry-example
cache=engineering/records/registry/cache
for release in first second; do
  python3 engineering/scripts/registry.py restore --registry "$cache" \
    --lock "engineering/records/registry/$release.lock" --dest "$scratch/$release"
done
cc -std=c99 -Werror -I "$scratch/first/sample.saturate/include" \
  "$sample/consumer.c" -o "$scratch/first/test"
cc -std=c99 -Werror -DCHECK_ADD -I "$scratch/second/sample.saturate/include" \
  "$sample/consumer.c" -o "$scratch/second/test"
"$scratch/first/test" && "$scratch/second/test"
```

## 发布、选版与快照

每个发布 recipe 使用 schema 1。manifest 指向现有 component.json，读取其稳定组件 ID、三段版本、能力主版本及独占资源；files 的键为包内路径、值为源根下的文件路径。源根默认为 recipe 所在目录，可通过 `--source-dir` 显式指定。工具把 manifest 原始内容作为 component.json 随包保存。包依赖由 recipe 的 dependencies 指明，各个能力在目标层再逐项匹配。source 用于记录来源，正式输入可写授权源仓与固定提交；license 为发布方的许可声明，采用内部标识的样例仅在当前私有工程内消费。需随包携带的许可或通知文件须列入 files。

```sh
work=$(mktemp -d)
sample=docs/engineering/registry-example
for version in 1.0.0 1.1.0; do
  python3 engineering/scripts/registry.py publish --registry "$work/cache" \
    --recipe "$sample/$version/recipe.json"
  python3 engineering/scripts/registry.py lock --registry "$work/cache" \
    --request "$sample/request.json" --lock "$work/$version.lock"
done
```

发布后 index.json 指向同一时刻的选择集合，其规范 JSON 原始字节的 SHA-256 是快照 ID。snapshots/&lt;摘要&gt;.json 保存该时刻全部条目，objects/&lt;摘要&gt; 保存单个原始文件，重复文件共享内容对象。每个版本记录来源、许可、依赖、包内路径及各文件 SHA-256。发布者在本地内核锁下写对象和快照，再原子替换活动索引。相同版本、相同内容可重发；相同 ID/版本改变内容或元数据将被拒绝。中断后尚未被活动索引引用的完整对象可由重试复用。

项目请求含 schema 1、请求人 name 与 dependencies。支持稳定的精确版本和 caret，例如 ^1.2.3 接受 1.2.3 起的 1.x 版本，^0.2.3 接受 0.2.3 起的 0.2.x，^0.0.3 精确匹配 0.0.3。求解器按递减数值版本尝试并对冲突回溯；每个组件在一次组装中选一个版本。缺失及版本冲突报告请求人、约束和适用的来源。循环依赖给出闭环路径。一次最多选择 128 个包、探索 10,000 个状态，超出时要求缩小请求。

锁文件包含原请求、快照摘要和选中版本的来源与发布记录摘要。lock 和 restore 均检查完整闭包的文件摘要与 manifest 身份；restore 只读锁定快照，活动索引可以缺席。先在目的目录同一文件系统的临时目录还原并校验，再一次改名发布。目的目录应为空或尚不存在。已恢复的目录可直接编译；要重新校验则还原到另一空目录。发布、锁定、还原全程无外部下载及包内脚本执行。内容摘要用于核对身份；私有缓存的写权限、锁文件的来源和迁移介质仍由项目管理。

## 连接实际 SDK 组件

合入 XP-010 的基础库后，可把 [foundation.codec 配方](registry-example/foundation-codec-recipe.json) 指向已检出的源树，使用其真实组件版本和头文件。将 SDK 所在目录指定为 source-dir；该参数让 recipe 可以独立于 SDK 源码维护。申请方工程应将组件锁和恢复的源码身份一并纳入目标构建记录。

```sh
work=$(mktemp -d)
python3 engineering/scripts/registry.py publish --registry "$work/cache" --source-dir . \
  --recipe docs/engineering/registry-example/foundation-codec-recipe.json
echo '{"schema":1,"name":"codec.consumer","dependencies":{"foundation.codec":"0.1.0"}}' \
  > "$work/request.json"
python3 engineering/scripts/registry.py lock --registry "$work/cache" \
  --request "$work/request.json" --lock "$work/components.lock"
python3 engineering/scripts/registry.py restore --registry "$work/cache" \
  --lock "$work/components.lock" --dest "$work/vendor"
```

## 验收证据

契约用例覆盖版本选择及回溯、缺失与冲突、循环、重复与并行发布、锁与快照受损、缺失或篡改对象、源路径越界、符号链接、目标非空、覆盖权威输入等情况。离线用例重新生成两个版本的锁，与本仓存档逐字节核对，再从单独复制的快照和对象恢复，在新的目标目录编译运行 C99 消费者。Linux 具备用户网络命名空间时可复现断网运行。

```sh
unshare -Urn python3 -m unittest discover -s tests -p 'test_registry*.py' -v
```

[两个快照与锁、实测输出](../../engineering/records/registry/) · [发布/锁定/还原契约](../../tests/host/test_registry.py) · [独立消费者回归](../../tests/integration/test_registry_example.py)
