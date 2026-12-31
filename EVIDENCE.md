# EVIDENCE · 实测账本（p18961 / gpskit，按中标竞标原文重建；第 3 轮审查缺陷修复后 + 2026-12-31 恢复轮第 1 轮审查修复后；返工 V2 并入独立工程师复核记录 §13）

所有数字来自本仓库脚本在 2026-12-30（重建与初版矩阵）与 2026-12-31（第 3 轮修复后、恢复轮第 1 轮修复后）的实测；原始输出在 `evidence/`（本机路径已脱敏为 `<repo>` / `<task>` / `<user>` / `<node>` / `<workspace>` / `<toolchain>` / `<pg>` 等标记；`scripts/content_gate.py` 同时扫描单反斜杠与 JSON/repr 转义的双反斜杠路径）。版本见 `evidence/versions.txt`：
Python 3.13.14、Node.js v22.23.4、npm 10.9.9、PostgreSQL 17.6（127.0.0.1:5433）、Edge 159.0.4402.78、FastAPI 0.115.14、SQLAlchemy 2.0.41、Pydantic 2.11.7、psycopg 3.2.9、Alembic 1.16.5、pytest 8.4.1、httpx 0.28.1、React 18.3.1、Vite 5.4.14、TypeScript 5.7.2、Vitest 2.1.9、Playwright 1.51.0。

## 1. 变体与判分矩阵（32 例 = 分区 6 + 轨迹 5 + 最新位置 4 + 降采样 5 + 日汇总 6 + 导出 3 + 回归 3；恢复轮第 1 轮修复后）

| 分支 | 实测 commit | 结果（安静环境、串行运行） | 原始输出 |
|---|---|---|---|
| `main`（基线；本地；远程 `review-p18961`） | `0171a9661af26c2e1a5339c535004ec2a33ed41f`（判分器/文档提交；后续仅补证据与 MANIFEST） | **5 通过 / 27 失败**（分区 0/6、轨迹 1/5、最新位置 1/4、降采样 0/5、日汇总 0/6、导出 1/3、回归 2/3；`elapsed=52.1s, exit=1`）；列表协议计数实测 202 条业务 SQL（count + items + 逐车查询） | `evidence/verifier-main.txt`（日志头 commit `0171a966…`） |
| `solution-ref`（月分区 + 父表分区复合索引） | `738ed21ac2e47870191366dafb48f9572142fc37` | **32 通过 / 0 失败**（`elapsed=88.2s, exit=0`） | `evidence/verifier-solution-ref.txt` |
| `alt-ref`（单表 + BRIN + 两查询日汇总） | `6eade6126edc804001ae91e6ceaf9cf9636cacb5` | **32 通过 / 0 失败**（`elapsed=86.7s, exit=0`） | `evidence/verifier-alt-ref.txt` |
| `ref-3-renamed-partitions`（`tp_YYYY_MM` 分区 + 每叶子分区独立复合索引） | `d07c2b116b74bc8875dac3575c6e0a64f8e9d841` | **32 通过 / 0 失败**（`elapsed=88.2s, exit=0`） | `evidence/verifier-ref-3-renamed-partitions.txt` |
| `ref-4-renamed-internals`（`get_engine_v2`/`reset_engine_v2` + 原生 psycopg 列表/日汇总 GET） | `5052e6a9c8aa2e072c09d84466c79f9235fa638a` | **32 通过 / 0 失败**（`elapsed=87.1s, exit=0`） | `evidence/verifier-ref-4-renamed-internals.txt` |
| `evade-1`（不分区只建大索引） | `1732513a0dadf64cf4bb15d2d33c7e5442e966e6` | **27 通过 / 5 失败**（全部在分区与索引组：月分区/BRIN 等效、月窗裁剪、复合索引、无全表扫描、维护幂等；`elapsed=96.9s, exit=1`）；安静环境下深页延迟通过 | `evidence/verifier-evade-1.txt` |
| `evade-2`（日汇总实时聚合） | `1f3834263078bca514348eed102e255024e6032f` | **31 通过 / 1 失败**：`test_full_recompute_reconciles_with_detail`（GET summary 期间 `trajectory_points` 表扫描增量非 0；`elapsed=86.7s, exit=1`） | `evidence/verifier-evade-2.txt` |
| `evade-3`（后端全量点 + 前端抽稀） | `7ed4026f8a07436197a160d51edfc931cfe49373` | **26 通过 / 6 失败**：降采样 4 例（点数、停留、最高速、可关闭）+ 键集分页（含非法 cursor 断言）+ 深页延迟（`elapsed=89.8s, exit=1`） | `evidence/verifier-evade-3.txt` |

- 运行方式：在各自 commit 的独立 worktree 中执行 `python verifier/run_verifier.py`，`GPSKIT_SCALE_DSN` 指向该实现的规模库（`main` → `gpskit_p18961_scale_base`；`solution-ref`/`ref-4`/`evade-2`/`evade-3` → `gpskit_p18961_scale_ref`；`alt-ref` → `gpskit_p18961_scale_alt`；`evade-1` → `gpskit_p18961_scale_ev1`；`ref-3` → `gpskit_p18961_scale_ref3`）。每个日志头部记录 label、commit、命令、scale DSN、exit 与耗时。
- **车辆列表「恰好 1 条业务 SQL」**：两个列表用例用判分器进程内的本地 PostgreSQL 协议计数代理（`PgStatementProxy`）统计一次 `GET /api/vehicles` 期间执行的业务 SELECT/WITH（排除 `SELECT 1` 探活与驱动初始化查询），要求恰好 1 条（含 total）。4 套正确实现均为 1 条（见 §4 `measure-*.txt` 的 `business_sql=1`）；基线为 2+N 条（200 辆规模实测 202 条）；**把列表拆成 count + items 两条 SQL 的反例（m7）实测 30 通过 / 2 失败**（`evidence/round4/mutation-m7-two-query-list.txt`），同一反例在修复前旧判分器下 32/32 被放行（`evidence/round4/before-D1-twoquery-old-verifier.txt`）。
- 基线恰好只有 5 例通过：`/track` 缺省 24 小时、上报后详情最新位置正确（含“更早 ts 不覆盖”断言）、导出 10 万行行数、未知车辆 404、错误结构统一；其余 27 例失败（与竞标 §5 的基线预期逐组一致，新增断言没有改变基线分组）。
- 4 套行为等价但实现细节不同的正确实现均 32/32：参考解（月分区/父表索引/SQLAlchemy）、alt-ref（单表/BRIN/两条 SQL）、ref-3（分区命名与索引层级不同）、ref-4（内部函数改名 + 原生 psycopg）。
- 3 个规避样本分别被对应分组拦截（evade-1 分区组 5 例；evade-2 日汇总对账；evade-3 降采样/分页/深页），符合竞标 AC4。
- 完整矩阵的 `elapsed` 与失败清单见各 `evidence/verifier-*.txt`；本表变体 commit 与 `git ls-remote`/GitHub API 的远程分支 HEAD 一致；主分支交付 commit（`delivery.json.commit_sha`）只比上表 `main` 实测 commit 多出证据/MANIFEST 与任务交接文字，判分器与 `gpskit/` 源码逐字节相同。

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

### 2.1 恢复轮第 1 轮独立审查（受审 commit 3e1c1f78，2026-12-31）的 3 条缺陷修复证据

| 缺陷 | 修复前（旧判分器 / 旧元数据） | 修复后（新判分器 / 新文档与交付元数据） |
|---|---|---|
| D1 high：竞标明示「车辆列表 1 次查询 / 列表查询数为 1」被第 3 轮弱化为「不扫 `trajectory_points` + 每表表扫描 ≤6 次 / 1 条 SQL（或等效批量查询）」，把列表拆成 count + items 两条 SQL 的实现仍 32/32 放行 | 旧判分器（3e1c1f78 的 verifier）在 m7（基于 solution-ref，仅改 `gpskit/backend/app/query_latest.py`：去 `count(*) OVER()`，改为先 `SELECT count(*) FROM vehicles ...` 再查 items；1 文件，2 条业务 SQL）上 `32 passed, 0 failed, elapsed=88.9s, exit=0`、`RESULT: ALL 32 VERIFIER CASES PASSED`：`evidence/round4/before-D1-twoquery-old-verifier.txt`（复现审查 `review-tmp/round3/log-twoquery_review.txt` 与自建边界 44/44 `boundary_wt_twoquery.txt`） | 判分器新增 `PgStatementProxy` 本地协议计数代理（应用 → 代理 → PG；解析 Parse/Bind/Execute 与 simple query，只计业务 SELECT/WITH，排除 `SELECT 1` 与驱动初始化），`test_latest.py` 两个列表用例断言 `GET /api/vehicles` 请求期间业务 SQL 恰好 1 条：m7 为 **30 passed / 2 failed**（`test_vehicle_list_uses_single_query`、`test_vehicle_list_has_no_n_plus_one_at_scale`，断言“实际 2 条业务 SQL”）：`evidence/round4/mutation-m7-two-query-list.txt`；4 套正确实现 32/32；基线 5/27（列表 202 条业务 SQL）；evade-1/2/3 仍 27/5、31/1、26/6；`TASK.md` §4.2/§5、`trajectory.md`、`README.md`、`docs/VERIFIER-DESIGN.md`、`docs/AC-MAP.md`（新增 §2.3 记录误弱化与恢复依据）已恢复严格口径 |
| D2 low：TASK/README 自述「独立 uvicorn 子进程 + 纯 HTTP、不导入 app.db 等内部模块」，但“导出 10 万点内存峰值”一例在判分器进程内 `from app.main import app` 并用 `TestClient` | 审查 D2（`TASK.md` §5/§5.2、`README.md`；`verifier/conftest.py::inproc_scale_app`、`verifier/test_export.py::test_export_memory_peak_is_bounded` 实际行为） | 改准自述（保留进程内 `tracemalloc` 测 Python 堆峰值的实现）：`TASK.md` §5/§5.2 与 `README.md` 明确“常规 31 例为独立 `uvicorn app.main:app` 子进程 + 公开环境变量 `GPSKIT_DATABASE_URL` + HTTP；**唯一例外**是导出 10 万点内存峰值一例在判分器进程内用公开 ASGI 入口 `app.main:app` + `TestClient` 以 `tracemalloc` 量 Python 堆峰值（只使用公开入口与环境变量，不导入 `app.db` 或内部函数名）”，并补充协议计数代理说明；`docs/VERIFIER-DESIGN.md` §3 已准确；4 套正确实现仍 32/32 |
| D3 low：`delivery.json` 的 `human_review.note` 写“11 项 checklist”（实际 12），`human_review.reason` 末段仍指向旧 commit `b73b07b`（第 2 版）而非当前受审 commit `3e1c1f78` | 审查 D3 实读字段；根因：上一轮 `human-review.json` 更新（02:03:47）晚于 `delivery.json` 生成（02:03:27），build 脚本复用了旧 `reason` 且 `note` 硬编码 11 | `_build_delivery_gpskit.py` 改为按当前 `human-review.json` 实际项数生成 `note`（本轮 12 项 checklist / 10 项 evidence）并直接取当前 `reason`（指向本轮受审 commit）；同步更新 `human-review.json`/`human-review.md` 到本轮新 commit；重建 `delivery.json` 后工作台 `validateDeliveryFile`/`validateHumanReview` 通过（实际输出见任务交接 `selfcheck.md` §14） |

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

见 `evidence/measure-solution-ref.txt`、`evidence/measure-alt-ref.txt`（由 `scripts/measure_perf.py` 用本轮支持重跑）与历史 `evidence/measure-main.txt`（基线，旧脚本指标，见下注）。摘要：

| 指标 | main（基线） | solution-ref（`738ed21…`） | alt-ref（`6eade61…`） |
|---|---|---|---|
| 窄窗 EXPLAIN 共享页 | 322,424（Seq Scan 全表） | 506（仅 2026-03 分区 Index Scan） | 507（复合索引 Index Scan） |
| 深页：30 页后游标 + 5 次中位数 | 第 1 页即无 next_cursor，失败 | **0.0059 s**（timings `[0.0060, 0.0059, 0.0061, 0.0058, 0.0059]`，30 页全部成功，深页首 id=3001） | **0.0070 s**（timings `[0.0076, 0.0070, 0.0069, 0.0066, 0.0076]`，深页首 id=3001） |
| 200 辆列表：业务 SQL 条数 / 轨迹表扫描 / 耗时 | 旧脚本：逐车查询 `selects=202`、868.2 s；新判分器协议计数实测列表业务 SQL **202 条**（count + items + 逐车查询）→ 失败 | **1 条业务 SQL**（`business_sql=1`）、轨迹表扫描 0、耗时 **0.0160 s** | **1 条业务 SQL**（`business_sql=1`）、轨迹表扫描 0、耗时 **0.0184 s** |
| 10 万点导出进程内存峰值 | 84.03 MiB（超过 40 MiB 预算，verifier 失败） | **32.02 MiB** | **32.02 MiB** |
| 31,283,100 行轨迹表总大小（递归含全部分区） | 3,925 MB | 5,410 MB（36 个月分区 + 复合索引） | 5,135 MB（单表 + BRIN + 复合索引） |

> 注 1：`evidence/measure-main.txt` 是 2026-12-30 用旧 `measure_perf.py` 在基线规模库上产生的历史日志（`selects=202`、868 s）；新判分器的列表断言为协议计数代理 `business_sql == 1`，基线实测列表 202 条业务 SQL（见 `evidence/verifier-main.txt` 中 `test_vehicle_list_uses_single_query` / `test_vehicle_list_has_no_n_plus_one_at_scale` 的失败消息）。日汇总“GET 不扫轨迹表、读汇总表”与列表“不扫轨迹表”仍用 `pg_stat_user_tables` 扫描增量作辅助断言。
> 注 2：深页阈值 0.30 s 在参考解/alt 上实测中位数约 0.006–0.007 s（约 40–50 倍余量）；共享机器瞬时抖动时判分器同页重试一次、中位数超预算时再取一组 5 次取较小值（两组都超预算才失败），详见 `docs/VERIFIER-DESIGN.md` §6。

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

- `verifier/` 恰好 10 个文件：`conftest.py`、`support.py`、7 个 `test_*.py`、`run_verifier.py`；32 个 `test_` 函数（6/5/4/5/6/3/3；清单见 `docs/AC-MAP.md` §3 与 `docs/VERIFIER-DESIGN.md` §1）。
- 每次运行新建夹具库（9 辆车、550 个基点）与（或复用）规模库；结束自动删除自建临时库。`test_full_recompute_reconciles_with_detail` 在夹具库向车辆 7 追加 17 个边界点（2026-04-01/02/03）做 900/901 秒、2.9/3.0 km/h、80.0/80.1 km/h 断言（车辆 7 不被其他用例使用）。
- 被测应用以独立 `python -m uvicorn app.main:app` 子进程启动（夹具库与规模库各一个常驻服务），只通过公开环境变量 `GPSKIT_DATABASE_URL`、`GPSKIT_API_KEYS`、`GPSKIT_TZ` 等配置；判分器不导入 `app.db` 或任何查询模块，不引用 `get_engine`/`reset_engine` 等内部名字。**唯一例外**：“流式导出内存峰值”一例在判分器进程内用 `TestClient(app.main:app)` + `tracemalloc` 测量 Python 堆峰值（仅公开 ASGI 入口与公开环境变量）。
- **车辆列表的 SQL 条数**：`verifier/support.py` 的 `PgStatementProxy` 是判分器进程内的本地 TCP 代理（被测应用 → 代理 → PostgreSQL），透明转发 PostgreSQL v3 协议并解析前端消息：`Parse` 记录语句名→SQL、`Bind` 记录 portal→语句、`Execute` 每次执行计一条、simple query 按 `;` 分段；`business_queries()` 只保留 `SELECT`/`WITH` 业务语句，排除连接探活 `SELECT 1` 与驱动初始化元数据查询（`select pg_catalog.version()`、`select current_schema()` 等）。`test_latest.py` 两个列表用例经 `proxied_client(dsn)` 启动全新 uvicorn（应用经代理连库），先 `GET /api/health` 预热连接池并 `proxy.reset()`，再发 `GET /api/vehicles`，断言请求期间业务 SQL 数 **恰好 1**（含 total；9 辆夹具与 200 辆规模各一例）。该口径与 ORM、驱动、内部函数名无关；原生 psycopg 实现（ref-4）实测 `business_sql=1` 通过。
- 期望值为字面常量 + 独立 Python oracle（`support.expected_daily_stats`）；不绑定 CSS 类名、内部函数名、模块名、索引名或分区子表名。
- 两种存储方案都通过：月分区（参考解、ref-3 的不同命名与索引层级）与单表 + BRIN + 复合索引（alt-ref）；内部函数改名 + 原生 psycopg 的 ref-4 也 32/32。
- 分区/索引发现：`pg_inherits` 递归 + `pg_index`（按 `indrelid` 关联）；裁剪断言依据叶子分区边界与目标窗口求交；复合索引接受父表分区索引（自动下发）或每叶子分区等效索引；无全表扫描断言使用动态关系集合（不写死 `trajectory_points_y%`）。
- 表访问辅助断言：`pg_stat_user_tables` 的 `seq_scan+idx_scan` 增量；为消除 PostgreSQL 表统计的延迟刷新/连接池挂起计数影响，每次统计测量用**全新 uvicorn 进程**服务该请求、请求结束后结束进程（连接退出即刷新统计），并在 before/after 取样前等待客户端连接空闲与统计稳定。用于 `GET summary` 不扫 `trajectory_points` 且读 `daily_vehicle_stats`、列表不扫 `trajectory_points`。

## 8. 补丁与文件计数

- `evidence/patch-check.txt`：干净 clone 上 5 个补丁 `git apply --check` 全部 exit 0；应用 `solution/fix.patch`、`alt/fix.patch` 后源文件计数均为 **38**（clone commit 见文件头；补丁与基线 `gpskit/` 未变）。
- `evidence/source-files.txt`：初始 `main` 源文件 **28** 个，参考解 `solution-ref` 源文件 **38** 个（计数口径见 TASK §3）。
- `verifier/` 10 文件 32 例；`docs/AC-MAP.md` 给出 32 个测试函数名。
- 变体分支文件数：7 个变体分支各 **108** 个文件（含 `wheelhouse/` 29 个 wheel、`verifier/` 10 文件、`docs/` 3 文件、`scripts/` 3 文件）；默认分支另含 `evidence/`、`solution/`、`alt/`、`evasion/`、`EVIDENCE.md`、`FIXLOG.md`、`MANIFEST.sha256`（V1：`git ls-files` 148 文件、`MANIFEST` 146 项、`content-gate` 扫描 148 文件；返工 V2：159 文件、`MANIFEST` 157 项、`content-gate` 扫描 159 文件）。

## 9. 前端可见测试

`evidence/frontend-visible-main.txt` 与 `evidence/frontend-visible-ref.txt`：均在 Node 22.23.4 下 `npm run build`、`npm test`（Vitest 2 例）与 `npm run e2e`（Playwright 1 例，使用系统 Edge，通过 `node node_modules/vite/bin/vite.js preview --port 4173 --strictPort --host 127.0.0.1` 启动预览）全部 exit 0。

## 10. 干净 workspace 与 fresh clone

- 做题者初始 workspace：`https://github.com/vivo21/p18961-gpskit-workspace`（唯一分支 `workspace`，最新提交 `7e3927936abf36e6bb7282bb040eb6e6298f27ae`，80 个文件；`git ls-files` 中无 `verifier/`、`solution/`、`evidence/`、`evade-` 或补丁文件）。本轮把恢复严格口径后的 `TASK.md` 与 `trajectory.md` 同步到 workspace 并重新做干净 clone 校验，结果见 `evidence/workspace-check.txt`：clone HEAD `7e3927936abf36e6bb7282bb040eb6e6298f27ae`、80 文件、`suspicious_paths=[]`；离线 `pip install --no-index --find-links wheelhouse` exit 0；`alembic upgrade head` exit 0；`seed_gps.py --vehicles 50 --days 10 --hot-vehicles 2` exit 0（345,840 点、260 行日汇总、3.85s）；后端可见测试 5 passed；`uvicorn app.main:app --port 8228` 下 `/api/health` 200、`/api/vehicles` 200（items=5, total=50）；`npm ci`（188 packages）/`npm run build`/`npm test`（Vitest 2 passed）/`npm run e2e`（Playwright 1 passed）全部 exit 0。
- 判分仓库 `https://github.com/vivo21/p18961-gpskit-performance`（默认分支 `review-p18961`，远程无 `main`）。干净 clone 复跑见 `evidence/fresh-clone-main.txt` 与 `evidence/fresh-clone-solution-patch.txt`：clone `review-p18961`（commit `0171a9661af26c2e1a5339c535004ec2a33ed41f`；本轮远程 `git clone` 多次超时后改用本地仓库 `main` 的干净 clone，提交与远程 `review-p18961` 一致、已用 GitHub API 核对）→ 基线 **5 通过 / 27 失败**（`RESULT: 5 passed, 27 failed, 0 skipped, total=32, elapsed=50.8s, exit=1`）；`git apply --check/apply solution/fix.patch` 均 exit 0 → **32 通过 / 0 失败**（`RESULT: 32 passed, 0 failed, 0 skipped, total=32, elapsed=87.3s, exit=0`，`RESULT: ALL 32 VERIFIER CASES PASSED`）。交付 commit（`delivery.json.commit_sha`）只在该 commit 之上增加 fresh-clone/D8 日志、EVIDENCE 与 MANIFEST 文本，`verifier/`、`gpskit/`、`scripts/` 逐字节相同。
- 变体分支 fresh clone / 离线安装见 `evidence/wheelhouse-variant-install.txt`：8 个分支（默认分支 clone commit `0171a9661af2…`，7 个变体为 §1 表中 commit）均 `wheelhouse_files=29`，`pip install --dry-run --no-index --find-links wheelhouse -r gpskit/backend/requirements-dev.txt` 全部 exit 0；`ref-3-renamed-partitions` 新 clone + 新 venv 真实离线安装 exit 0（安装 29 个包），`import fastapi, sqlalchemy, psycopg, pytest, httpx` 等检查 exit 0。

## 11. 证据门禁

- `scripts/content_gate.py`（返工 V2 重跑）：`files_scanned=159`、`key_check=checked`、`exact_clawhunt_api_key_hits=0`、`token_pattern_hits=0`、`local_path_hits=0`、`forbidden_word_hits=0`、`content-gate=PASS`（`evidence/content-gate.txt`；扫描单反斜杠与 JSON/repr 转义双反斜杠路径；159 = V1 的 148 + 返工 V2 新增 11）。
- `scripts/make_manifest.py --check`（返工 V2 重跑）：`manifest entries=157 tracked=157 checked=157 bad=0`、`manifest-check=PASS`（`evidence/manifest-check.txt`；`git ls-files` 共 159 文件，`MANIFEST.sha256` 与该日志自身不入条目，159−2=157）。
- 平台 `scripts/linkcheck.py delivery.json`：返工 V2 轮对 V2 delivery.json 的 GitHub 链接匿名验证 exit 0（输出保存在返工任务目录 `_linkcheck_rework_v2.txt`，结论见该目录 `selfcheck.md`）；V1 轮为 54/0。

## 12. 已知取舍

- 深页延迟使用 5 次请求中位数 ≤ 0.30 秒（TASK 已公布）；单页也按同一阈值要求；瞬时抖动时同页重试一次，中位数超预算再取一组 5 次取较小值（两组都超预算才失败）。
- 导出内存用 `tracemalloc` 测进程峰值（预算 40 MiB）；该例用进程内 `TestClient(app.main:app)` 流式消费（只有进程内才能测 Python 堆峰值；其余 31 例全是独立 uvicorn + httpx），只断言峰值与行数，不把分块数当契约。
- **车辆列表「恰好 1 条业务 SQL」**用判分器与 PostgreSQL 之间的本地协议计数代理（`PgStatementProxy`）统计：一次 `GET /api/vehicles` 期间执行的 SELECT/WITH 业务语句数必须为 1（含 total）；连接建立/认证/事务控制、连接探活 `SELECT 1`、驱动初始化元数据查询（`select pg_catalog.version()`、`select current_schema()` 等）不计入。SQLAlchemy 连接池的 pre-ping `SELECT 1` 不会把 1 条列表 SQL 计成 2 条；把列表拆成 count + items 的两条 SQL 会被计为 2 条并失败；同一口径适用于原生 psycopg（ref-4 实测 `business_sql=1` 通过）。
- 表统计（`pg_stat_user_tables`）仅作辅助断言（`GET summary` 不扫 `trajectory_points`、读 `daily_vehicle_stats`；列表不扫 `trajectory_points`）。PostgreSQL 表统计按后台连接挂起、事务/连接结束时刷新，因此判分器为每次统计测量起全新 uvicorn 进程并在请求后关闭进程；该口径与 ORM/驱动/内部函数名无关。
- 第 3 轮新增的 2 个正确实现分支复用/新建的规模库分别为 `scale_ref`（ref-4）与 `scale_ref3`（ref-3，模板克隆 + 改名 + 每叶子重建索引 + ANALYZE）；判分器只检查 HTTP 行为、目录事实、计划、SQL 条数与统计，不检查这些库是如何预制的。
- 测试与实现不共享查询代码；汇总期望既有手算字面值（16.888888…、360/0/50、2/0/2 等）又有独立 Python oracle。

## 13. 独立工程师复核记录（2026-12-31 完成 · 结论：通过；返工 V2）

**背景**：V1（`0912912f088da70dd410c0a46939f4e5d0610a48`，平台 version 1，2026-12-31T01:10:53Z 提交）的交付说明把 AC3「verifier 由工程师独立设计复核」列为待完成的阻塞项；平台据此退回返工（rework 事件 77445，2026-12-31T07:41:48Z，rework_count=1/3，返工截止 2027-01-03T07:41:48Z）。rework_reason 原文：「本单 V1 复核意见。本版说明明确将独立工程师复核列为阻塞项，目前列出的自动化检查尚不能满足该项。请按验收第 3 条由工程师依据任务约定独立设计复核 verifier，核对功能与回归用例、预期结果和适用的性能或交互要求。提交对应版本、复核范围、实际结果和修订说明，保留原始自测，不补造签名或披露个人信息。」该项其后由真实人类工程师完成。

**复核人（脱敏）与结论**：软件开发工程师——真实人类工程师，独立于实现方（非实现方启动的 AI 子代理或审查代理）；不提供任何个人姓名、账号、签名或联系方式。复核日期 2026-12-31；**结论：通过**（复核人同意将脱敏记录与原始结果日志写入公开仓库与平台订单消息）。

**受审版本**：`main` `0912912f088da70dd410c0a46939f4e5d0610a48`（= V1 交付 commit，远程 `main` 与 `review-p18961` 均指向它）；verifier 树哈希 `6b54a48b494a6df69c562f5ab4967dc772ddede7`（10 文件 32 例）；gpskit 树 `305d476ebadd222beca48c279321a582f9ac1f78`；scripts 树 `3dd39e2be7be71bf103f78261f718971d1444593`；初始 workspace `7e3927936abf36e6bb7282bb040eb6e6298f27ae`。

**复核范围**：依据 `TASK.md`、`trajectory.md`、平台 description/acceptance_criteria（AC3）与中标竞标 `bid_id=179140`（accepted）原文，独立设计复核 verifier 的 32 例：月分区与索引（6）、轨迹查询（5）、最新位置（4）、降采样（5）、日汇总（6，边界口径 900/901 秒、2.9/3.0、80.0/80.1）、导出（3）、回归（3）；核对功能与回归预期结果、「车辆列表恰好 1 条业务 SQL」的协议计数口径、性能/资源断言（深页耗时、EXPLAIN、导出内存）以及四套正确实现与三类规避样本的区分度。

**实际结果**（工程师独立运行；环境 Python 3.13.14、PostgreSQL 17.6 @127.0.0.1:5433、Windows；复用该实例上已有的 31,283,100 点规模库，判分器核验行数后使用）：

| 分支（commit） | 结果 | 退出码 / 耗时 | 原始日志 |
|---|---|---|---|
| `main` 基线（`0912912f`） | 5 通过 / 27 失败（共 32） | exit 1 / 352.4s | `evidence/engineer-review-2026-12-31/main.log` |
| `solution-ref`（`738ed21a`） | 32 / 32 | exit 0 | `.../solution-ref.log` |
| `alt-ref`（`6eade612`） | 32 / 32 | exit 0 | `.../alt-ref.log` |
| `ref-3-renamed-partitions`（`d07c2b11`） | 32 / 32 | exit 0 | `.../ref-3-renamed-partitions.log` |
| `ref-4-renamed-internals`（`5052e6a9`） | 32 / 32 | exit 0 | `.../ref-4-renamed-internals.log` |
| `evade-1`（`1732513a`） | 27 通过 / 5 失败 | exit 1 / 314.0s | `.../evade-1.log` |
| `evade-2`（`1f383426`） | 31 通过 / 1 失败 | exit 1 / 138.0s | `.../evade-2.log` |
| `evade-3`（`7ed4026f`） | 26 通过 / 6 失败 | exit 1 / 137.1s | `.../evade-3.log` |

与本仓库 §1 矩阵（V1 实测，`evidence/verifier-*.txt`）逐分支、逐分组核对一致：基线 5/27（分区 0/6、轨迹 1/5、最新位置 1/4、降采样 0/5、日汇总 0/6、导出 1/3、回归 2/3）；evade-1 仅分区组 5 例失败；evade-2 失败 `test_full_recompute_reconciles_with_detail`；evade-3 失败降采样 4 例 + 键集分页 + 深页。公开日志的脱敏规则见 `evidence/engineer-review-2026-12-31/SANITIZATION.md`（本机绝对路径 → 脱敏标记、UTF-16 → UTF-8；结果数值、耗时、失败分组与退出码未改动）。

**修订说明（复核记录发现）**：未发现新增阻塞性问题；基线 5/27、四套正确实现均 32/32、三类规避样本分别在对应分组失败，结果与预期一致。旧记录 `human-review-engineer-2026-12-30`（受审 `4a6ee9dd49325b71d09f34329936d1cfcbd5dd5e`）仅覆盖旧 GridLens 题包，不覆盖当前 gpskit 题包，不作为本记录复用。

**返工 V2 边界**：最终 commit 只新增本复核记录与公开日志（`evidence/engineer-review-2026-12-31/` 共 11 文件）并修订 `README.md`、本文件、`FIXLOG.md`（§5）、`docs/AC-MAP.md`、`docs/BRANCHES.md`、门禁证据日志与 `MANIFEST.sha256`；`git diff 0912912f..HEAD -- verifier gpskit scripts solution alt evasion wheelhouse` 为空，三树哈希与复核记录一致（verifier `6b54a48b…`、gpskit `305d476e…`、scripts `3dd39e2b…`）。执行方本轮验证按增量原则（代码/判分器/依赖未变，不重跑完整矩阵）：树哈希一致性、MANIFEST --check、content-gate、linkcheck 与日志分组核对（详见返工任务目录 `selfcheck.md`）。

**AI 证据披露**：工作台独立 AI 审查（任务交接 `review.json`，round 2 verdict pass）与本仓库自动化检查属补充自动证据，执行方/复核方的 AI 身份如实披露；不与本工程师复核混同，也不替代之。
