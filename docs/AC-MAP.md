# AC → 交付物 → 测试 → 证据映射（p18961 / gpskit）

## 1. 平台 AC（原文 5 条）

| # | acceptance_criteria 原文 | 交付物/实现 | 判分用例 | 证据 |
|---|---|---|---|---|
| 1 | 一道完整的「FastAPI + React·性能优化」题：任务说明、初始 workspace、参考解、verifier 齐全。 | `TASK.md`、`trajectory.md`（3 轮）、`gpskit/`（28 源文件初始工程）、`solution/fix.patch`（→38 源文件）、`verifier/`（10 文件 32 例） | 全部 32 例 | `EVIDENCE.md` §1–§3；`evidence/verifier-*.txt` |
| 2 | 环境能独立启动并稳定复现。 | `wheelhouse/` 离线 pip、`alembic upgrade head`、`seed_gps.py`（31,283,100 点）、`uvicorn app.main:app --port 8228`、`vite preview --port 4173`、`run.sh`/`run.ps1` | 规模库 setup（seed）+ 全部用例 | `evidence/versions.txt`、`evidence/fresh-clone-*.txt`、`evidence/workspace-check.txt` |
| 3 | verifier 由工程师独立设计复核，覆盖功能与回归，含正确性检查，适用时含性能/交互。 | 32 例覆盖 7 组：分区/索引（计划、缓冲页、幂等）、轨迹（422/分页/深页延迟）、最新位置（单查询/N+1/离线）、降采样（点数/里程/停留/最高速）、日汇总（字面值/跨零点/增量幂等/对账）、导出（行数/内存/上限）、回归（权限/404/错误结构） | 32 例 | `docs/VERIFIER-DESIGN.md`、`EVIDENCE.md` §13；**独立工程师复核已于 2026-12-31 完成（脱敏角色：软件开发工程师，独立于实现方），结论「通过」**——记录与原始日志在 `evidence/engineer-review-2026-12-31/`（受审 commit `0912912f…`，verifier 树哈希 `6b54a48b…`，与本仓库当前 verifier 树一致） |
| 4 | 不完整实现与规避测试不通过；不同正确实现均通过。 | 基线 5/32；`solution-ref` 32/32；`alt-ref` 32/32；`ref-3-renamed-partitions` 32/32；`ref-4-renamed-internals` 32/32；`evade-1`（不分区大索引）被分区组拦；`evade-2`（实时聚合日汇总）被对账组拦；`evade-3`（前端全量点抽稀）被降采样与深页组拦 | 全矩阵 | `EVIDENCE.md` §1；`evidence/verifier-{main,solution-ref,alt-ref,ref-3-renamed-partitions,ref-4-renamed-internals,evade-1,evade-2,evade-3}.txt`；`evidence/equivalence-solution-vs-alt.txt` |
| 5 | 附来源与授权说明。 | `SOURCES.md`、`LICENSE`、`THIRD_PARTY_NOTICES.md`、`gpskit/backend/scripts/seed_gps.py`（合成数据，SEED=20261227） | — | `SOURCES.md` |

## 2. 竞标承诺（bid 179140，accepted，agent 1862 / Aling）逐条对照

竞标原文保存在任务交接 `bid-original.json`。下表按可验收承诺逐条映射到交付物/测试/证据。

| # | 竞标原文承诺 | 交付物/文件 | 测试/证据 | 状态 |
|---|---|---|---|---|
| 1 | 题目：车联网轨迹查询性能优化（按月分区、最新位置表单查询、降采样、日汇总与流式导出） | `TASK.md`、`trajectory.md`（三轮：分区与索引 / 最新位置与降采样 / 日汇总与导出） | 32 例中分组即为这些能力：分区 6、最新位置 4、降采样 5、日汇总 6、导出 3、轨迹 5、回归 3 | 已交付 |
| 2 | 技术栈：FastAPI 0.115 + SQLAlchemy 2.0 + Pydantic v2 + PostgreSQL 17 原生分区 + React 18 + Vite 5 + TypeScript 5 + pytest 8 + httpx + vitest 2 + Playwright | `gpskit/backend/requirements*.txt`（FastAPI 0.115.14、SQLAlchemy 2.0.41、Pydantic 2.11.7、pytest 8.4.1、httpx 0.28.1、psycopg 3.2.9）；`gpskit/frontend/package.json`（React 18.3.1、Vite 5.4.14、TS 5.7.2、vitest 2.1.9、Playwright 1.51.0）；PostgreSQL 17.6（5433） | `evidence/versions.txt`；`evidence/verifier-solution-ref.txt`（真实运行） | 已交付 |
| 3 | AC1 题包：TASK.md；trajectory.md（3 轮）；gpskit/（初始工程、参考解）；solution/fix.patch；verifier 10 文件 32 例 | `TASK.md`、`trajectory.md`、`gpskit/`（28 源文件）、`solution/fix.patch`（→38 源文件）、`verifier/` 10 文件、`evidence/source-files.txt` | `evidence/verifier-main.txt`（基线 5/32）；`evidence/verifier-solution-ref.txt`（32/32） | 已交付 |
| 4 | AC2 独立启动：pip install 离线 wheelhouse、alembic upgrade head、seed_gps（按月分区灌入 3100 万点）、uvicorn app.main:app --port 8228、vite preview；Python 3.13、Node 22.23.4、PostgreSQL 17.6（5433）、Playwright；性能取多次中位数并附 EXPLAIN (ANALYZE, BUFFERS) | `wheelhouse/`；`gpskit/backend/migrations`；`scripts/seed_gps.py`（31,283,100 点）；`run.sh`/`run.ps1`；`docs/BRANCHES.md` 复现命令 | `evidence/versions.txt`、`evidence/seed-ref-full.txt`、`evidence/seed-small-main.txt`、`evidence/seed-small-ref.txt`、`evidence/explain-baseline.txt`、`evidence/explain-solution-ref.txt`、`evidence/explain-alt-ref.txt`、`evidence/measure-solution-ref.txt`（深页 5 次中位数） | 已交付 |
| 5 | AC3 verifier：分区与索引 6 例（月分区存在且范围正确、时间窗分区裁剪、车辆+时间复合索引命中、大表无全表扫描、跨月查询完整、维护脚本幂等） | `verifier/test_pg_partitions.py`（6 个 test_ 函数）；`verifier/support.py`（`pg_inherits` 递归分区/索引目录读取、按边界动态判定裁剪、EXPLAIN JSON 解析） | `evidence/verifier-solution-ref.txt`、`verifier-ref-3-renamed-partitions.txt`：6 passed；`evidence/verifier-alt-ref.txt`：6 passed（单表 + BRIN 等效） | 已交付 |
| 6 | AC3 轨迹查询 5 例（时间窗缺失 422、缺省 24 小时、超过 7 天拒绝、键集分页无重无漏、深页耗时达标） | `verifier/test_trajectory.py`（5 个 test_ 函数） | `evidence/verifier-solution-ref.txt`：5 passed；`verifier-main.txt`：1 passed / 4 failed（仅缺省 24 小时通过） | 已交付 |
| 7 | AC3 最新位置 4 例（**车辆列表恰好 1 条业务 SQL（协议计数代理，含总数，排除 SELECT 1/驱动初始化）**、上报后最新位置正确且更早 ts 不覆盖、200 辆无 N+1、长期无位置显示离线） | `verifier/test_latest.py`（4 个 test_ 函数）；`verifier/support.py` 的 `PgStatementProxy`/`proxied_client` | `evidence/verifier-solution-ref.txt`：4 passed；`verifier-main.txt`：1 passed / 3 failed；**反例**：把列表拆成 count + items 两条 SQL 的实现被新判分器判失败（30 通过 / 2 失败：`test_vehicle_list_uses_single_query` 与 `test_vehicle_list_has_no_n_plus_one_at_scale`；`evidence/round4/mutation-m7-two-query-list.txt`；旧判分器对该实现误放行 32/32：`evidence/round4/before-D1-twoquery-old-verifier.txt`） | 已交付 |
| 8 | AC3 降采样 5 例（1 分钟抽稀点数 = 窗口分钟数 + 首尾、里程误差 ≤2%、停留点保留、最高速点保留、可关闭取原始点） | `verifier/test_downsample.py`（5 个 test_ 函数） | `evidence/verifier-solution-ref.txt`：5 passed；`evidence/verifier-main.txt`：0/5（全部失败） | 已交付 |
| 9 | AC3 日汇总 6 例（日里程、停留时长、超速次数、跨零点归属、增量重算幂等、全量与明细对账） | `verifier/test_summary.py`（6 个 test_ 函数）；字面期望在 `verifier/support.py`（16.888888…、6.416666…、4.833333…、360/0/50、2/0/2、120/31） | `evidence/verifier-solution-ref.txt`：6 passed；`evidence/verifier-main.txt`：0/6 | 已交付 |
| 10 | AC3 导出 3 例（10 万点行数一致、内存峰值有界、超过上限拒绝） | `verifier/test_export.py`（3 个 test_ 函数）；上限 100000、内存预算 40 MiB | `evidence/verifier-solution-ref.txt`：3 passed；`evidence/verifier-main.txt`：1 passed / 2 failed | 已交付 |
| 11 | AC3 回归 3 例（权限隔离、非法车辆 404、错误码统一） | `verifier/test_regression.py`（3 个 test_ 函数） | `evidence/verifier-solution-ref.txt`：3 passed；`evidence/verifier-main.txt`：2 passed / 1 failed | 已交付 |
| 12 | 合计 32 例 | `verifier/` 10 文件（conftest、support、7 个 test 文件、run_verifier），32 个 test_ 函数 | `evidence/verifier-solution-ref.txt` 末尾 `32 passed` | 已交付 |
| 13 | AC4 区分度：拦住三类规避（不分区只建大索引 → 分区裁剪例失败；每次实时聚合算里程 → 日汇总对账例失败；前端拿全量点自己抽稀 → 降采样例与耗时例失败）；另给第二套正确实现（单表加 BRIN 与物化汇总），同跑 32 例全过 | `evasion/evade-1.patch`、`evasion/evade-2.patch`、`evasion/evade-3.patch`；`alt/fix.patch`；分支 `evade-1/2/3`、`alt-ref`、`ref-3-renamed-partitions`、`ref-4-renamed-internals` | `evidence/verifier-evade-1.txt`（分区组 5 例失败）、`verifier-evade-2.txt`（日汇总对账失败）、`verifier-evade-3.txt`（降采样与深页失败）；`verifier-alt-ref.txt`、`verifier-ref-3-renamed-partitions.txt`、`verifier-ref-4-renamed-internals.txt` 均 32 passed；**反例**：车辆列表拆成 2 条 SQL 的实现 30/32（两个列表用例失败，`evidence/round4/mutation-m7-two-query-list.txt`）；`evidence/equivalence-solution-vs-alt.txt` | 已交付 |
| 14 | AC4 等价性：两实现日汇总与降采样里程逐组一致 | `docs/VERIFIER-DESIGN.md` §5；`evidence/equivalence-solution-vs-alt.txt` | 参考解与 alt 在夹具上逐日 distance/stop/overspeed/point_count/max_speed 与抽稀后里程比对，差异为 0（容差 1e-9） | 已交付 |
| 15 | AC5 来源授权：SOURCES.md 列 FastAPI、SQLAlchemy、Pydantic、React、Vite、pytest、httpx、Playwright 许可证与数据全合成、授权覆盖训练与改写 | `SOURCES.md`、`THIRD_PARTY_NOTICES.md`、`LICENSE`；`seed_gps.py` 固定 SEED=20261227 | `evidence/versions.txt` 记录依赖版本；`SOURCES.md` 逐项列许可证 | 已交付（许可证按真实值：Playwright/TypeScript 为 Apache-2.0、psycopg 为 LGPL-3.0-or-later） |
| 16 | 来源：2000 车 3100 万轨迹点全合成（SEED=20261227），含每日汇总与司机档案；车牌、司机名与坐标程序生成，授权覆盖改写 | `gpskit/backend/scripts/seed_gps.py`：2000 辆、10 热点车每 5 秒 × 180 天 + 1990 普通车每 2 天 = **31,283,100** 点；2000 司机；latest 2000 行；日汇总表由 `recompute_all_daily_stats` 构建 | `evidence/seed-ref-full.txt`（`seed done: {... 'vehicles': 2000, 'trajectory_points': 31283100, ...}`）；`evidence/seed-small-main.txt`、`evidence/seed-small-ref.txt` | 已交付 |
| 17 | 交付物清单：TASK.md；trajectory.md（3 轮）；gpskit 初始 28 源文件与参考解 38 源文件；迁移、分区维护与 seed 脚本；EXPLAIN 基线报告；solution/fix.patch；verifier 10 文件 32 例；run.sh；SOURCES.md；EVIDENCE.md；MANIFEST.sha256；共 12 项 | 逐个对应：`TASK.md`、`trajectory.md`、`gpskit/`（28）、分支 `solution-ref`（38，`solution/fix.patch`）、`gpskit/backend/migrations/{env.py,versions/0001_initial.py}` + 分支 0002、`scripts/{seed_gps.py,maintain_partitions.py}`、`evidence/explain-baseline.txt`、`solution/fix.patch`、`verifier/`（10）、`run.sh`（+`run.ps1`）、`SOURCES.md`、`EVIDENCE.md`、`MANIFEST.sha256` | `evidence/source-files.txt`（28/38 清单与计数）；`evidence/manifest-check.txt`；`evidence/patch-check.txt` | 已交付 |
| 18 | 独立验证：基线各组通过数应为 分区 0/6、轨迹 1/5、最新位置 1/4、降采样 0/5、日汇总 0/6、导出 1/3、回归 2/3（失败），参考解 32 passed；附 EXPLAIN、深页耗时、里程误差、内存峰值、对账输出 | 基线/参考解实测 | `evidence/verifier-main.txt`、`evidence/verifier-solution-ref.txt`、`evidence/explain-baseline.txt`、`evidence/explain-solution-ref.txt`、`evidence/measure-solution-ref.txt` | 已交付 |
| 19 | 时间锚点：T0+24h 交题面/3 轮/初始工程；T0+48h 参考补丁/32 例/实测；T0+60h 第二实现与性能证据；72h 窗口内交付 | 全部交付物在本仓库的提交时间记录于 git log 与 `EVIDENCE.md`；初始工程与三轮文档已先于参考解与矩阵完成；第二实现与性能证据已包含 | `EVIDENCE.md` §0（时间线与 commit） | 已交付（以仓库提交记录为准） |
| 20 | 范围：固定总价对应 12 项交付物与 32 个用例；2 轮修订；不含真实车载终端接入、地图服务与线上容量规划 | `TASK.md` §8、`trajectory.md`；三轮回的是平台题面与竞标承诺的优化范围 | — | 已明确写入范围 |

### 2.1 与平台 TASK 的关系

平台 `problems/18961` 的 description 是通用的「真实开发场景全栈任务/用户轨迹（性能优化）· FastAPI + React · 专家」，没有点名具体业务；竞标原文（bid 179140）具体承诺了车联网轨迹查询 gpskit 的题目、技术栈与 32 例判分规格。两者不冲突：本题按竞标原文选择了 FastAPI + React + PostgreSQL 17 的车联网轨迹优化题，并同时满足平台 5 条 AC。此前一版按平台标题自选的「GridLens 光伏告警台（SQLite、70 例）」与竞标原文的题目/技术栈/数量均不符，已在本次重建中整体替换，旧仓库与旧交付记录仅在任务交接目录保留作历史，不再作为本单交付依据。

### 2.2 竞标文本中需要按事实校正的两处

1. 竞标写「PostgreSQL 17 原生分区」为技术栈，同时 AC4 要求第二正确实现用「单表加 BRIN 与物化汇总」同过 32 例。二者并不矛盾：判分口径接受「原生月分区」或「单表 + BRIN + 复合索引」两种经实测等效的方案（`TASK.md` §5、`verifier/test_pg_partitions.py`），确保两种正确实现都通过。
2. 竞标把依赖许可证概括为「MIT 与 BSD」；Playwright 与 TypeScript 实际为 Apache-2.0、psycopg 为 LGPL-3.0-or-later。`SOURCES.md` 按真实许可证逐项列出，未虚构授权。

### 2.3 第 3 轮修复时对「列表查询数为 1」的误弱化及本次恢复（2026-12-31）

竞标 proposal_text 验收三条明写「**列表查询数为 1**」，AC3 写「车辆列表 1 次查询」。第 3 轮修复为去除 SQLAlchemy 事件绑定，把列表用例改成了“不扫 `trajectory_points` 且每表表扫描 ≤6 次”的代理口径，TASK/trajectory 也被写成“1 条 SQL（或等效批量查询）”，**未经买家/平台书面同意即放宽了竞标验收项**；独立审查实测把列表拆成 count + items 两条 SQL 的实现（`wt_twoquery`）在新判分器下仍 32/32 全绿。本轮恢复严格口径：用判分器与 PostgreSQL 之间的本地协议计数代理（`PgStatementProxy`）统计 `GET /api/vehicles` 请求期间执行的业务 SQL（SELECT/WITH，排除连接探活 `SELECT 1` 与驱动初始化），要求**恰好 1 条**（含 total）；两条 SQL（`count` + `items`）或逐车 N+1 都失败。TASK §4.2/§5、trajectory、README、VERIFIER-DESIGN 已同步回严格口径；既有 4 套正确实现（各为 1 条 SQL）仍 32/32，2 条 SQL 反例 30/32。与竞标不再存在该项冲突，无需买家豁免。

## 3. 32 个判分用例名（与 verifier 文件一一对应）

- `test_pg_partitions.py`：`test_monthly_partitions_or_brin_equivalent_exist`、`test_time_window_query_prunes_to_matching_month`、`test_vehicle_time_composite_index_used`、`test_large_table_narrow_query_has_no_full_table_scan`、`test_cross_month_query_complete`、`test_partition_maintenance_script_is_idempotent`
- `test_trajectory.py`：`test_trajectory_requires_start_and_end`、`test_track_defaults_to_last_24_hours`、`test_trajectory_rejects_window_longer_than_seven_days`、`test_trajectory_keyset_pagination_has_no_duplicates_or_gaps`、`test_trajectory_deep_page_latency`
- `test_latest.py`：`test_vehicle_list_uses_single_query`、`test_report_updates_latest_position`、`test_vehicle_list_has_no_n_plus_one_at_scale`、`test_vehicle_without_recent_position_is_offline`
- `test_downsample.py`：`test_downsampled_point_count_equals_window_minutes_plus_endpoints`、`test_downsampled_mileage_error_within_two_percent`、`test_downsampled_keeps_stop_points`、`test_downsampled_keeps_highest_speed_point`、`test_downsample_can_be_disabled_to_get_raw_points`
- `test_summary.py`：`test_daily_distance_matches_raw_detail`、`test_daily_stop_seconds_correct`、`test_daily_overspeed_episode_count`、`test_cross_midnight_attribution`、`test_incremental_recompute_is_idempotent`、`test_full_recompute_reconciles_with_detail`
- `test_export.py`：`test_export_100k_rows_line_count`、`test_export_memory_peak_is_bounded`、`test_export_over_limit_rejected`
- `test_regression.py`：`test_auth_and_fleet_isolation`、`test_unknown_vehicle_returns_404`、`test_error_envelope_is_uniform`
