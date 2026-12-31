# 分支模型与复现命令（p18961 / gpskit）

交付仓库：`https://github.com/vivo21/p18961-gpskit-performance`（public；默认分支 `review-p18961`；远程没有 `main`）
做题者初始 workspace 仓库：`https://github.com/vivo21/p18961-gpskit-workspace`（public，仅 `workspace` 分支，单提交）

## 1. 分支与角色

| 分支 | 角色 | gpskit 源文件数 | 实测判分（32 例，新判分器） |
|---|---|---|---|
| `review-p18961`（默认；本地 `main` 同树） | 基线工程 + 题面 + 判分器 + 文档 + 证据 | 28 | **5 通过 / 27 失败** |
| `solution-ref` | 参考解：月分区（父表分区复合索引）+ 键集分页 + 服务端抽稀 + 单查询最新位置 + 日汇总增量重算 + 流式导出 + 前端接入 | 38 | **32/32** |
| `alt-ref` | 第二正确实现：单表 + BRIN(ts) + 复合 B-tree；日汇总用两条 SQL 在 Python 合并；同前端 | 38 | **32/32** |
| `ref-3-renamed-partitions` | 第三正确实现：与参考解行为相同，仅把 36 个月分区改名为 `tp_YYYY_MM`，并去掉父表分区索引、改为**每个叶子分区各自建** `(vehicle_id, ts, id)` 复合索引；seed 按 `pg_inherits` 递归处理子分区索引 | 38 | **32/32** |
| `ref-4-renamed-internals` | 第四正确实现：与参考解行为相同，仅把内部函数 `get_engine`/`reset_engine` 重命名为 `get_engine_v2`/`reset_engine_v2`，并让 `GET /api/vehicles` 与 `GET /api/vehicles/{id}/summary` 改用**原生 psycopg** 连接执行（不经过 SQLAlchemy 引擎/事件） | 38 | **32/32** |
| `evade-1` | 规避：不分区，只建一个大的 `ts` B-tree 索引 | 38 | **27/5**：分区与索引组 5 例失败（月分区/BRIN 等效、月窗裁剪、复合索引、无全表扫描、维护幂等）；安静环境下深页延迟可通过 |
| `evade-2` | 规避：日汇总每次请求实时聚合轨迹明细，不读汇总表 | 38 | **31/1**：`test_full_recompute_reconciles_with_detail`（GET summary 时 `trajectory_points` 的表扫描增量非 0） |
| `evade-3` | 规避：后端一次返回全部原始点（忽略 downsample/cursor/limit），前端在浏览器里抽稀 | 38 | **26/6**：降采样 4 例 + 深页 + 键集分页（键集分页同时覆盖非法 cursor 断言） |

- **所有变体分支**（`solution-ref`、`alt-ref`、`ref-3-renamed-partitions`、`ref-4-renamed-internals`、`evade-1/2/3`）均包含同一套 `verifier/`（10 文件 32 例）、`TASK.md`、`trajectory.md`、`README.md`、`SOURCES.md`、`docs/`、`run.sh`、`run.ps1` 与 **`wheelhouse/`（29 个 Python 3.13 win_amd64 wheel）**，可直接 fresh clone 后按 README 离线 `pip install --no-index --find-links wheelhouse -r gpskit/backend/requirements-dev.txt` 并运行 `bash run.sh`；离线安装实测见主分支 `evidence/wheelhouse-variant-install.txt`。
- 主分支（`review-p18961`）另有 `solution/fix.patch`、`alt/fix.patch`、`evasion/evade-*.patch`、`scripts/`、`evidence/`、`EVIDENCE.md`、`FIXLOG.md`、`MANIFEST.sha256`。
- 三个规避分支与参考解均从同一基线（`main`）派生；`alt-ref` 在 `solution-ref` 基础上改数据层与日汇总实现；`ref-3`/`ref-4` 在 `solution-ref` 基础上只改分区命名/索引层级或内部函数名/驱动。

## 2. 复现命令

```bash
# 环境：Python 3.13.14、Node 22.23.4、PostgreSQL 17.6（127.0.0.1:5433）
export GPSKIT_ADMIN_DSN=postgresql://postgres@127.0.0.1:5433/postgres
export PGPASSWORD=...            # 或使用 ~/.pgpass
python -m venv .venv && . .venv/bin/activate
pip install --no-index --find-links wheelhouse -r gpskit/backend/requirements-dev.txt

# 基线（当前分支）32 例
bash run.sh

# 切到任一正确实现/规避样本（wheelhouse 在各变体分支上都有，无需回到主分支安装）
git checkout solution-ref && bash run.sh
```

快速复跑时可用已灌好的规模库：

```bash
export GPSKIT_SCALE_DSN=postgresql+psycopg://postgres@127.0.0.1:5433/gpskit_p18961_scale_ref
bash run.sh
```

注意：只有 schema/索引与某实现一致的规模库才能复用，否则分区/索引组会读到别的实现的目录事实：

| 实现 | 规模库 |
|---|---|
| `main` | `gpskit_p18961_scale_base` |
| `solution-ref`、`ref-4-renamed-internals`、`evade-2`、`evade-3` | `gpskit_p18961_scale_ref` |
| `alt-ref` | `gpskit_p18961_scale_alt` |
| `evade-1` | `gpskit_p18961_scale_ev1` |
| `ref-3-renamed-partitions` | `gpskit_p18961_scale_ref3`（`tp_YYYY_MM` 分区 + 每叶子分区独立复合索引） |

判分器会核对规模库行数为 31,283,100。新判分器启动自己的独立 `uvicorn app.main:app` 子进程（httpx 发请求，表访问用 `pg_stat_user_tables` 统计），不导入被测实现的内部模块；`GPSKIT_DATABASE_URL` 是唯一公开的切库入口。

## 3. 前端与可见测试

```bash
cd gpskit/frontend
npm ci
npm run build
npm test                       # Vitest 2 例
npm run e2e                    # Playwright 1 例（系统 Edge）
```

## 4. 状态机

- V1（`0912912f088da70dd410c0a46939f4e5d0610a48`）于 2026-12-31T01:10:53Z 作为平台 version 1 提交；平台 2026-12-31T07:41:48Z 退回返工（事件 77445，rework_count=1/3）：原因是 V1 说明把 AC3 的独立工程师复核列为阻塞项。
- AC3 的独立工程师复核已由真实人类工程师于 2026-12-31 完成（脱敏角色：软件开发工程师，独立于实现方），结论「通过」；记录与原始日志在 `evidence/engineer-review-2026-12-31/`（见 `EVIDENCE.md` §13）。
- 返工 V2（本分支当前 HEAD）只新增复核记录/公开日志并修订相关文档与清单；`verifier/`、`gpskit/`、`scripts/` 与受审版本逐字节相同（三树哈希一致）。
- 远程分支状态：`main` = `0912912f…`（V1 交付 commit，工作台发布准备时推送）；`review-p18961`（默认分支）= 返工 V2（待工作台独立审查）；7 个变体分支不变。
