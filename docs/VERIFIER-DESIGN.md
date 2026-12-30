# 判分器设计（10 文件 · 32 例）

## 1. 文件与用例分布

| 文件 | 作用 | 用例数 |
|---|---|---|
| `verifier/conftest.py` | session 级准备夹具库与规模库；用独立 `uvicorn app.main:app` 子进程（只传公开环境变量 `GPSKIT_DATABASE_URL` 等）启动被测应用；提供 httpx HTTP 客户端 `client_fixture`/`client_scale` 与仅用于导出内存峰值的进程内 ASGI 夹具 `inproc_scale_app` | — |
| `verifier/support.py` | 建库/迁移/seed/维护命令封装；字面夹具与期望常量；独立 Python oracle；EXPLAIN/索引/分区目录解析（`pg_inherits` 递归 + `pg_index`）；`pg_stat_user_tables` 表扫描增量度量（`ScanMeasure`）；独立 uvicorn 进程管理（`start_uvicorn`/`isolated_client`）；本地 PostgreSQL 协议计数代理（`PgStatementProxy`/`proxied_client`，统计一次请求实际执行的业务 SQL 条数） | — |
| `verifier/test_pg_partitions.py` | 分区与索引（月分区或 BRIN 等效、月窗裁剪、复合索引命中、无全表扫描、跨月完整、维护幂等） | 6 |
| `verifier/test_trajectory.py` | 轨迹查询（缺窗 422、缺省 24h、>7 天 422、键集分页、深页延迟） | 5 |
| `verifier/test_latest.py` | 最新位置（列表恰好 1 条业务 SQL（协议计数代理）、上报更新且更早 ts 不覆盖、200 辆无 N+1、离线） | 4 |
| `verifier/test_downsample.py` | 服务端降采样（点数、里程、停留、最高速、关闭） | 5 |
| `verifier/test_summary.py` | 日汇总（里程、停留、超速、跨零点、增量幂等、全量对账且不扫轨迹） | 6 |
| `verifier/test_export.py` | 流式导出（10 万行、内存峰值、超限拒绝） | 3 |
| `verifier/test_regression.py` | 回归（权限/车队隔离、未知车辆 404、错误结构统一） | 3 |
| `verifier/run_verifier.py` | 统一入口：运行 pytest、解析 JUnit、校验收集到恰好 32 例并打印 RESULT | — |
| **合计** | **10 个文件** | **32 例** |

## 2. 两个数据库

- **夹具库**（每次运行新建，结束删除）：`alembic upgrade head` 后用 `support.insert_fixture()` 直接按 TASK 公布的列名插入 9 辆车、550 个点：
  - 车 1：2026-03-05 08:00:00Z..08:30:00Z，每 10 秒 181 点；08:10:00–08:15:00 共 5 分钟速度 0；08:22:10 速度 88.8；用于降采样 5 例。
  - 车 2：15:40:00Z 起 151 点跨本地零点（16:00Z = 次日 00:00 +08:00），加 2026-03-07 的 31 点；用于日汇总 6 例。
  - 车 3：相对当前时间的 3 个点（25h 前 / 23h 前 / 2h 前）；用于 `/track` 缺省 24 小时与离线判定。
  - 车 4：权限与上报测试；车 5：无点（离线）；车 6：2025-12-01 旧点（离线）。
  - 车 8：2025-12-31 23:50Z..2026-01-01 00:15Z 共 151 点，跨月完整性。
- 车 7：基础夹具不插入点；`test_full_recompute_reconciles_with_detail` 运行时直接向 `trajectory_points` 插入 17 个边界点（2026-04-01：间隔 900/901 秒；04-02：速度 2.9/3.0 km/h 的停留边界；04-03：速度 80.0/80.1 km/h 的超速边界），再调 recompute 与独立 oracle 对账。
- 车 9：2026-03-05 31 点，增量重算测试专用（测试中再插入 03-07 的点，不污染车 2 的字面期望）。
- **规模库**（默认现场 `seed_gps.py` 灌入 2000 车 / 180 天 / 31,283,100 点；`GPSKIT_SCALE_DSN` 可复用）：用于车辆列表 N+1、深页延迟、分区裁剪/缓冲页、导出 10 万行/内存/超限。
- 两个库均为临时库，连接串只从 `GPSKIT_ADMIN_DSN` 与 `PGPASSWORD`/pgpass 派生；仓库不含口令。

## 3. 独立性与反自证

- 判分器**不导入**被测实现的查询/服务/数据库模块，也不引用 `app.db.reset_engine`、`get_engine` 等内部函数名：常规用例在独立 `uvicorn app.main:app` 子进程中运行被测应用（切库只通过公开环境变量 `GPSKIT_DATABASE_URL`），判分器用 httpx 发真实 HTTP 请求；**唯一例外**是“流式导出内存峰值”一例在判分器进程内用 `fastapi.testclient.TestClient(app.main:app)` 以 `tracemalloc` 测量 Python 堆峰值（只使用 TASK 公布的 ASGI 入口与公开环境变量）。此外直接查 PostgreSQL 系统目录（`pg_class`/`pg_inherits`/`pg_index`/`pg_am`）、`pg_stat_user_tables` 表统计与 `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)`。
- **请求级 SQL 条数**：`PgStatementProxy` 是判分器进程内的本地 TCP 代理（被测应用 → 代理 → PostgreSQL），透明转发 PostgreSQL v3 协议并解析前端消息：`Parse` 记录语句名→SQL、`Bind` 记录 portal→语句、`Execute` 每次执行计一条、simple query 按 `;` 分段；`business_queries()` 只保留 `SELECT`/`WITH` 业务语句，排除连接探活 `SELECT 1` 与驱动初始化元数据查询（`select pg_catalog.version()`、`select current_schema()` 等）。判分器据此断言 `GET /api/vehicles` 在请求期间恰好执行 **1 条**业务 SQL（竞标「列表查询数为 1 / 车辆列表 1 次查询」），不依赖 SQLAlchemy 事件、驱动或内部函数名。
- 期望值有两层：
  1. **字面常量**：`TRACK_FULL_POINTS=181`、`TRACK_DOWNSAMPLED_POINTS=32`、`TRACK_FULL_KM=24.913333333333334`、零速代表偏移 `[600,660,720,780,840]`、最高速偏移 1330/88.8；日汇总 03-05/06/07 的 distance `16.88888888888889 / 6.416666666666667 / 4.833333333333333`、stop `360/0/50`、overspeed `2/0/2`、point_count `120/31/31`。
  2. **独立 Python oracle**（`support.expected_daily_stats`）：从数据库读出原始点，按 TASK §3.2 规则逐间隔重算，与接口/汇总表比对；不调用被测 SQL。
- 字面常量由夹具速度时间线手算；夹具生成与期望计算是两段独立代码。

## 4. 两种正确实现都接受的口径

- **存储方案 A**：`trajectory_points` 为按月 RANGE 分区表，叶子分区边界必须整月、覆盖 2026-01..06。子分区名**不限定**：`pg_inherits` 递归收集全部后代分区；窄窗查询（2026-03-15 UTC）的计划只允许扫描边界与该时间窗相交的叶子分区（参考解 `trajectory_points_y2026m03` 与第三实现 `tp_2026_03` 都满足，不扫其它月即通过）。
- **存储方案 A 的复合索引层级**：`get_index_defs` 按 `pg_index.indrelid` 递归收集父表与全部后代分区上的索引（不按 `trajectory_points_y%` 前缀过滤）。`(vehicle_id, ts[, id])` 复合索引既接受“建在父表上的分区索引（自动下发子分区）”，也接受“每个叶子分区上各自建的等效复合索引”；窄窗计划中命中的索引名按实际目录定义判断是否为复合 B-tree。
- **存储方案 B**：单表 + `ts` 的 BRIN 索引（有效）+ `(vehicle_id, ts[, id])` 复合 B-tree；窄窗查询必须命中复合或 BRIN 索引且共享页 < 4000 页、无 `Seq Scan on trajectory_points`。
- 判分器**不检查**索引名、CSS 类名、函数名、模块名、内部数据库封装或分区子表命名，只检查 `pg_class/pg_index/pg_am/pg_inherits` 的目录事实、计划节点、表统计、错误码与响应字段。
- **列表恰好 1 条 SQL**：`GET /api/vehicles` 的 items 与 total 必须由同一条业务 SQL 返回（如 `count(*) OVER()` 或等价单语句）；用 `PgStatementProxy` 断言请求期间业务 SQL 数 == 1。把列表拆成 `count` + `items` 两条 SQL 的实现会失败（实测 30 通过 / 2 失败）；逐车 N+1 同样失败。列表不扫 `trajectory_points` 用表统计作辅助断言。
- 错误路径断言覆盖 TASK 明示契约：缺窗口/start>end/`/track` 单端 → 422 `INVALID_WINDOW`；非法 cursor → 422 `INVALID_CURSOR`；limit 0/2001、非法字段 → 422 `VALIDATION_ERROR`；`/export` 缺 start/end → 422 `INVALID_WINDOW`；viewer 写接口（含 `summary/recompute`）→ 403 `FORBIDDEN`；车队密钥越权访问详情/trajectory/track/summary/export → 404 `VEHICLE_NOT_FOUND`；更早 ts 上报不覆盖最新位置。
- 错误码与字段来自 TASK 公布契约：`INVALID_WINDOW`、`WINDOW_TOO_LARGE`、`INVALID_CURSOR`、`VEHICLE_NOT_FOUND`、`UNAUTHORIZED`、`FORBIDDEN`、`VALIDATION_ERROR`、`NOT_FOUND`、`EXPORT_LIMIT_EXCEEDED`、`UNKNOWN` 路由为 `NOT_FOUND`。
- `latest` 对象只断言 `ts/lat/lon/speed_kmh`（基线多返回的 `id/heading/mileage_km` 不影响判定）。

## 5. 等价性（参考解 vs alt-ref）

- 两实现在同一夹具库上、对车 2 的 03-05..03-07 调用 `POST summary/recompute` 后读取 `daily_vehicle_stats`；对车 1 的 30 分钟窗口调用 `/track?downsample=true`；逐字段比较：distance_km/stop_seconds/overspeed_count/point_count/max_speed_kmh、抽稀点数与抽稀里程。结果写入 `evidence/equivalence-solution-vs-alt.txt`（差异 0，容差 1e-9）。
- 依据：参考解用一条窗口 CTE `FULL OUTER JOIN`；alt-ref 用两条独立聚合 SQL（点维度/间隔维度）在 Python 合并，SQL 形状不同、结果相同。

## 6. 性能与阈值（均写进 TASK）

| 指标 | 方法 | 阈值 | 参考解实测 | 基线 |
|---|---|---|---|---|
| 车辆列表 SQL 条数 | `PgStatementProxy` 协议计数：在“应用 → 代理 → PostgreSQL”链路上统计一次 `GET /api/vehicles` 期间执行的业务 SELECT/WITH（排除 `SELECT 1` 探活与驱动初始化；每次测量起全新 uvicorn 进程；与 ORM/驱动/内部函数名无关） | **恰好 1 条**（含 total；2 条 SQL（count+items）或逐车 N+1 均失败） | 1（`measure-*.txt` 的 `business_sql=1`） | 基线 count + items + 每车查询 = 2+N 条 |
| 列表/汇总表访问（辅助） | PostgreSQL `pg_stat_user_tables` 的 `seq_scan+idx_scan` 增量（统计测量用全新 uvicorn 进程、请求后关闭以刷新表统计） | 列表不扫描 `trajectory_points`；`GET summary` 不扫 `trajectory_points` 且 `daily_vehicle_stats` ≥1 次扫描 | 均为 0 / 1 | 基线列表逐车扫轨迹；evade-2 GET summary 扫轨迹 |
| 200 辆列表耗时 | 单次请求计时 | < 2.0 s | 远低于阈值 | 逐车查询，超时/超阈值 |
| 深页/单页延迟 | 规模库 7 天窗、limit=100，先翻 30 页取得游标，再测 5 次；单页也须 ≤ 阈值；瞬时超预算时同页重试一次，中位数超预算时再取一组 5 次取较小值 | 每页与中位数 ≤ 0.30 s；返回第 3001..3100 点 | 约 0.01–0.03 s/页（安静环境，详见 measure） | 无游标/返回第 1..100 点，且全表扫描 |
| 窄窗缓冲页 | `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)`，车辆 1 + 2026-03-15 一天 + LIMIT 500 | 共享页 < 4000，无 Seq Scan 整表 | 约 10–300 页（仅 3 月分区） | 读取 155 万行历史，缓冲页远超阈值 |
| 导出内存峰值 | 进程内 `TestClient(app.main:app)`，`tracemalloc` 包住 100,000 点 NDJSON 流消费（预热后） | < 40 MiB | 见 EVIDENCE | 整表读入 + 拼接，超过阈值 |
| 导出超限 | 7 天窗（120,961 点）> 100,000 | 413 `EXPORT_LIMIT_EXCEEDED` | 413 | 200（无上限） |

> 参考解实际数字与原始输出见 `EVIDENCE.md` 与 `evidence/measure-*.txt`。

## 7. 基线预期（竞标 §5 原文口径）

| 组 | 基线通过 / 总数 |
|---|---|
| 分区与索引 | 0/6 |
| 轨迹查询 | 1/5（仅 `/track` 缺省 24 小时） |
| 最新位置 | 1/4（仅上报后详情最新位置正确；该例含新增的“更早 ts 不覆盖”断言，基线同样通过） |
| 降采样 | 0/5 |
| 日汇总 | 0/6 |
| 导出 | 1/3（仅 10 万行行数正确） |
| 回归 | 2/3（仅权限/车队隔离失败） |
| 合计 | **5/32 通过，27 失败** |

参考解、alt-ref、第三实现（`ref-3-renamed-partitions`：`tp_YYYY_MM` 分区命名 + 每叶子分区独立复合索引）与第四实现（`ref-4-renamed-internals`：重命名 `get_engine/reset_engine` 并以原生 psycopg 执行列表与日汇总 GET）均 32/32（实测与原始输出见 `EVIDENCE.md`）。三个规避样本失败点以安静环境实测为准：evade-1 分区与索引组 5 例（月分区/BRIN 等效、月窗裁剪、复合索引、无全表扫描、维护幂等；深页延迟在安静环境可通过，不再列为稳定失败点）；evade-2 日汇总的“全量与明细对账”（查询扫了 `trajectory_points`，PostgreSQL 表统计可见）；evade-3 降采样 4 例 + 深页 + 键集分页。反例：把车辆列表拆成 count + items 两条 SQL 的实现被新判分器拦下——**30 通过 / 2 失败**（`test_vehicle_list_uses_single_query`、`test_vehicle_list_has_no_n_plus_one_at_scale`；`evidence/round4/mutation-m7-two-query-list.txt`）。
