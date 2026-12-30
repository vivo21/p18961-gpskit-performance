# EVIDENCE · 实测账本（p18961 / gpskit，按中标竞标原文重建；第 3 轮审查缺陷修复后）

所有数字来自本仓库脚本在 2026-12-30（重建与初版矩阵）与 2026-12-31（第 3 轮修复后）的实测；原始输出在 `evidence/`（本机路径已脱敏为 `<repo>` / `<task>` / `<user>` / `<node>` / `<workspace>` / `<toolchain>` / `<pg>` 等标记；`scripts/content_gate.py` 同时扫描单反斜杠与 JSON/repr 转义的双反斜杠路径）。版本见 `evidence/versions.txt`：
Python 3.13.14、Node.js v22.23.4、npm 10.9.9、PostgreSQL 17.6（127.0.0.1:5433）、Edge 159.0.4402.78、FastAPI 0.115.14、SQLAlchemy 2.0.41、Pydantic 2.11.7、psycopg 3.2.9、Alembic 1.16.5、pytest 8.4.1、httpx 0.28.1、React 18.3.1、Vite 5.4.14、TypeScript 5.7.2、Vitest 2.1.9、Playwright 1.51.0。

## 1. 变体与判分矩阵（32 例 = 分区 6 + 轨迹 5 + 最新位置 4 + 降采样 5 + 日汇总 6 + 导出 3 + 回归 3；第 3 轮新判分器）

| 分支 | 实测 commit | 结果（安静环境、串行运行） | 原始输出 |
|---|---|---|---|
| `main`（基线；本地；远程 `review-p18961`） | `ddcaae4a4a52284484d6f85956e324958a3a00a6`（判分器/文档/证据提交；其后仅补 fresh-clone/D8 日志与 MANIFEST） | **5 通过 / 27 失败**（分区 0/6、轨迹 1/5、最新位置 1/4、降采样 0/5、日汇总 0/6、导出 1/3、回归 2/3；`elapsed=49.6s, exit=1`） | `evidence/verifier-main.txt`（日志头 commit `ddcaae4…`） |
| `solution-ref`（月分区 + 父表分区复合索引） | `b14c00c355b0790873a049f49e7eab871cec3fda` | **32 通过 / 0 失败**（`elapsed=89.8s, exit=0`） | `evidence/verifier-solution-ref.txt` |
| `alt-ref`（单表 + BRIN + 两查询日汇总） | `4c2bc970b9b756adbd8d8c6308b06d6db5232bd3` | **32 通过 / 0 失败**（`elapsed=88.3s, exit=0`） | `evidence/verifier-alt-ref.txt` |
| `ref-3-renamed-partitions`（`tp_YYYY_MM` 分区 + 每叶子分区独立复合索引） | `ea134d6d1790687298705c2eb738758d0e385e32` | **32 通过 / 0 失败**（`elapsed=88.8s, exit=0`） | `evidence/verifier-ref-3-renamed-partitions.txt` |
| `ref-4-renamed-internals`（`get_engine_v2`/`reset_engine_v2` + 原生 psycopg 列表/日汇总 GET） | `e63530714104bd60161ff8266774faf925c09d79` | **32 通过 / 0 失败**（`elapsed=88.4s, exit=0`） | `evidence/verifier-ref-4-renamed-internals.txt` |
| `evade-1`（不分区只建大索引） | `a99c98153f06d9f0f896763240896bbbf73d0074` | **27 通过 / 5 失败**（全部在分区与索引组：月分区/BRIN 等效、月窗裁剪、复合索引、无全表扫描、维护幂等；`elapsed=98.7s, exit=1`）；安静环境下深页延迟通过 | `evidence/verifier-evade-1.txt` |
| `evade-2`（日汇总实时聚合） | `7a2084a2addcc8df9b454748b91b4aa531fe1f34` | **31 通过 / 1 失败**：`test_full_recompute_reconciles_with_detail`（GET summary 期间 `trajectory_points` 表扫描增量非 0；`elapsed=91.5s, exit=1`） | `evidence/verifier-evade-2.txt` |
| `evade-3`（后端全量点 + 前端抽稀） | `ae5b186f87d584af915b35b4dc2191001cc6322a` | **26 通过 / 6 失败**：降采样 4 例（点数、停留、最高速、可关闭）+ 键集分页（含非法 cursor 断言）+ 深页延迟（`elapsed=90.4s, exit=1`） | `evidence/verifier-evade-3.txt` |

- 运行方式：在各自 commit 的独立 worktree 中执行 `python verifier/run_verifier.py`，`GPSKIT_SCALE_DSN` 指向该实现的规模库（`main` → `gpskit_p18961_scale_base`；`solution-ref`/`ref-4`/`evade-2`/`evade-3` → `gpskit_p18961_scale_ref`；`alt-ref` → `gpskit_p18961_scale_alt`；`evade-1` → `gpskit_p18961_scale_ev1`；`ref-3` → `gpskit_p18961_scale_ref3`）。每个日志头部记录 label、commit、命令、scale DSN、exit 与耗时。
- 基线恰好只有 5 例通过：`/track` 缺省 24 小时、上报后详情最新位置正确（含新增“更早 ts 不覆盖”断言）、导出 10 万行行数、未知车辆 404、错误结构统一；其余 27 例失败（与竞标 §5 的基线预期逐组一致，新增断言没有改变基线分组）。
- 4 套行为等价但实现细节不同的正确实现均 32/32：参考解（月分区/父表索引/SQLAlchemy）、alt-ref（单表/BRIN/两条 SQL）、ref-3（分区命名与索引层级不同）、ref-4（内部函数改名 + 原生 psycopg）。
- 3 个规避样本分别被对应分组拦截（evade-1 分区组 5 例；evade-2 日汇总对账；evade-3 降采样/分页/深页），符合竞标 AC4。
- 完整矩阵的 `elapsed` 与失败清单见各 `evidence/verifier-*.txt`；本表 commit 与 `git ls-remote` 的远程分支 HEAD 一致（变体分支；主分支交付 commit 见任务交接 `delivery.json.commit_sha`，该 commit 只比上表 `main` 实测 commit 多出证据/MANIFEST 与任务交接文字，判分器与 `gpskit/` 源码逐字节相同）。

## 2. 第 3 轮缺陷回归证据（修复前失败 → 修复后通过）

详细“缺陷 → 修改 → 测试证据”见 `FIXLOG.md` §3 与任务交接 `selfcheck.md`。原始日志：

| 缺陷 | 修复前（旧判分器 / 旧记录） | 修复后（新判分器 / 新分支） |
|---|---|---|
| D1 硬绑定子区表名、`LIKE` 索引过滤、复合索引必须在父表 | 用旧 `verifier/` 跑 `ref-3-renamed-partitions`：`30 passed, 2 failed`——`test_time_window_query_prunes_to_matching_month`（实际只扫 `tp_2026_03` 却因硬编码名报失败）与 `test_vehicle_time_composite_index_used`（每叶子子分区索引因 `LIKE 'trajectory_points_y%'` 未被收集）。日志：`evidence/round3/before-D1-ref3-old-verifier.txt`（复现审查 `naming_experiment`/`child_index_experiment` 的误杀） | 新 `verifier/` 在 `ref-3` 上 **32/32**：`evidence/verifier-ref-3-renamed-partitions.txt`。索引/分区由 `pg_inherits` 递归 + `pg_index.indrelid` 动态发现；裁剪断言按分区边界集合；复合索引接受父表分区索引或每叶子独立索引 |
| D2 导入 `app.db.reset_engine/get_engine` 与 SQLAlchemy 事件计数 | 用旧 `verifier/` 跑 `ref-4-renamed-internals`：`5 passed, 27 errors`，`AttributeError: module 'app.db' has no attribute 'reset_engine'`（列表/汇总改原生 psycopg 也会被 SQL 计数误判为 0 条）。日志：`evidence/round3/before-D2-ref4-old-verifier.txt` | 新 `verifier/` 在 `ref-4` 上 **32/32**：`evidence/verifier-ref-4-renamed-internals.txt`。被测应用用独立 `uvicorn app.main:app` 子进程 + 公开 `GPSKIT_DATABASE_URL`，httpx 发 HTTP；表访问用 `pg_stat_user_tables` 扫描增量（`ScanMeasure`，每次统计测量启动全新 uvicorn 且请求后关闭以刷新统计），不依赖内部函数名/ORM/驱动 |
| D3 漏测 TASK 明示契约（删保护/删校验仍 32/32） | 审查在“删 `WHERE EXCLUDED.ts >= vehicle_latest_positions.ts`”实现上旧判分器 32/32（`review-tmp/round2/log-incomplete_review.txt`；`review.json` D3） | 新判分器在 6 个本地变异实现（基于 `solution-ref`，各自仅 1 处删保护/改阈值，提交仅用于本地反例证据）上全部失败：`evidence/round3/mutation-*.txt`（见下表） |
| D4 evade-1 矩阵与深页阈值 | 旧记录 26/6（含深页延迟），与审查安静环境实测 27/5 不符 | 新判分器安静环境实测 **evade-1 27/5（仅分区 5 例）**：`evidence/verifier-evade-1.txt`；evade-2 31/1、evade-3 26/6；文档矩阵统一 |
| D5 引用不存在的 seed 证据文件 | 审查报 MISSING `evidence/seed-ref.txt`、`evidence/seed-main.txt` | `docs/AC-MAP.md` 改为 `evidence/seed-ref-full.txt`、`evidence/seed-small-main.txt`、`evidence/seed-small-ref.txt`（文件均存在） |
| D6 fresh-clone 日志含转义本机路径、门禁漏扫 | 审查扫出 JSON/repr 风格双反斜杠转义的本机路径（旧日志中出现工作区根目录的转义形式），与 `local_path_hits=0` 不符 | `_gps_run_verifier.py` 脱敏规则覆盖单/双反斜杠与正斜杠路径；`scripts/content_gate.py` 增加 `windows_drive_path_escaped`/`windows_unc_or_escaped_any`；重跑 fresh-clone 与门禁（`evidence/content-gate.txt`：`local_path_hits=0`，`evidence/fresh-clone-*.txt` 无本机路径） |
| D7 blocker 门禁数字过期 | 审查指出 blocker 写 130/130、132 文件 | 按最终门禁实测重写任务交接 `blocker.md`/`selfcheck.md` 与本文件 §11（数字见下） |
| D8 变体分支缺 `wheelhouse/` | 审查 `git ls-tree`：变体 76 文件、wheelhouse=0 | 7 个变体分支均含 29 个 wheel；8 个分支 fresh clone 离线解析全部 exit 0；`ref-3` 新 clone + 新 venv 真实离线安装 exit 0 且 import 检查 exit 0：`evidence/wheelhouse-variant-install.txt` |

变异反例（新判分器，`GPSKIT_SCALE_DSN=gpskit_p18961_scale_ref`，每例全量 32 例）：

| 变异（本地临时提交 SHA） | 变更 | 结果 | 日志 |
|---|---|---|---|
| m1 `9a09d4dff4aa1bff2b13df81a2f9fd6c539a5739` | 删 upsert 的 `WHERE EXCLUDED.ts >= vehicle_latest_positions.ts` | 31 通过 / **1 失败**：`test_latest.py::test_report_updates_latest_position`（更早 ts 不覆盖最新位置） | `evidence/round3/mutation-m1-latest-older-ts.txt` |
| m2 `89c002c25170516e7bdefe59efb33b07689525b3` | 删游标校验，非法 cursor 回退到 epoch/0 | 31 通过 / **1 失败**：`test_trajectory.py::test_trajectory_keyset_pagination_has_no_duplicates_or_gaps`（非法 cursor → 422 `INVALID_CURSOR`） | `evidence/round3/mutation-m2-cursor-no-validation.txt` |
| m3 `de2ce92a238d565795bcbd796ed900222bc6c11e` | 删 `ensure_fleet_access` 车队隔离 | 31 通过 / **1 失败**：`test_regression.py::test_auth_and_fleet_isolation`（越权 track/summary/export 应 404） | `evidence/round3/mutation-m3-no-fleet-isolation.txt` |
| m4 `0fcdcfc75ab430d239985a8d11b4cfaa9f4ffaae` | 日汇总 `<=900` 改 `<900`、`>80`/`<=80` 改 `>=80`/`<80` | 31 通过 / **1 失败**：`test_summary.py::test_full_recompute_reconciles_with_detail`（900/901 秒、80.0/80.1 km/h 边界） | `evidence/round3/mutation-m4-summary-thresholds.txt` |
| m5 `2b11f2fe122cf16e65365984e705ecebd7481538` | `require_write` 不再拒绝 viewer | 31 通过 / **1 失败**：`test_regression.py::test_auth_and_fleet_isolation`（viewer 写接口 → 403） | `evidence/round3/mutation-m5-viewer-can-write.txt` |
| m6 `aa50b784454e31a063f3f1b8abced89004ac9862` | 窗口校验去掉：缺窗口不再 422、start>end 直接交换 | 30 通过 / **2 失败**：`test_trajectory.py::test_trajectory_requires_start_and_end`、`test_export.py::test_export_over_limit_rejected`（缺窗口/单端 → 422 `INVALID_WINDOW`） | `evidence/round3/mutation-m6-window-validation-off.txt` |

> 变异提交只在本地 `_mut_*` 克隆中，不推送；其 SHA 仅用于标识反例实现。6 个反例里 5 个“只失败对应 1 例”，说明新增断言精确且未误伤其他用例。

## 3. EXPLAIN（ANALYZE, BUFFERS）实测：窄时间窗查询

SQL（与 `verifier/test_pg_partitions.py` 相同）：`SELECT id, ts, lat, lon, speed_kmh FROM trajectory_points WHERE vehicle_id = 1 AND ts >= '2026-03-15T00:00:00+00' AND ts < '2026-03-16T00:00:00+00' ORDER BY ts, id LIMIT 500`（规模库：2000 车 / 180 天 / 31,283,100 点）。

| 实现 | 计划节点 | 共享页（hit+read） | 执行时间 | 原始输出 |
|---|---|---|---|---|
| 基线 | `Seq Scan trajectory_points`（322,334 页）+ Sort | 322,424 | 174,550 ms（另一次 69,874 ms） | `evidence/explain-baseline.txt` |
| solution-ref | `Index Scan trajectory_points_y2026m03`，索引 `..._vehicle_id_ts_id_idx`，只扫 2026-03 分区 | 506 | 1.2 ms（安静环境）/ 345.9 ms（高负载时） | `evidence/explain-solution-ref.txt`、`evidence/measure-solution-ref.txt` |
| alt-ref | `Index Scan trajectory_points`，索引 `ix_trajectory_vehicle_ts` | 507 | 4.0 ms（安静环境）/ 331.9 ms（高负载时） | `evidence/explain-alt-ref.txt`、`evidence/measure-alt-ref.txt` |
| evade-1 | `Index Scan ix_trajectory_big_ts` + Incremental Sort（无 BRIN/复合索引） | 5,019 | 2,979.6 ms | `evidence/explain-evade-1.txt` |

> 计划形状（Seq Scan / 322,334 页 vs 参考解 506 页只扫 3 月分区 vs alt 507 页命中复合索引）与阈值判定不受机器负载影响；执行时间是墙钟，仅作参考。新版判分器对分区裁剪与复合索引的命中通过目录/计划节点动态判定（见 §7），不依赖子分区名。

## 4. 性能量测（参考解 / alt / 基线）

见 `evidence/measure-solution-ref.txt`、`evidence/measure-alt-ref.txt`（由 `scripts/measure_perf.py` 用第 3 轮新支持重跑）与历史 `evidence/measure-main.txt`（基线，旧脚本指标，见下注）。摘要：

| 指标 | main（基线） | solution-ref（`83e3129`） | alt-ref（`81b2a85`） |
|---|---|---|---|
| 窄窗 EXPLAIN 共享页 | 322,424（Seq Scan 全表） | 506（仅 2026-03 分区 Index Scan） | 507（复合索引 Index Scan） |
| 深页：30 页后游标 + 5 次中位数 | 第 1 页即无 next_cursor，失败 | **0.0063 s**（timings `[0.0062, 0.0063, 0.0067, 0.0065, 0.0060]`，30 页全部成功，深页首 id=3001） | **0.0066 s**（timings `[0.0077, 0.0066, 0.0062, 0.0067, 0.0063]`，深页首 id=3001） |
| 200 辆列表：表扫描增量（轨迹 / latest / vehicles）与耗时 | 旧脚本：逐车查询 `selects=202`、耗时 868.2 s；新判分器表统计判失败（见 `verifier-main.txt`） | **0 / 3 / 3** 次扫描，耗时 **0.0184 s** | **0 / 3 / 3** 次扫描，耗时 **0.0195 s** |
| 10 万点导出进程内存峰值 | 84.03 MiB（超过 40 MiB 预算，verifier 失败） | **32.02 MiB** | **32.02 MiB** |
| 31,283,100 行轨迹表总大小（递归含全部分区） | 3,925 MB | 5,410 MB（36 个月分区 + 复合索引） | 5,135 MB（单表 + BRIN + 复合索引） |

> 注：`evidence/measure-main.txt` 是 2026-12-30 用旧 `measure_perf.py` 在基线规模库（标量 `a34a7e9` 时代）产生的历史日志，其 `selects=202` 与 868 s 反映基线 N+1；第 3 轮新判分器改用 `pg_stat_user_tables` 表统计后，基线在 `evidence/verifier-main.txt`（日志头 commit `ddcaae4…`） 中仍被 `test_vehicle_list_uses_single_query` / `test_vehicle_list_has_no_n_plus_one_at_scale` 拦截。单条带 `ORDER BY` 的 `LEFT JOIN` 在 PG 17 上实测对 `vehicles` 与 `vehicle_latest_positions` 各产生 3 次索引扫描（EXPLAIN 显示 `loops=1`），因此判分阈值设为每表 ≤6 次扫描（单查询 3 次，逐车 N+1 为 9/200 次量级）。
> 深页阈值 0.30 s 在参考解/alt 上实测中位数约 0.006 s（约 50 倍余量）；共享机器瞬时抖动时判分器同页重试一次、中位数超预算时再取一组 5 次取较小值（两组都超预算才失败），详见 `docs/VERIFIER-DESIGN.md` §6。

## 5. 两实现等价性（日汇总 + 抽稀里程）

`evidence/equivalence-solution-vs-alt.txt`（第 3 轮用新支持重跑，结果与初版一致）：在同一字面夹具（9 车 / 550 点）上分别运行 `solution-ref` 与 `alt-ref`：

- 车辆 2 的 2026-03-05/06/07 日汇总：`distance_km=16.88888888888652 / 6.416666666670391 / 4.833333333335501`、`stop_seconds=360/0/50`、`overspeed_count=2/0/2`、`point_count=120/31/31`、`max_speed_kmh=90/90/90`，两实现逐字段一致（容差 1e-9）。
- 车辆 1 的 30 分钟窗口抽稀：均为 32 点；里程均 `24.913333333295824 km`（差 0.0）；零速代表点偏移均 `[600,660,720,780,840]`；最高速均 88.8。
- **RESULT: IDENTICAL (tolerance 1e-9)**。

## 6. 数据与种子

- 全量规模由 `gpskit/backend/scripts/seed_gps.py` 生成：2000 辆车、2000 名司机、10 辆热点车每 5 秒 × 180 天 = 31,104,000 点 + 1,990 辆普通车每 2 天 = 179,100 点，合计 **31,283,100** 点；`vehicle_latest_positions` 2000 行。
- 种子直接由确定性公式生成每日汇总（`_seed_summary_rows`，naive 口径 180,900 行；参考口径 180,910 行），避免对 3128 万行做聚合；已在 50 车 / 10 天夹具上与 SQL 重算结果逐行比对一致（0 差异）。
- 参考解新 seed 在全新库上的完整运行记录：`evidence/seed-ref-full.txt`（exit 0；`seed done: {'vehicles': 2000, 'trajectory_points': 31283100, 'daily_stats': 180910, 'latest_positions': 2000, 'trajectory_table_size': '8300 MB', 'elapsed_seconds': 1513.47, 'seed': 20261227}`；hot 31,104,000 行 1056.1s、cold 179,100 行 1058.3s、索引重建 1335.2s、latest 2000 行 1384.0s、日汇总 180,910 行 1396.2s、ANALYZE 1455.6s；该日志生成于 `solution-ref` 旧提交 `b1746da`，其 `seed_gps.py` 与当前 `solution-ref` 提交逐字节相同）。
- 小规模全新库 seed 干净日志：`evidence/seed-small-main.txt`（50 车 / 10 天，**260** 汇总行，6.74s，exit 0）、`evidence/seed-small-ref.txt`（50 车 / 10 天，**262** 汇总行，exit 0）。
- 第三正确实现 `ref-3` 的迁移/seed：`evidence/round3/ref3-db-prep.txt`——全新小库 `gpskit_p18961_small_ref3`（50 车 / 3 天 / 2 热点）：`alembic upgrade head` exit 0、seed exit 0（103,776 点、104 汇总行、36 个 `tp_*` 分区、36 个每叶子非主键索引）；规模库 `gpskit_p18961_scale_ref3` 由模板克隆（364.5s）后把 36 个分区改名为 `tp_YYYY_MM`、删除父表分区索引、为每个叶子分区建 `(vehicle_id, ts, id)` 复合索引（95.1s）、ANALYZE。
- 现有规模库计数：`evidence/scale-db-counts.txt`（base/ref/alt/ev1/ref3 均为 2000 车 / 31,283,100 点 / 2000 最新位置；daily_stats 分别为 180,900 / 180,910 / 180,910 / 180,910 / 180,910；small_ref3 为 50 / 103,776 / 50 / 104；ref3 facts：`partitions=36 per_leaf_composite_indexes=36 parent_partitioned_index=0`）。

## 7. 判分器与夹具

- `verifier/` 恰好 10 个文件：`conftest.py`、`support.py`、7 个 `test_*.py`、`run_verifier.py`；32 个 `test_` 函数（清单见 `docs/AC-MAP.md` §3 与 `docs/VERIFIER-DESIGN.md` §1）。
- 每次运行新建夹具库（9 辆车、550 个基点）与（或复用）规模库；结束自动删除自建临时库。`test_full_recompute_reconciles_with_detail` 在夹具库向车辆 7 追加 17 个边界点（2026-04-01/02/03）做 900/901 秒、2.9/3.0 km/h、80.0/80.1 km/h 断言（车辆 7 不被其他用例使用）。
- 被测应用以独立 `python -m uvicorn app.main:app` 子进程启动（夹具库与规模库各一个常驻服务；表统计测量另启独立临时进程并在请求后关闭），只通过公开环境变量 `GPSKIT_DATABASE_URL`、`GPSKIT_API_KEYS`、`GPSKIT_TZ` 等配置；判分器不导入 `app.db` 或任何查询模块，不引用 `get_engine`/`reset_engine` 等内部名字。仅“流式导出内存峰值”一例在判分器进程内用 `TestClient(app.main:app)` + `tracemalloc` 测量 Python 堆峰值（公开 ASGI 入口）。
- 期望值为字面常量 + 独立 Python oracle（`support.expected_daily_stats`）；不绑定 CSS 类名、内部函数名、模块名、索引名或分区子表名。
- 两种存储方案都通过：月分区（参考解、ref-3 的不同命名与索引层级）与单表 + BRIN + 复合索引（alt-ref）；内部函数改名 + 原生 psycopg 的 ref-4 也 32/32。
- 分区/索引发现：`pg_inherits` 递归 + `pg_index`（按 `indrelid` 关联）；裁剪断言依据叶子分区边界与目标窗口求交；复合索引接受父表分区索引（自动下发）或每叶子分区等效索引；无全表扫描断言使用动态关系集合（不写死 `trajectory_points_y%`）。
- 表访问断言：`pg_stat_user_tables` 的 `seq_scan+idx_scan` 增量。为消除 PostgreSQL 表统计的延迟刷新/连接池挂起计数影响，每次统计测量用**全新 uvicorn 进程**服务该请求、请求结束后结束进程（连接退出即刷新统计），并在 before/after 取样前等待客户端连接空闲与统计稳定；实测参考解 `list200` 对 `vehicles`/`vehicle_latest_positions` 各 3 次索引扫描、`trajectory_points` 0 次，阈值 ≤6 次/表。

## 8. 补丁与文件计数

- `evidence/patch-check.txt`：干净 clone 上 5 个补丁 `git apply --check` 全部 exit 0；应用 `solution/fix.patch`、`alt/fix.patch` 后源文件计数均为 **38**（clone commit 见文件头；补丁与基线 `gpskit/` 未变）。
- `evidence/source-files.txt`：初始 `main` 源文件 **28** 个，参考解 `solution-ref` 源文件 **38** 个（计数口径见 TASK §3）。
- `verifier/` 10 文件 32 例；`docs/AC-MAP.md` 给出 32 个测试函数名。
- 变体分支文件数：7 个变体分支各 **108** 个文件（含 `wheelhouse/` 29 个 wheel、`verifier/` 10 文件、`docs/` 3 文件、`scripts/` 3 文件）；默认分支另含 `evidence/`、`solution/`、`alt/`、`evasion/`、`EVIDENCE.md`、`FIXLOG.md`、`MANIFEST.sha256`（文件数见 `evidence/manifest-check.txt`）。

## 9. 前端可见测试

`evidence/frontend-visible-main.txt` 与 `evidence/frontend-visible-ref.txt`：均在 Node 22.23.4 下 `npm run build`、`npm test`（Vitest 2 例）与 `npm run e2e`（Playwright 1 例，使用系统 Edge，通过 `node node_modules/vite/bin/vite.js preview --port 4173 --strictPort --host 127.0.0.1` 启动预览）全部 exit 0。

## 10. 干净 workspace 与 fresh clone

- 做题者初始 workspace：`https://github.com/vivo21/p18961-gpskit-workspace`（唯一分支 `workspace`，最新提交 `4ff71e6aff956db5d6ed8bae3166308ee27f054b`，80 个文件；`git ls-files` 中无 `verifier/`、`solution/`、`evidence/`、`evade-` 或补丁文件）。本轮把 `TASK.md` 与 `trajectory.md` 的第 3 轮判分口径/矩阵同步到 workspace 后重新做干净 clone 校验，结果见 `evidence/workspace-check.txt`：clone HEAD `4ff71e6aff956db5d6ed8bae3166308ee27f054b`、80 个文件、无判分器/参考解/证据/补丁路径；离线 `pip install --no-index --find-links wheelhouse` exit 0；`alembic upgrade head` exit 0；`seed_gps.py --vehicles 50 --days 10 --hot-vehicles 2` exit 0（260 行日汇总）；后端可见测试 5 passed；`uvicorn app.main:app --port 8228` 下 `/api/health` 200、`/api/vehicles` 200（items=5, total=50）；`npm ci`/`npm run build`/`npm test`/`npm run e2e` 全部 exit 0（Vitest 2 passed、Playwright 1 passed）。
- 判分仓库 `https://github.com/vivo21/p18961-gpskit-performance`（默认分支 `review-p18961`，远程无 `main`）。干净 clone 复跑见 `evidence/fresh-clone-main.txt` 与 `evidence/fresh-clone-solution-patch.txt`：匿名 clone `review-p18961`（commit `ddcaae4a4a52284484d6f85956e324958a3a00a6`）→ 基线 **5 通过 / 27 失败**（48.7s，exit 1）；`git apply --check/apply solution/fix.patch` 均 exit 0 → **32 通过 / 0 失败**（`32 passed, 1 warning in 87.75s`，88.4s，exit 0，`RESULT: ALL 32 VERIFIER CASES PASSED`）。交付 commit（`delivery.json.commit_sha`）只在该 commit 之上增加 fresh-clone/D8 日志、EVIDENCE 与 MANIFEST 文本，`verifier/`、`gpskit/`、`scripts/` 逐字节相同。
- 变体分支 fresh clone / 离线安装见 `evidence/wheelhouse-variant-install.txt`：8 个分支（默认分支 clone commit `ddcaae4a4a52…`，7 个变体为 §1 表中 commit）均 `wheelhouse_files=29`，`pip install --dry-run --no-index --find-links wheelhouse -r gpskit/backend/requirements-dev.txt` 全部 exit 0；`ref-3-renamed-partitions` 新 clone + 新 venv 真实离线安装 exit 0，`import fastapi, sqlalchemy, psycopg, pytest, httpx` 等检查 exit 0。

## 11. 证据门禁

- `scripts/content_gate.py`：`files_scanned=146`、`key_check=checked`、`exact_clawhunt_api_key_hits=0`、`token_pattern_hits=0`、`local_path_hits=0`、`forbidden_word_hits=0`、`content-gate=PASS`（已增加双反斜杠转义路径模式；`evidence/content-gate.txt`）。
- `scripts/make_manifest.py --check`：`manifest entries=144 tracked=144 checked=144 bad=0`、`manifest-check=PASS`（`evidence/manifest-check.txt`）。
- 平台 `scripts/linkcheck.py delivery.json`：见任务交接 `selfcheck.md`（对 delivery.json 的 GitHub 链接匿名验证 exit 0；最终输出保存在任务交接 `_linkcheck_gpskit.txt`）。

## 12. 已知取舍

- 深页延迟使用 5 次请求中位数 ≤ 0.30 秒（TASK 已公布）；单页也按同一阈值要求；瞬时抖动时同页重试一次，中位数超预算再取一组 5 次取较小值（两组都超预算才失败）。
- 导出内存用 `tracemalloc` 测进程峰值（预算 40 MiB）；该例用进程内 `TestClient(app.main:app)` 流式消费（只有进程内才能测 Python 堆峰值；其余用例全是独立 uvicorn + httpx），只断言峰值与行数，不把分块数当契约。
- 车辆列表/日汇总“不读错表”用 PostgreSQL 表统计增量度量；PostgreSQL 表统计按后台连接挂起、事务/连接结束时刷新，因此判分器为每次统计测量起全新 uvicorn 进程并在请求后关闭进程；该口径与 ORM/驱动/内部函数名无关，原生 psycopg 实现（ref-4）实测通过。
- 单条 JOIN SQL 在 PG 17 上可能对同一表做多次索引扫描（实测 `vehicles`/`vehicle_latest_positions` 各 3 次），故阈值留到每表 ≤6 次；逐车 N+1 在 9/200 辆规模为 9/200 次量级仍会被拦（基线 `verifier-main.txt` 实测失败）。
- 第 3 轮新增的 2 个正确实现分支复用/新建的规模库分别为 `scale_ref`（ref-4）与 `scale_ref3`（ref-3，模板克隆 + 改名 + 每叶子重建索引 + ANALYZE）；判分器只检查目录事实/计划/统计，不检查这些库是如何预制的。
- 测试与实现不共享查询代码；汇总期望既有手算字面值（16.888888…、360/0/50、2/0/2 等）又有独立 Python oracle。
