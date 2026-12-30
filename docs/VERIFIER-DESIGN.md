# 判分器设计（10 文件 · 32 例）

## 1. 文件与用例分布

| 文件 | 作用 | 用例数 |
|---|---|---|
| `verifier/conftest.py` | session 级准备夹具库与规模库；把被测应用切到指定库；提供 `client_fixture`/`client_scale` | — |
| `verifier/support.py` | 建库/迁移/seed/维护命令封装；字面夹具与期望常量；独立 Python oracle；EXPLAIN/索引/分区目录解析；SQL 计数；ASGI 流式消费 | — |
| `verifier/test_pg_partitions.py` | 分区与索引（月分区或 BRIN 等效、月窗裁剪、复合索引命中、无全表扫描、跨月完整、维护幂等） | 6 |
| `verifier/test_trajectory.py` | 轨迹查询（缺窗 422、缺省 24h、>7 天 422、键集分页、深页延迟） | 5 |
| `verifier/test_latest.py` | 最新位置（列表 1 查询、上报更新、无 N+1、离线） | 4 |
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
  - 车 9：2026-03-05 31 点，增量重算测试专用（测试中再插入 03-07 的点，不污染车 2 的字面期望）。
- **规模库**（默认现场 `seed_gps.py` 灌入 2000 车 / 180 天 / 31,283,100 点；`GPSKIT_SCALE_DSN` 可复用）：用于车辆列表 N+1、深页延迟、分区裁剪/缓冲页、导出 10 万行/内存/超限。
- 两个库均为临时库，连接串只从 `GPSKIT_ADMIN_DSN` 与 `PGPASSWORD`/pgpass 派生；仓库不含口令。

## 3. 独立性与反自证

- 判分器**不导入**被测实现的查询/服务模块，只通过 `app.main:app`（TestClient）发 HTTP 请求，以及直接查 PostgreSQL 系统目录/`EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)`。
- 期望值有两层：
  1. **字面常量**：`TRACK_FULL_POINTS=181`、`TRACK_DOWNSAMPLED_POINTS=32`、`TRACK_FULL_KM=24.913333333333334`、零速代表偏移 `[600,660,720,780,840]`、最高速偏移 1330/88.8；日汇总 03-05/06/07 的 distance `16.88888888888889 / 6.416666666666667 / 4.833333333333333`、stop `360/0/50`、overspeed `2/0/2`、point_count `120/31/31`。
  2. **独立 Python oracle**（`support.expected_daily_stats`）：从数据库读出原始点，按 TASK §3.2 规则逐间隔重算，与接口/汇总表比对；不调用被测 SQL。
- 字面常量由夹具速度时间线手算；夹具生成与期望计算是两段独立代码。

## 4. 两种正确实现都接受的口径

- **存储方案 A**：`trajectory_points` 为按月 RANGE 分区表，子分区边界必须整月、覆盖 2026-01..06；窄窗查询计划只出现 `trajectory_points_y2026m03`（不扫其它月）。
- **存储方案 B**：单表 + `ts` 的 BRIN 索引（有效）+ `(vehicle_id, ts[, id])` 复合 B-tree；窄窗查询必须命中复合或 BRIN 索引且共享页 < 4000 页、无 `Seq Scan on trajectory_points`。
- 判分器**不检查**索引名、CSS 类名、函数名、模块名或分区命名，只检查 `pg_class/pg_index/pg_am` 的目录事实、计划节点、错误码与响应字段。
- 错误码与字段来自 TASK 公布契约：`INVALID_WINDOW`、`WINDOW_TOO_LARGE`、`INVALID_CURSOR`、`VEHICLE_NOT_FOUND`、`UNAUTHORIZED`、`FORBIDDEN`、`VALIDATION_ERROR`、`NOT_FOUND`、`EXPORT_LIMIT_EXCEEDED`、`UNKNOWN` 路由为 `NOT_FOUND`。
- `latest` 对象只断言 `ts/lat/lon/speed_kmh`（基线多返回的 `id/heading/mileage_km` 不影响判定）。

## 5. 等价性（参考解 vs alt-ref）

- 两实现在同一夹具库上、对车 2 的 03-05..03-07 调用 `POST summary/recompute` 后读取 `daily_vehicle_stats`；对车 1 的 30 分钟窗口调用 `/track?downsample=true`；逐字段比较：distance_km/stop_seconds/overspeed_count/point_count/max_speed_kmh、抽稀点数与抽稀里程。结果写入 `evidence/equivalence-solution-vs-alt.txt`（差异 0，容差 1e-9）。
- 依据：参考解用一条窗口 CTE `FULL OUTER JOIN`；alt-ref 用两条独立聚合 SQL（点维度/间隔维度）在 Python 合并，SQL 形状不同、结果相同。

## 6. 性能与阈值（均写进 TASK）

| 指标 | 方法 | 阈值 | 参考解实测 | 基线 |
|---|---|---|---|---|
| 车辆列表查询数 | SQLAlchemy `before_cursor_execute` 计数 SELECT/WITH（忽略 `SELECT 1` 预检） | 1 条（200 辆也不得 N+1） | 1 | 11（9 辆）/201（200 辆） |
| 200 辆列表耗时 | 单次请求计时 | < 2.0 s | 远低于阈值 | 逐车查询，超时/超阈值 |
| 深页/单页延迟 | 规模库 7 天窗、limit=100，先翻 30 页取得游标，再测 5 次；单页也须 ≤ 阈值 | 每页与中位数 ≤ 0.30 s；返回第 3001..3100 点 | 约 0.01–0.03 s/页 | 无游标/返回第 1..100 点，且全表扫描 |
| 窄窗缓冲页 | `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)`，车辆 1 + 2026-03-15 一天 + LIMIT 500 | 共享页 < 4000，无 Seq Scan 整表 | 约 10–300 页（仅 3 月分区） | 读取 155 万行历史，缓冲页远超阈值 |
| 导出内存峰值 | `tracemalloc` 包住 100,000 点 NDJSON 流消费（预热后） | < 40 MiB | 见 EVIDENCE | 整表读入 + 拼接，超过阈值 |
| 导出超限 | 7 天窗（120,961 点）> 100,000 | 413 `EXPORT_LIMIT_EXCEEDED` | 413 | 200（无上限） |

> 参考解实际数字与原始输出见 `EVIDENCE.md` 与 `evidence/measure-*.txt`。

## 7. 基线预期（竞标 §5 原文口径）

| 组 | 基线通过 / 总数 |
|---|---|
| 分区与索引 | 0/6 |
| 轨迹查询 | 1/5（仅 `/track` 缺省 24 小时） |
| 最新位置 | 1/4（仅上报后详情最新位置正确） |
| 降采样 | 0/5 |
| 日汇总 | 0/6 |
| 导出 | 1/3（仅 10 万行行数正确） |
| 回归 | 2/3（仅权限/车队隔离失败） |
| 合计 | **5/32 通过，27 失败** |

参考解与 alt-ref 均 32/32。三个规避样本预期失败点：evade-1 分区与索引组（至少“月分区/BRIN 等效”与“月窗裁剪”）；evade-2 日汇总的“全量与明细对账”（查询扫了 `trajectory_points`）；evade-3 降采样 4 例 + 深页 + 键集分页。
