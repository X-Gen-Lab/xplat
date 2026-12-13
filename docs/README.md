# XPlat 文档

| 读者的问题 | 从哪里开始 |
|---|---|
| 第一次使用，怎样得到工作镜像？ | [九条开发路径](guides/developer.md)，每条给出前提、入口、操作与可观察结果。 |
| 怎样接入 STM32 和机器人？ | [芯片移植与调试](guides/stm32.md) · [运行时与驱动](guides/stm32-runtime-devices.md) · [产品验证](../products/stm32-robot-controller/README.md) · [版本矩阵](releases/0.7.0.md) |
| 项目最终要解决什么问题？ | [愿景](vision.md)说明产品和用户，[原则](principles.md)给出遇到取舍时的判据。 |
| 在哪一处实现一个变化？ | [总体架构](architecture/overview.md)标出四个平面与六个子系统的输入输出和代码位置，[决策记录](decisions/README.md)解释理由。 |
| API、Schema、命令、支持声明以什么为准？ | [技术规范](specifications/README.md)链接到发布的公共头、输入模型、命令及资格记录。 |
| 接下来做什么，谁能签收？ | [长期路线图](roadmap.md)给出版本顺序，[工程总指令](development/master-engineering-prompt.md)和[治理与发布门](development/governance.md)定义可接受的证据与分工。 |
| 如何离线阅读、搜索、贡献文档？ | 从 Git 检出运行本页下面的构建命令。[贡献规范](../CONTRIBUTING.md) |

## 本地知识库

安装 Python 3.10+、Git、Pandoc 和 Graphviz 的 `dot`。Debian/Ubuntu 可以用 `apt install pandoc graphviz` 安装两项文档工具。在源码根目录执行以下命令，完成后用浏览器打开 `build/docs/index.html`。交叉编译器、网络和 HTTP 服务均可省略。

```sh
python3 engineering/documentation/build_docs.py --out build/docs
python3 -m unittest discover -s tests -t . -p test_docs.py -v
```

构建器从 Git 索引发现 Markdown，读取当前工作树内容。新增页面先加入 Git 索引。源码中的相对链接指向仓库内已登记文件，标题片段必须匹配渲染后的标题。搜索可同时输入多个词，范围包括中文正文、CLI 帮助、被引用的契约头与 Schema。静态站内收录 Markdown 和直接引用的文本源文件；缺少 README 的目录、二进制以及外部材料链接到固定提交或原始发布者。CI 上传同一份可离线打开的站点。简单流程图使用 Mermaid 的 `flowchart LR` 或 `flowchart TD`，每行一个 `A["标签"] --> B["标签"]` 有向边。GitHub 原生显示图，离线构建用同一组边生成 SVG。

## 版本与历史资料

- [v0.6.0 软件工程交接](releases/0.6.0-software.md)汇集最终程序、九芯片实测、独立签收、资产身份与发行边界。
- [v0.6.0 早期内部交接](releases/0.6.0-delivery.md)保留 `4a91357` 和 `fc3668c` 的历史结果。
- [v0.6.0 原生 SDK 与 Espressif](releases/0.6.0.md)列出板修订、工具和验证边界。参阅[安装说明](guides/sdk-install.md)、[组件接入与迁移](guides/esp-idf.md)、[工件规范](specifications/native-sdk.md)。
- [v0.5.0 架构收敛](releases/0.5.0.md)和[迁移指南](guides/migrate-to-v05.md)说明该版本的布局、输入与工程入口。[工程交付报告](releases/0.5.0-delivery.md)链接同修订的复验和工件清单。
- [v0.5.0 独立终审](releases/0.5.0-final-audit.md)记录修复后候选、396 项实际测试、双冷构建资产和正式发行条件。
- [v0.5.0 发行准备与工程交接](releases/0.5.0-release-readiness.md)记录当前冻结提交、十件资产、独立复验、发行阻塞与七项项目方决定。
- [v0.4.1 软件恢复候选](releases/0.4.1.md)记录恢复范围、仓外操作、迁移和发行资格。
- [v0.4 工程交付报告](v0.4/delivery.md)汇集迁移、实际八目标、资源证据与公开发行的复核方式。
- [v0.4 软件变更与迁移](releases/0.4.0.md)解释消费者影响及候选工件；软件是否已正式发布以对应公开发行记录为准。[GitHub 发行](https://github.com/X-Gen-Lab/xplat/releases)
- [v0.3 架构与迁移](v0.3/architecture.md)、[发布验收](v0.3/acceptance.md)、[覆盖测量](v0.3/coverage.md)记录该次可组合平台交付的具体输入和范围。
- [立项决策书](%E7%AB%8B%E9%A1%B9%E5%86%B3%E7%AD%96%E4%B9%A6.md)、[原始架构基线](%E6%9E%B6%E6%9E%84%E5%9F%BA%E7%BA%BF.md)、[初始执行计划](%E6%89%A7%E8%A1%8C%E8%AE%A1%E5%88%92.md)、[验收规范](%E9%AA%8C%E6%94%B6%E8%A7%84%E8%8C%83.md)、[样机验证摘要](%E9%AA%8C%E8%AF%81%E6%91%98%E8%A6%81.md)保留最初约定和测试边界。
- [上一阶段工程交接](engineering/delivery-status.md)、[工程路线与资格门](engineering/roadmap.md)、[样机工具用法](%E5%B7%A5%E5%85%B7%E7%94%A8%E6%B3%95.md)、[发布验签](%E5%8F%91%E5%B8%83%E9%AA%8C%E7%AD%BE.md)可用于重放已有交付。[Nexus 对照](engineering/nexus-alignment.md)记录对特定上游提交的查阅。
- 查找特定版本时，按标签检出文档和命令，再按该版本的锁复跑。当前任务状态以关联 Issue、CI 和证据为准。[历史发行](https://github.com/X-Gen-Lab/xplat/releases) · [任务图](../engineering/governance/backlog.json)
