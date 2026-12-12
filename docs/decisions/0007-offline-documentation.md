# ADR-0007 从源码生成离线知识库

状态为 Accepted。独立架构评审于 2026-12-10 复核决定、备选方案和验证路径。[XP-041](https://github.com/X-Gen-Lab/xplat/issues/51)

## 背景与选择

贡献者通过 GitHub 阅读 Markdown，固件团队还要在没有外网的环境搜索文档、查看架构和实际参数。GitHub 单页浏览、MkDocs Material 和基于 Pandoc 的静态生成均可复用 Markdown。MkDocs Material 适合需要主题插件和在线版本选择的站点，会增加专门的 Python 依赖和搜索插件维护。

## 决定

Git 索引拥有文档源。文档构建使用 Python 标准库、Pandoc GFM 和 Graphviz，将相对文件和标题链接验证后转为静态 HTML。搜索索引和脚本随站点分发，浏览器用本地文件即可运行；CLI 参考取实际 `--help` 输出，配置参考取仓内 JSON Schema。CI 生成可以下载的站点工件。

## 结果与验证

设备 SDK 与安装 CLI 无需文档构建工具。离线 Mermaid 流程图采用已记录的简短语法；不支持的图形和失效链接会给出文件诊断。浏览器中阅读普通目录树、二进制和第三方网站仍需原始检出或网络。引入公共在线托管、版本切换或复杂主题时，应以实际读者需求重新评估站点生成器。[构建与阅读](../README.md) · [回归测试](../../tests/qualification/test_docs.py)
