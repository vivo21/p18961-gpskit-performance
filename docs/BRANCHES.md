# 分支模型与复现命令（p18961 / gpskit）

交付仓库：`https://github.com/vivo21/p18961-gpskit-performance`（public；默认分支 `review-p18961`；远程没有 `main`）
做题者初始 workspace 仓库：`https://github.com/vivo21/p18961-gpskit-workspace`（public，仅 `workspace` 分支，单提交）

## 1. 分支与角色

| 分支 | 角色 | gpskit 源文件数 | 预期判分（32 例） |
|---|---|---|---|
| `review-p18961`（默认；本地 `main` 同树） | 基线工程 + 题面 + 判分器 + 文档 + 证据 | 28 | 5 通过 / 27 失败 |
| `solution-ref` | 参考解：月分区 + 键集分页 + 服务端抽稀 + 单查询最新位置 + 日汇总增量重算 + 流式导出 + 前端接入 | 38 | 32/32 |
| `alt-ref` | 第二正确实现：单表 + BRIN(ts) + 复合 B-tree；日汇总用两条 SQL 在 Python 合并；同前端 | 38 | 32/32 |
| `evade-1` | 规避：不分区，只建一个大的 `ts` B-tree 索引 | 38 | 分区/索引组失败（至少“月分区/BRIN 等效”和“月窗裁剪”） |
| `evade-2` | 规避：日汇总每次请求实时聚合轨迹明细，不读汇总表 | 38 | 日汇总“全量与明细对账”失败（查询扫了 trajectory_points） |
| `evade-3` | 规避：后端一次返回全部原始点（忽略 downsample/cursor/limit），前端在浏览器里抽稀 | 38 | 降采样 4 例 + 深页 + 键集分页失败 |

- 变体分支均保留同一套 `verifier/`、`TASK.md`、`trajectory.md`、`README.md`、`SOURCES.md`、`docs/`（便于直接 checkout 复跑）；不需要各自复制证据。
- 主分支另有 `solution/fix.patch`、`alt/fix.patch`、`evasion/evade-*.patch`、`evidence/`、`EVIDENCE.md`、`MANIFEST.sha256`。
- 三个规避分支与参考解均从同一基线（`main`）派生；`alt-ref` 在 `solution-ref` 基础上改数据层与日汇总实现。

## 2. 复现命令

```bash
# 环境：Python 3.13.14、Node 22.23.4、PostgreSQL 17.6（127.0.0.1:5433）
export GPSKIT_ADMIN_DSN=postgresql://postgres@127.0.0.1:5433/postgres
export PGPASSWORD=...            # 或使用 ~/.pgpass
python -m venv .venv && . .venv/bin/activate
pip install --no-index --find-links wheelhouse -r gpskit/backend/requirements-dev.txt

# 基线（当前分支）32 例
bash run.sh

# 切到任一正确实现/规避样本
git checkout solution-ref && bash run.sh
```

快速复跑时可用已灌好的规模库：

```bash
export GPSKIT_SCALE_DSN=postgresql+psycopg://postgres@127.0.0.1:5433/gpskit_p18961_scale_ref
bash run.sh
```

注意：只有 schema/索引与参考解一致的实现（`solution-ref`、`evade-2`、`evade-3`）才可共用 `scale_ref` 库；`main`、`alt-ref`、`evade-1` 必须使用各自迁移后的规模库（否则分区/索引组会读到别的实现的目录事实）。判分器会核对规模库行数为 31,283,100。

## 3. 前端与可见测试

```bash
cd gpskit/frontend
npm ci
npm run build
npm test                       # Vitest 2 例
npm run e2e                    # Playwright 1 例（系统 Edge）
```

## 4. 状态机

- `review-p18961` 是唯一受审的公开分支；`main` 仅存在本地，冻结期间未推送；未向平台提交 solution。
- 等待独立 AI 审查与 AC3 的人工复核确认（见任务交接 `human-review.json`）。
