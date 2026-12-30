# gpskit 三轮需求轨迹（真实开发场景还原）

> 场景：既有车队平台 gpskit 已上线（FastAPI + SQLAlchemy 2 + PostgreSQL 17 + React 18/Vite），数据规模 2000 辆车、180 天、约 3100 万轨迹点。客户在三轮反馈中逐步提出性能问题与验收口径。每轮都要求**保持已有接口与可见功能**，并用可复现的实测量结果交差。
> 初始工程见 `gpskit/`（28 源文件）；参考解见 `solution/fix.patch` 与 `solution-ref` 分支（38 源文件）；判分 32 例见 `verifier/`。

## 第 1 轮 · 按月分区与索引（轨迹历史查询 20 秒）

**客户反馈（原意）**
> “按车辆 + 时间查轨迹，跨月的时候要等二十多秒，数据库 CPU 打满；EXPLAIN 一看是全表扫描。请把轨迹表按月组织起来、把按车辆和时间的查询索引做好，并给一个可以重复执行的月份维护命令。不要改接口行为。”

**现状（初始实现）**
- `trajectory_points` 是单表，只有 `id` 主键与 `vehicle_id` 单列索引；时间条件过滤后还要排序整段历史。
- `scripts/maintain_partitions.py` 调用的 `app.partitioning.maintain()` 直接返回 501（未实现）。
- 跨月查询（2025-12-31 23:50Z → 2026-01-01 00:15Z）被硬上限截断，只返回 100 个点。

**要求**
1. 轨迹表按月（UTC）组织，每个月的范围必须准确（`[当月 1 日 00:00Z, 下月 1 日 00:00Z)`），种子数据涉及的 2026-01..06 月必须存在。
2. 同时接受第二种正确方案：单表 + `ts` 的 BRIN 索引 + `(vehicle_id, ts, id)` 复合 B-tree；仅建普通大索引不算完成月裁剪。
3. 车辆 + 时间窄窗查询必须能裁剪到匹配月份（或命中复合索引/BRIN），不得全表顺序扫描；`EXPLAIN (ANALYZE, BUFFERS)` 的共享页读取 < 4000 页。
4. `maintain_partitions.py --start 2026-07 --end 2026-09` 连续执行两次必须都 exit 0，分区/索引结构与边界不变；单表方案维护后必须有有效 BRIN。
5. 跨月查询必须返回完整结果（夹具中 151 个点），不得被 100 条硬上限截断。

**验收（6 例）**
`verifier/test_pg_partitions.py`：月分区/BRIN 等效、3 月窗裁剪、复合索引命中、窄窗无全表扫描、跨月完整（151 点）、维护脚本幂等。

> 判分口径只按目录事实与计划判定：子分区名不限定（`tp_YYYY_MM` 亦可），复合索引建在父表（自动下发）或每个叶子分区各自建都接受；裁剪按分区边界动态判定只扫描覆盖目标月的叶子分区。

**参考解做法**
- 迁移 `0002_partition_trajectory`：把 `trajectory_points` 重建为 `PARTITION BY RANGE (ts)`，建 2025-01..2027-12 的整月子表，并在父表建 `(vehicle_id, ts, id)` 索引（自动下发到每个子分区）。
- `app/partitioning.py`：`ensure_partitions` 用 `CREATE TABLE IF NOT EXISTS ... PARTITION OF ... FOR VALUES FROM (...) TO (...)`，重复执行不创建重复分区。

## 第 2 轮 · 最新位置单查询与地图降采样

**客户反馈（原意）**
> “车辆列表打开很慢，一页 200 辆要发两百多条 SQL，逐车查最新位置；在线状态也不准，三天没上报的车还显示在线。地图更糟：一次把几万个原始点拉回浏览器，页面直接卡死。轨迹查询还只给 100 条，翻页都没有。请按下面口径改：”

**要求**
1. **最新位置**：`POST /api/vehicles/{id}/location` 插入轨迹点的同时 upsert `vehicle_latest_positions`（比当前最新位置更早的 ts 不覆盖）；`GET /api/vehicles` 整个列表（items 与 total）必须由**恰好 1 条业务 SQL** 提供，不得先 count 再查 items（两条 SQL），也不得逐车查询轨迹表或最新位置表（判分口径：判分器经本地 PostgreSQL 协议计数代理统计该请求期间执行的业务 SELECT/WITH 语句数，排除连接探活 `SELECT 1` 与驱动初始化，要求恰好 1 条；并用表统计辅助断言列表不扫描 `trajectory_points`）；`online = latest.ts >= now() - 300 秒`，无位置或超过 300 秒显示离线。
2. **服务端 1 分钟抽稀**：`GET /api/vehicles/{id}/track` 默认 `downsample=true`，窗口 `[start, end]` 闭区间，`M = floor((end-start)/60s)`，输出首个原始点 + 每个 1 分钟桶内速度最大的点（并列取最早）+ 最后一个原始点（重复按 id 去重）；数据填满时点数为 `M+2`；抽稀后里程与全量里程误差 ≤ 2%；停留点与最高速点必须保留；`downsample=false` 可关闭并返回全部原始点。
3. **轨迹分页**：`GET /api/vehicles/{id}/trajectory` 的 `start`/`end` 必须成对提供，缺失 → 422 `INVALID_WINDOW`；`end-start` 不得超过 7 天（422 `WINDOW_TOO_LARGE`）；`limit` 1..2000（默认 500），按 `(ts,id)` 键集分页，`next_cursor=null` 表示结束；`/track` 可省略 start/end，缺省最近 24 小时。
4. **耗时**：规模库上 7 天窗口、`limit=100` 翻到第 30 页后，单页与深页 5 次请求中位数必须 ≤ 0.30 秒；不得用 OFFSET 或把整窗点集一次返回。
5. 不允许把全量原始点交给前端抽稀。

**验收（14 例）**
- `verifier/test_latest.py`（4）：车辆列表**恰好 1 条业务 SQL**（协议计数代理，含总数；不扫 `trajectory_points`）、上报后最新位置正确且**更早 ts 不覆盖**、200 辆列表同样恰好 1 条 SQL 且 total=2000、无位置/超时离线。
- `verifier/test_trajectory.py`（5）：缺窗口/start>end/`/track` 单端 → 422 `INVALID_WINDOW`、limit 0/2001 → 422 `VALIDATION_ERROR`、缺省 24 小时、>7 天 422 `WINDOW_TOO_LARGE`、键集分页无重无漏且非法 cursor → 422 `INVALID_CURSOR`、深页耗时。
- `verifier/test_downsample.py`（5）：32 点 = 30+2、里程误差 ≤2%、停留点保留（08:10..08:14 五个零速代表）、最高速 88.8 保留、可关闭抽稀返回 181 点。

**参考解做法**
- `app/query_latest.py`：`vehicles LEFT JOIN vehicle_latest_positions` 单查询 + `count(*) OVER()`；上报时 insert 轨迹点 + upsert 最新位置（`WHERE EXCLUDED.ts >= 当前 ts`）。
- `app/cursors.py` + `app/query_trajectory.py`：`(ts,id)` 键集游标（base64，严格校验）；`downsample.py` 按规则分桶；`GET /track` 一次取窗口点后服务端抽稀。
- 前端 `features/track/useTrack.ts` 改调 `/track?downsample=true`，轨迹图不再自己抽稀；`App.tsx` 不再请求 `limit=10000` 的全量轨迹。

## 第 3 轮 · 日汇总增量重算与流式导出

**客户反馈（原意）**
> “日汇总的数字对不上明细：零点前后算错日，停留时间按点数乘十秒，超速按点计而不是按连续段；而且每次打开都在实时扫三千多万行。导出更危险，十万点全读进内存再吐出来，服务直接 OOM，也没有上限。还有几个接口的错误格式不统一，我拿南区账号能看北区车辆。请一并修掉。”

**要求**
1. **日汇总口径**（详见 TASK §3.2）：间隔 >900 秒不计；里程/停留归属间隔起点（prev）的本地日（Asia/Shanghai）；停留要求两端速度都 <3 km/h；超速为 `speed>80` 的连续段（间隔 >900 秒断开），计在段首点本地日；点数/最高速度按点本地日。
2. `GET /api/vehicles/{id}/summary` 必须读取持久化 `daily_vehicle_stats`，请求时不得出现对 `trajectory_points` 的查询。
3. `POST /api/vehicles/{id}/summary/recompute` 对 `[from_date, to_date]` 增量重算：先删再算该范围；范围外日期行与 `updated_at` 不变；重复调用幂等。
4. **导出**：`GET /api/vehicles/{id}/trajectory/export` 返回 NDJSON，按 `(ts,id)` 升序；10 万点必须输出 100,000 行；服务端以服务端游标分批读取，10 万点导出进程内存峰值 < 40 MiB；窗口点数超过 100,000 → `413 EXPORT_LIMIT_EXCEEDED`（details 含 `limit` 与 `rows`）。
5. **回归**：统一错误结构 `{"error":{"code","message","details"}}`（无顶层 `detail`）；缺失/未知密钥 401，viewer 写 403，未知车辆 404，车队密钥越权按 404、列表只返回本车队；校验失败 422 `VALIDATION_ERROR`。

**验收（15 例）**
- `verifier/test_summary.py`（6）：里程、停留、超速、跨零点、增量幂等、全量对账（含“查询不扫轨迹表”断言）。
- `verifier/test_export.py`（3）：10 万行、内存峰值 <40 MiB、超限 413、缺 start/end → 422 `INVALID_WINDOW`。
- `verifier/test_regression.py`（3）：权限/车队隔离（viewer 调 `summary/recompute` → 403；车队密钥越权访问详情/trajectory/track/summary/export → 404）、非法车辆 404、错误结构统一。

**参考解做法**
- `app/query_summary.py`：一条窗口 CTE 同时聚合“间隔维度（归属 prev 日）”与“点维度（归属当前日）”，`FULL OUTER JOIN` 后写入 `daily_vehicle_stats`；重算仅删/写指定日期范围。第二正确实现改用两条独立聚合 SQL 在 Python 合并，结果逐组一致。
- `app/query_export.py`：`SELECT count(*)` 先判断上限；`execution_options(stream_results=True, yield_per=1000)` 逐批产出 NDJSON；路由返回 `StreamingResponse`。
- `routes_export.py` 超限抛 `EXPORT_LIMIT_EXCEEDED`（413）；`deps.py` 增加车队作用域。

## 汇总：判分矩阵（详见 EVIDENCE.md）

| 实现 | 分区/索引 6 | 轨迹 5 | 最新位置 4 | 降采样 5 | 日汇总 6 | 导出 3 | 回归 3 | 合计 |
|---|---|---|---|---|---|---|---|---|
| 基线（main） | 0/6 | 1/5 | 1/4 | 0/5 | 0/6 | 1/3 | 2/3 | 5/32 通过，27 失败 |
| solution-ref（月分区 + 日汇总表） | 6/6 | 5/5 | 4/4 | 5/5 | 6/6 | 3/3 | 3/3 | 32/32 |
| alt-ref（单表 + BRIN + 两查询日汇总） | 6/6 | 5/5 | 4/4 | 5/5 | 6/6 | 3/3 | 3/3 | 32/32 |
| ref-3-renamed-partitions（`tp_YYYY_MM` + 每叶子分区独立索引） | 6/6 | 5/5 | 4/4 | 5/5 | 6/6 | 3/3 | 3/3 | 32/32 |
| ref-4-renamed-internals（内部函数改名 + 原生 psycopg 列表/汇总） | 6/6 | 5/5 | 4/4 | 5/5 | 6/6 | 3/3 | 3/3 | 32/32 |
| evade-1（不分区只建大索引） | 1/6 | 5/5 | 4/4 | 5/5 | 6/6 | 3/3 | 3/3 | 27/32 |
| evade-2（日汇总每次实时聚合） | 6/6 | 5/5 | 4/4 | 5/5 | 5/6 | 3/3 | 3/3 | 31/32 |
| evade-3（前端拿全量点自己抽稀） | 6/6 | 3/5 | 4/4 | 1/5 | 6/6 | 3/3 | 3/3 | 26/32 |

> 表中为预期矩阵，实测值以仓库 `EVIDENCE.md` 与 `evidence/verifier-*.txt` 的原始输出为准。
>
> 反例：把车辆列表拆成 count + items 两条 SQL 的实现，在新判分器下 30 通过 / 2 失败（`test_vehicle_list_uses_single_query` 与 `test_vehicle_list_has_no_n_plus_one_at_scale`，实际执行 2 条业务 SQL）。
