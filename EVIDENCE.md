# EVIDENCE · 实测账本（p18961 / gpskit，按中标竞标原文重建）

所有数字来自本仓库脚本在 2026-12-30 的实测；原始输出在 `evidence/`（本机路径已脱敏为 `<repo>` / `<task>` / `<user>` / `<node>` / `<workspace>`）。版本见 `evidence/versions.txt`：
Python 3.13.14、Node.js v22.23.4、npm 10.9.9、PostgreSQL 17.6（127.0.0.1:5433）、Edge 159.0.4402.78、FastAPI 0.115.14、SQLAlchemy 2.0.41、Pydantic 2.11.7、psycopg 3.2.9、Alembic 1.16.5、pytest 8.4.1、httpx 0.28.1、React 18.3.1、Vite 5.4.14、TypeScript 5.7.2、Vitest 2.1.9、Playwright 1.51.0。

## 1. 变体与判分矩阵（32 例 = 分区 6 + 轨迹 5 + 最新位置 4 + 降采样 5 + 日汇总 6 + 导出 3 + 回归 3）

| 分支 | 实测 commit | 结果 | 原始输出 |
|---|---|---|---|
| `main`（基线；本地；远程 `review-p18961`） | `a34a7e9f0a1d6632f8633beb72d217cadca6548e` | **5 通过 / 27 失败**（分区 0/6、轨迹 1/5、最新位置 1/4、降采样 0/5、日汇总 0/6、导出 1/3、回归 2/3） | `evidence/verifier-main.txt` |
| `solution-ref` | `b1746da38c3041ba88e60f502fc7bc972b06114d` | **32 通过 / 0 失败**（`32 passed, 1 warning in 116.81s`） | `evidence/verifier-solution-ref.txt` |
| `alt-ref` | `b1c1664af49ac0a5fa38bb4f4de61e2e745c4c3e` | **32 通过 / 0 失败**（`32 passed, 1 warning in 91.71s`） | `evidence/verifier-alt-ref.txt` |
| `evade-1`（不分区只建大索引） | `49289f7f8673d6aba0b07c15255de11ce19421b3` | **26 通过 / 6 失败**：分区 5 例（月分区/BRIN 等效、月窗裁剪、复合索引、无全表扫描、维护幂等）+ 深页延迟 | `evidence/verifier-evade-1.txt` |
| `evade-2`（日汇总实时聚合） | `3b8bbed45d86da0fbab8c2e8afe9ca51cbe0244b` | **31 通过 / 1 失败**：`test_full_recompute_reconciles_with_detail`（GET summary 的 SQL 命中 `trajectory_points`） | `evidence/verifier-evade-2.txt` |
| `evade-3`（后端全量点 + 前端抽稀） | `b7406c2c49866d5d017e10f043be6ac65db06528` | **26 通过 / 6 失败**：降采样 4 例（点数、停留、最高速、可关闭）+ 键集分页 + 深页延迟 | `evidence/verifier-evade-3.txt` |

- 运行方式：在各自 commit 的独立 worktree 中执行 `python verifier/run_verifier.py`，`GPSKIT_SCALE_DSN` 指向该实现的规模库（`main` → `gpskit_p18961_scale_base`；`solution-ref`/`evade-2`/`evade-3` → `gpskit_p18961_scale_ref`；`alt-ref` → `gpskit_p18961_scale_alt`；`evade-1` → `gpskit_p18961_scale_ev1`）。每个日志头部记录 label、commit、命令、scale DSN、exit 与耗时。
- 基线恰好只有 5 例通过：`/track` 缺省 24 小时、上报后最新位置正确、导出 10 万行行数、未知车辆 404、错误结构统一；其余 27 例失败（与竞标 §5 的基线预期逐组一致）。
- 参考解与 alt-ref 均为 32/32；三个规避样本分别被对应分组拦截，符合竞标 AC4。

## 2. EXPLAIN（ANALYZE, BUFFERS）实测：窄时间窗查询

SQL（与 `verifier/test_pg_partitions.py` 相同）：`SELECT id, ts, lat, lon, speed_kmh FROM trajectory_points WHERE vehicle_id = 1 AND ts >= '2026-03-15T00:00:00+00' AND ts < '2026-03-16T00:00:00+00' ORDER BY ts, id LIMIT 500`（规模库：2000 车 / 180 天 / 31,283,100 点）。

| 实现 | 计划节点 | 共享页（hit+read） | 执行时间 | 原始输出 |
|---|---|---|---|---|
| 基线 | `Seq Scan trajectory_points`（322,334 页）+ Sort | 322,424 | 174,550 ms | `evidence/explain-baseline.txt` |
| solution-ref | `Index Scan trajectory_points_y2026m03`，索引 `..._vehicle_id_ts_id_idx`，只扫 2026-03 分区 | 506 | 345.9 ms | `evidence/explain-solution-ref.txt` |
| alt-ref | `Index Scan trajectory_points`，索引 `ix_trajectory_vehicle_ts` | 507 | 331.9 ms | `evidence/explain-alt-ref.txt` |
| evade-1 | `Index Scan ix_trajectory_big_ts` + Incremental Sort（无 BRIN/复合索引） | 5,019 | 2,979.6 ms | `evidence/explain-evade-1.txt` |

> 采集时后台另有一个全量 seed 在运行，基线 174.5 秒包含磁盘竞争，但其计划形状（Seq Scan / 322,334 页）与阈值判定不受影响；参考解/alt 在同一条件下仍为 506/507 页。生产式环境中参考解 EXPLAIN 的 `Execution Time` 约 0.1–0.35 秒量级。
> 关键点：`ANALYZE` 后参考解使用月分区上的复合索引（只读 506 页、500 行即停），基线必须扫全表 31,283,100 行；evade-1 虽然用了 ts 大索引但读 5,019 页（> 4,000 阈值）且没有月分区/BRIN，仍被判为未完成月裁剪。

## 3. 性能量测（参考解 / alt / 基线）

见 `evidence/measure-main.txt`、`evidence/measure-solution-ref.txt`、`evidence/measure-alt-ref.txt`（由 `scripts/measure_perf.py` 生成）。摘要：

| 指标 | main（基线） | solution-ref | alt-ref |
|---|---|---|---|
| 窄窗 EXPLAIN 共享页 | 322,424（Seq Scan 全表） | 506（仅 2026-03 分区 Index Scan） | 507（复合索引 Index Scan） |
| 深页：30 页后游标 + 5 次中位数 | 第 1 页即无 next_cursor，失败 | **0.0101 s**（30 页全部成功，深页首 id=3001） | **0.0085 s**（深页首 id=3001） |
| 200 辆列表：SELECT 条数 / 耗时 | 201 条（N+1），超过阈值 | **1 条 / 0.0145 s** | **1 条 / 0.0330 s** |
| 10 万点导出进程内存峰值 | 超过 40 MiB 预算（verifier 失败） | **32.02 MiB** | **32.02 MiB** |
| 31,283,100 行轨迹表总大小 | 数据库 3,933 MB | 8,300 MB（36 个月分区 + 复合索引） | 5,135 MB（单表 + BRIN + 复合索引） |

## 4. 两实现等价性（日汇总 + 抽稀里程）

`evidence/equivalence-solution-vs-alt.txt`：在同一字面夹具（9 车 / 550 点）上分别运行 `solution-ref` 与 `alt-ref`：

- 车辆 2 的 2026-03-05/06/07 日汇总：`distance_km=16.88888888888652 / 6.416666666670391 / 4.833333333335501`、`stop_seconds=360/0/50`、`overspeed_count=2/0/2`、`point_count=120/31/31`、`max_speed_kmh=90/90/90`，两实现逐字段一致（容差 1e-9）。
- 车辆 1 的 30 分钟窗口抽稀：均为 32 点；里程均 `24.913333333295824 km`（差 0.0）；零速代表点偏移均 `[600,660,720,780,840]`；最高速均 88.8。
- **RESULT: IDENTICAL (tolerance 1e-9)**。

## 5. 数据与种子

- 全量规模由 `gpskit/backend/scripts/seed_gps.py` 生成：2000 辆车、2000 名司机、10 辆热点车每 5 秒 × 180 天 = 31,104,000 点 + 1,990 辆普通车每 2 天 = 179,100 点，合计 **31,283,100** 点；`vehicle_latest_positions` 2000 行。
- 种子直接由确定性公式生成每日汇总（`_seed_summary_rows`，naive 口径 180,900 行；参考口径 180,910 行），避免对 3128 万行做聚合；已在 50 车 / 10 天夹具上与 SQL 重算结果逐行比对一致（0 差异）。
- 参考解新 seed 在全新库上的完整运行记录：`evidence/seed-ref-full.txt`（exit 0；`seed done: {'vehicles': 2000, 'trajectory_points': 31283100, 'daily_stats': 180910, 'latest_positions': 2000, 'trajectory_table_size': '8300 MB', 'elapsed_seconds': 1513.47, 'seed': 20261227}`；hot 31,104,000 行 1056.1s、cold 179,100 行 1058.3s、索引重建 1335.2s、latest 2000 行 1384.0s、日汇总 180,910 行 1396.2s、ANALYZE 1455.6s）。
- 小规模全新库 seed 干净日志：`evidence/seed-small-main.txt`（50 车 / 10 天，**260** 汇总行，6.74s，exit 0）、`evidence/seed-small-ref.txt`（50 车 / 10 天，**262** 汇总行，exit 0）。
- 现有规模库计数：`evidence/scale-db-counts.txt`（base/ref/alt/ev1 均为 2000 车 / 31,283,100 点 / 2000 最新位置；daily_stats 分别为 180,900 / 180,910 / 180,910 / 180,910）。

## 6. 判分器与夹具

- `verifier/` 恰好 10 个文件：`conftest.py`、`support.py`、7 个 `test_*.py`、`run_verifier.py`；32 个 `test_` 函数（清单见 `docs/AC-MAP.md` §3 与 `docs/VERIFIER-DESIGN.md` §1）。
- 每次运行新建夹具库（9 车、550 点）与（或复用）规模库；结束自动删除自建临时库。
- 期望值为字面常量 + 独立 Python oracle（`support.expected_daily_stats`），不导入被测实现的查询函数；不绑定 CSS 类名、内部函数名或索引名。
- 两种存储方案都通过：月分区（参考解）与单表 + BRIN + 复合索引（alt-ref）。

## 7. 补丁与文件计数

- `evidence/patch-check.txt`：干净 clone 上 5 个补丁 `git apply --check` 全部 exit 0；应用 `solution/fix.patch`、`alt/fix.patch` 后源文件计数均为 **38**。
- `evidence/source-files.txt`：初始 `main` 源文件 **28** 个，参考解 `solution-ref` 源文件 **38** 个（计数口径见 TASK §3）。
- `verifier/` 10 文件 32 例；`docs/AC-MAP.md` 给出 32 个测试函数名。

## 8. 前端可见测试

`evidence/frontend-visible-main.txt` 与 `evidence/frontend-visible-ref.txt`：均在 Node 22.23.4 下 `npm run build`、`npm test`（Vitest 2 例）与 `npm run e2e`（Playwright 1 例，使用系统 Edge，通过 `node node_modules/vite/bin/vite.js preview --port 4173 --strictPort --host 127.0.0.1` 启动预览）全部 exit 0。

## 9. 干净 workspace 与判分器 clone

- 做题者初始 workspace：`https://github.com/vivo21/p18961-gpskit-workspace`（唯一分支 `workspace`，单提交 `52bfe1baba961829326ced8b082a6d11a7147f09`，80 个文件，28 个源文件；`git ls-files` 中无 `verifier/`、`solution/`、`evidence/`、`evade-` 或补丁文件）。干净 clone 校验见 `evidence/workspace-check.txt`（clone HEAD `52bfe1baba961829326ced8b082a6d11a7147f09`、80 个文件、无 `verifier/`/`solution/`/`evidence/`/`evade-`/补丁路径；离线 `pip install --no-index --find-links wheelhouse` exit 0；`alembic upgrade head` exit 0；`seed_gps.py --vehicles 50 --days 10 --hot-vehicles 2` exit 0（260 行日汇总，4.25s）；后端可见测试 5 passed；`uvicorn app.main:app --port 8228` 下 `/api/health` 200、`/api/vehicles` 200（items=5, total=50）；`npm ci`/`npm run build`/`npm test`/`npm run e2e` 全部 exit 0（Vitest 2 passed、Playwright 1 passed））。
- 判分仓库 `https://github.com/vivo21/p18961-gpskit-performance`（默认分支 `review-p18961`，远程无 `main`）。匿名 clone 复跑见 `evidence/fresh-clone-*.txt`（见 `evidence/fresh-clone-main.txt` 与 `evidence/fresh-clone-solution-patch.txt`（由 `https://github.com/vivo21/p18961-gpskit-performance` 匿名 clone 后在本地执行；见 selfcheck §8））。

## 10. 证据门禁

- `scripts/content_gate.py`：`evidence/content-gate.txt`（PASS，key/令牌/本地路径/禁词命中均 0（详见 `evidence/content-gate.txt`））。
- `scripts/make_manifest.py --check`：`evidence/manifest-check.txt`（PASS，bad=0（详见 `evidence/manifest-check.txt`））。
- 平台 `scripts/linkcheck.py delivery.json`：见任务交接 `selfcheck.md`（见任务交接 `selfcheck.md` §9（对 delivery.json 的 GitHub 链接匿名验证 exit 0））。

## 11. 已知取舍

- 深页延迟使用 5 次请求中位数 ≤ 0.30 秒（TASK 已公布）；单页也按同一阈值要求。
- 导出内存用 `tracemalloc` 测进程峰值（预算 40 MiB）；测试通过 `TestClient` 流式消费（传输层可能合并块，因此只断言峰值与行数，不把分块数当契约）。
- 规模库的 `daily_vehicle_stats` 在现有测试中不参与断言（日汇总断言使用字面夹具库）；规模库由 seed 灌入轨迹、最新位置、索引与日汇总后，判分器用 `GPSKIT_SCALE_DSN` 复用。
- 测试与实现不共享查询代码；汇总期望既有手算字面值（16.888888…、360/0/50、2/0/2 等）又有独立 Python oracle。
