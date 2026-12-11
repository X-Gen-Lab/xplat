# v0.4 软件发行预审与渠道复核

Release Manager 的独立工作树从工程库另行克隆。此处记录验收方法和冻结前观测。正式签收由两份独立回执、发行决定、目标 Git 提交以及该提交的 GitHub Actions 结果给出。[治理及签收顺序](../../../docs/development/governance.md)

| 检查对象 | 原始观测 | 处理 |
|---|---|---|
| v0.3.0 公开基线 | GitHub REST 将标签和 Release 的目标都指向 `b67d67e173bce9e3c405d719e8b451ebb0a4be75`。从公开下载地址取得全部六件，其本地 SHA-256、REST 资产摘要及 SHA256SUMS 所列条目一致。清单本身的摘要为 `f33d7e36a3820b7021819c3641032f72ee274e33c958383d2b61a138f6f28f1e`。历史双重建作业运行器 ID 为 1000031094 与 1000031095。 | 原发行可以独立获取和回溯。[历史发行](https://github.com/X-Gen-Lab/xplat/releases/tag/v0.3.0) · [历史构建](https://github.com/X-Gen-Lab/xplat/actions/runs/48536774336) |
| 软件门的拒绝行为 | 初次集成缺少愿景文档。运行 governance status 退出 1 并列出具体缺失文件。另以临时 Git 仓库执行七项治理回归，另行通过五项发行结构测试。 | 软件候选需等独立结果及完整资产登记。[治理门回归](../../../tests/test_governance.py) |
| GitHub 发布门覆盖 | 初稿只要求双重建成功。在未启用服务端 main 规则的仓库中，Host 或文档失败仍可能进入草稿上传。修改后将公开历史 run 查询结果作为基线，逐一改变最新结论、重试、分支、事件、源提交、仓库、工作流路径或移除记录，八种失败输入均被拒绝。 | 四个已订阅 main push 的必需工作流分别核验同库、SHA、事件及最新结果。读权限核验与草稿资产写权限分配在不同作业。[主机核验](../../../.github/workflows/ci.yml) · [双重建](../../../.github/workflows/reproducibility.yml) |
| 生命周期 | 两份 CI 下载物的保留期为 14 天。双构建回执属于已生成候选的外层记录，不能放入其所摘要的清单中。 | GitHub Release 正文另存完整 builders.json 与来源 run。渠道审计读取正文和资产服务端摘要，允许用户保存回执供长期离线复核。 |

## 复核同一份交付

获取同一提交的十份发布资产到新目录，在资产目录外保存同一 run 的 builders.json。actions run 尚在保留期内时，使用以下命令核对来源、两个独立 runner、目标资格及发布渠道。Release ID 可从对应 tag 的 REST 记录中获取。第一次晋级前尚无发布资产时，可先省略 `--release-id`，待上传后复核。

```sh
python3 evidence/v0.4/independent-release/audit_channel.py \
  --revision "$COMMIT" --assets "$ASSET_DIR" --builders "$BUILDERS_JSON" \
  --live-ci --release-id "$RELEASE_ID"
```

纯离线时省略 `--live-ci` 和 `--release-id`。脚本检查保存的回执、八个 Host/模型结果、十份本地资产及摘要。若要完整重建 SPDX、检查独立审查结论与源码的对应关系，还需从有完整 Git 历史的发布检出运行正式软件门。真实工位和生产签发继续由各自的资格记录承载。[软件发行及独立验收工作项](https://github.com/X-Gen-Lab/xplat/issues/59)
