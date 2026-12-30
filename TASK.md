# gpskit 车队轨迹查询平台 · 性能优化（FastAPI + React + PostgreSQL 17）

> 题号 p18961 / 18961 · 竞标承诺题目：车联网轨迹查询性能优化（按月分区、最新位置表单查询、降采样、日汇总与流式导出）
> 初始工程 28 个源文件 → 参考解 38 个源文件 · 判分器 10 文件 32 例 · 第二正确实现 + 三类规避样本
> 全部车辆、司机、坐标、轨迹均为程序合成（SEED=20261227），不含任何真实数据。

## 1. 场景

gpskit 是一个车队轨迹查询平台：2000 辆车、180 天、约 3100 万个轨迹点。现有实现（`gpskit/` 初始代码）功能能跑通，但在真实规模下存在五类性能问题，客户要在三轮反馈中逐步把它们改好：

1. 轨迹全部放在一张单表里，按车辆 + 时间查历史要几十秒；跨月查询扫全表。
2. 车辆列表逐车查询最新位置（N+1）；列表、详情和在线状态口径不一致。
3. 地图一次拉全部原始点，浏览器卡死；没有服务端 1 分钟抽稀；轨迹分页用 OFFSET + 硬上限 100。
4. 日汇总每次请求实时聚合（UTC 日界、停留按点数×10 秒、超速按点数），既慢又与明细对不上。
5. 导出把 10 万点全部读进内存再一次性返回，没有上限保护；错误响应结构不统一。

三轮需求见 `trajectory.md`。本题的最终验收以下文 §4–§7 的契约为准。

## 2. 技术栈与版本（实测）

| 层 | 版本 |
|---|---|
| Python | 3.13.14 |
| FastAPI / Uvicorn | 0.115.14 / 0.35.0 |
| SQLAlchemy / Alembic / Pydantic | 2.0.41 / 1.16.5 / 2.11.7 |
| psycopg（binary） | 3.2.9 |
| PostgreSQL | 17.6（本机共享实例 127.0.0.1:5433） |
| pytest / httpx | 8.4.1 / 0.28.1 |
| Node.js | 22.23.4 |
| React / Vite / TypeScript | 18.3.1 / 5.4.14 / 5.7.2 |
| Vitest / Playwright | 2.1.9 / 1.51.0（系统 Edge 作为浏览器） |

离线依赖：`gpskit/backend/requirements.txt` + `wheelhouse/`（Python 3.13 win_amd64 全量 wheel）。前端 `gpskit/frontend/package.json` + `package-lock.json`。数据库口令只从环境变量 / pgpass 读取，仓库不含任何口令。

## 3. 初始工程（`gpskit/`）

```
gpskit/backend/app/            14 个初始源文件（main、db、models、schemas、deps、errors、config、
                               services、partitioning、routes_vehicles、routes_trajectory、
                               routes_summary、routes_export、__init__）
gpskit/backend/migrations/     0001_initial.py（单表 + 唯一主键 id + (vehicle_id) 单列索引）
gpskit/backend/scripts/        seed_gps.py、maintain_partitions.py
gpskit/frontend/src/           10 个初始源文件（React 18 + Vite 5 + TS 5）
gpskit/backend/tests/          可见冒烟单测（5 个纯函数用例）
gpskit/frontend/tests/         可见 Vitest 2 例
gpskit/frontend/e2e/           可见 Playwright 1 例
```

**源文件计数口径**（初始 28 → 参考解 38）：`gpskit/backend/app/**/*.py`、`gpskit/backend/migrations/env.py`、`gpskit/backend/migrations/versions/*.py`、`gpskit/backend/scripts/*.py`、`gpskit/frontend/src/**/*.{ts,tsx,css}`；不含配置、迁移 mako、测试与构建产物。参考解新增 7 个后端源文件（`cursors.py`、`downsample.py`、`query_trajectory.py`、`query_latest.py`、`query_summary.py`、`query_export.py`、`migrations/versions/0002_partition_trajectory.py`）与 3 个前端源文件（`features/track/useTrack.ts`、`features/summary/useSummary.ts`、`features/export/useExport.ts`），共 38 个。

### 3.1 数据库表结构（契约）

迁移创建（参考解在 0002 中把 `trajectory_points` 改为按月 RANGE 分区，或由第二实现保留单表）：

| 表 | 列 |
|---|---|
| `vehicles` | id int PK, plate_no varchar(32) unique, driver_name varchar(64), driver_phone varchar(32) null, fleet varchar(16)（`north`/`south`）, model varchar(64), created_at timestamptz |
| `drivers` | id int PK, name varchar(64), license_no varchar(32), phone varchar(32) null, vehicle_id int FK |
| `trajectory_points` | id bigint, vehicle_id int FK, ts timestamptz, lat double, lon double, speed_kmh double, heading double null, mileage_km double null |
| `vehicle_latest_positions` | vehicle_id int PK FK, ts timestamptz, lat double, lon double, speed_kmh double, updated_at timestamptz |
| `daily_vehicle_stats` | vehicle_id int, stat_date date, distance_km double, stop_seconds int, overspeed_count int, point_count int, max_speed_kmh double null, updated_at timestamptz, PK(vehicle_id, stat_date) |

`trajectory_points` 的主键在单表方案为 `(id)`，在分区方案为 `(id, ts)`；`ts` 按 UTC 存储。判分器直接向上述表按列名插入字面夹具，因此列名/类型必须保持。

### 3.2 日汇总规则（Asia/Shanghai 本地日）

对同一车辆的全部点按 `(ts, id)` 排序，`p` 为当前点、`prev` 为前一个点：

- **间隔**：仅当 `(p.ts - prev.ts) <= 900 秒` 时成立。间隔的里程与停留秒数记在 **prev 的本地日**（跨零点归属规则）。
- **里程** `distance_km`：间隔两端点的 haversine 距离，`R = 6371.0088 km`。
- **停留** `stop_seconds`：间隔两端速度都 `< 3 km/h` 时，累加该间隔秒数（整数）。
- **超速次数** `overspeed_count`：速度 `> 80 km/h` 的连续段算一次；段首条件为 `speed > 80` 且（无前一点，或前一点速度 ≤ 80，或与前行间隔 > 900 秒）。计在 **段首点的本地日**。
- **点数** `point_count`、**最高速度** `max_speed_kmh`：按点的本地日统计。
- 本地日：`(ts AT TIME ZONE 'Asia/Shanghai')::date`（时区可由 `GPSKIT_TZ` 覆盖，默认值即上述）。
- 阈值可用环境变量覆盖：`GPSKIT_STOP_SPEED_KMH=3`、`GPSKIT_OVERSPEED_KMH=80`、`GPSKIT_MAX_INTERVAL_SECONDS=900`。

`GET /api/vehicles/{id}/summary` **必须读取 `daily_vehicle_stats`**，不得在请求时扫描 `trajectory_points`。`POST /api/vehicles/{id}/summary/recompute` 只重算并覆盖 `[from_date, to_date]` 的汇总行，范围外日期的行与 `updated_at` 必须保持不变（增量、幂等）。

### 3.3 1 分钟降采样规则

`GET /api/vehicles/{id}/track`（默认 `downsample=true`）与 `GET .../trajectory?downsample=true`：

- 窗口为闭区间 `[start, end]`；`M = floor((end - start) / 60 秒)`。
- 输出：窗口内**首个原始点**、每个完整 1 分钟桶 `[start+k*60s, start+(k+1)*60s)`（k=0..M-1）中**速度最大的点**（并列取最早）、窗口内**最后一个原始点**；与首/末点重复时按 `id` 去重。
- 因此当数据填满每个桶且首/末点不是所在桶代表点时，点数为 `M + 2`（示例：30 分钟窗口为 32 个点）。
- `downsample=false` 时返回窗口内全部原始点（按 `(ts, id)` 升序）。
- 降采样必须在服务端完成；不得把全量原始点交给浏览器再抽稀。

### 3.4 时间窗与分页

- 统一闭区间 `[start, end]`，ISO 8601 且必须带时区（`Z` 或 `±HH:MM`）。
- `GET .../trajectory` 与 `GET .../export`：`start`、`end` **必须同时提供**，缺任一返回 `422 INVALID_WINDOW`；`start > end` 同样 `422 INVALID_WINDOW`。
- `GET .../track`：`start`/`end` 可同时省略，缺省窗口为 `[now - 24 小时, now]`；只提供一个返回 `422 INVALID_WINDOW`。
- 任意端点：`end - start > 7 天` → `422 WINDOW_TOO_LARGE`。
- 轨迹分页：`limit` 默认 500，范围 1..2000；按 `(ts, id)` 升序键集分页；`cursor` 为不透明字符串，非法游标 → `422 INVALID_CURSOR`；`next_cursor` 为 null 表示结束。

## 4. HTTP 契约

### 4.1 鉴权与车队隔离

- 请求头 `X-API-Key`；密钥及角色从 `GPSKIT_API_KEYS`（JSON）读取：
  `{"key": {"role": "admin|operator|viewer", "fleet": "*|north|south"}}`。
- 缺失或未知密钥 → `401 UNAUTHORIZED`。
- 写接口（`POST /api/vehicles/{id}/location`、`POST /api/vehicles/{id}/summary/recompute`）需要 `admin` 或 `operator`；`viewer` → `403 FORBIDDEN`。
- 车队作用域：`fleet != "*"` 的密钥只能看到本车队车辆；越权访问按 `404 VEHICLE_NOT_FOUND` 处理；列表只返回本车队。
- 车辆不存在（任意端点、任意方法）→ `404 VEHICLE_NOT_FOUND`。
- 所有错误响应统一为：
  `{"error": {"code": "<字符串>", "message": "<字符串>", "details": <任意|null>}}`
  不得出现 FastAPI 默认的顶层 `detail` 字段。校验错误码 `VALIDATION_ERROR`（422）；未知路由 `NOT_FOUND`（404）。

### 4.2 端点

| 方法与路径 | 说明 |
|---|---|
| `GET /api/health` | 无需密钥；返回 `{"status":"ok","database":"ok"}` |
| `GET /api/vehicles?limit=50&offset=0&fleet=` | limit 1..200；返回 `{items,total,limit,offset}`；每项含 `id,plate_no,driver_name,fleet,model,online,latest`，`latest` 为 `{ts,lat,lon,speed_kmh}` 或 null；**整个列表（items 与 total）必须由恰好 1 条业务 SQL 提供**（不得先 count 再查 items 的两条 SQL，也不得逐车查询） |
| `GET /api/vehicles/{id}` | 详情；`online` 与 `latest` |
| `POST /api/vehicles/{id}/location` | body `{ts,lat,lon,speed_kmh,heading?,mileage_km?}`；201，返回 `{vehicle_id,point,latest,online}`；插入轨迹点并 upsert 最新位置（更早的 ts 不覆盖更新的最新位置） |
| `GET /api/vehicles/{id}/trajectory?start&end&cursor&limit&downsample` | 键集分页；返回 `{vehicle_id,start,end,limit,downsampled,points,next_cursor}` |
| `GET /api/vehicles/{id}/track?start&end&downsample` | 地图轨迹；默认 downsample=true；返回 `{vehicle_id,start,end,downsampled,count,points}` |
| `GET /api/vehicles/{id}/summary?from_date&to_date` | 默认最近 7 个本地日；返回 `{vehicle_id,from_date,to_date,days:[{stat_date,distance_km,stop_seconds,overspeed_count,point_count,max_speed_kmh,updated_at}]}`；只读汇总表 |
| `POST /api/vehicles/{id}/summary/recompute` | body `{from_date,to_date}`；返回 `{vehicle_id,from_date,to_date,rows,dates}`；增量幂等，范围外 `updated_at` 不变 |
| `GET /api/vehicles/{id}/trajectory/export?start&end` | NDJSON（`application/x-ndjson`），每行 `{id,ts,lat,lon,speed_kmh,heading,mileage_km}`；按 `(ts,id)` 升序；超过 `GPSKIT_EXPORT_MAX_POINTS`（默认 100000）→ `413 EXPORT_LIMIT_EXCEEDED`（details 含 `limit` 与 `rows`） |

- 在线阈值：`latest.ts >= now() - 300 秒` 为 `online=true`（`GPSKIT_OFFLINE_AFTER_SECONDS`）。
- 轨迹点 JSON：`{id,ts,lat,lon,speed_kmh,heading,mileage_km}`，`ts` 为 UTC ISO 8601（`Z` 结尾）。
- 其他环境变量：`GPSKIT_DATABASE_URL`（必填，示例 `postgresql+psycopg://postgres@127.0.0.1:5433/gpskit`，口令走 `PGPASSWORD` 或 pgpass）、`GPSKIT_TRAJECTORY_LIMIT=500`、`GPSKIT_TRAJECTORY_MAX_LIMIT=2000`、`GPSKIT_DEFAULT_TRACK_HOURS=24`、`GPSKIT_MAX_WINDOW_DAYS=7`、`GPSKIT_EXPORT_MAX_POINTS=100000`。

## 5. 性能与判定口径（32 例 = 7 组）

判分器在独立数据库上执行，**不绑定 CSS 类名、内部函数名、模块名、索引名或分区子表名**，只检查 HTTP 契约、表结构、执行计划、目录事实与量测结果。判分器以独立 `uvicorn app.main:app` 子进程 + 公开环境变量 `GPSKIT_DATABASE_URL` 启动被测应用并经 HTTP 发请求（不导入 `app.db` 等内部模块）；**唯一例外**是“导出 10 万点内存峰值”一例在判分器进程内用公开 ASGI 入口 `app.main:app` + `TestClient` 以 `tracemalloc` 量 Python 堆峰值（其余 31 例均为独立 uvicorn 子进程 + HTTP）。**车辆列表的查询条数**按判分器与 PostgreSQL 之间的本地协议计数代理统计：一次 `GET /api/vehicles` 期间被测应用执行的业务 SQL（`SELECT`/`WITH`，不含连接探活 `SELECT 1` 与驱动初始化查询）必须**恰好 1 条**；该口径与 ORM、驱动、内部函数名无关（SQLAlchemy 与原生 psycopg 实现均适用）。`GET summary` 不扫 `trajectory_points`、必须读 `daily_vehicle_stats` 与列表不扫 `trajectory_points` 用 PostgreSQL 表统计（`pg_stat_user_tables` 扫描增量）作辅助断言。允许并接受两种存储方案：

- 方案 A（参考解）：`trajectory_points` 按月 RANGE 原生分区，每个分区 `(vehicle_id, ts, id)` 复合索引（建在父表上的分区索引自动下发子分区，或在每个叶子分区上各自建等效复合索引，两种层级都接受；子分区名不限定），日汇总表增量重算。
- 方案 B（第二正确实现）：单表 + `ts` 的 BRIN 索引 + `(vehicle_id, ts, id)` 复合 B-tree，日汇总表增量重算（实现 SQL 可不同）。
- 仅建普通大索引（既不分月、也没有 BRIN）不算完成月裁剪。

32 例清单：

| 组 | 例数 | 用例 |
|---|---|---|
| 分区与索引 | 6 | 按月分区存在且范围正确（或单表 BRIN + 复合索引等效）；时间窗查询的计划只扫描边界覆盖目标月（2026-03-15）的叶子分区（按 `pg_inherits` 与分区边界动态判定，不依赖子分区名）；`(vehicle_id, ts[, id])` 复合索引被计划命中（父表分区索引或每个叶子分区各自的等效复合索引均可）；大表窄窗无全表扫描（buffers < 4000 页）；跨月查询结果完整（151 点）；分区维护脚本幂等（2026-07..09 重复执行） |
| 轨迹查询 | 5 | 缺 start/end → 422 INVALID_WINDOW；`/track` 只给 start 或只给 end → 422 INVALID_WINDOW；start > end → 422 INVALID_WINDOW；limit=0 / 2001 → 422 VALIDATION_ERROR；`/track` 缺省 24 小时；>7 天 → 422 WINDOW_TOO_LARGE；键集分页 151 点/limit 37 无重无漏 5 页；非法 cursor → 422 INVALID_CURSOR；深页（第 30 页后，limit=100）每页与 5 次中位数 ≤ 0.30 秒且返回第 3001..3100 点（瞬时抖动时同页重试一次；中位数超预算时再取一组 5 次，两组取较小者） |
| 最新位置 | 4 | **车辆列表恰好 1 条业务 SQL（含总数；协议计数代理统计，排除 `SELECT 1`/驱动初始化）且不扫描 `trajectory_points`（表统计）**；上报后最新位置正确且 online=true，**再上报更早的 ts 不覆盖更新的最新位置**；200 辆车列表恰好 1 条业务 SQL、total=2000、耗时 < 2.0 秒（无 N+1；拆成 count + items 两条 SQL 或逐车查询均失败）；无位置或超过 300 秒显示离线 |
| 降采样 | 5 | 30 分钟窗口 32 点（= 30+2，首尾正确）；抽稀里程与原始里程误差 ≤2%；5 分钟停留保留 5 个零速代表点；最高速点 88.8（08:22:10）保留；`downsample=false` 返回 181 个原始点 |
| 日汇总 | 6 | 日里程与明细一致（03-05 16.888888…）；停留秒数（360/0/50）；超速次数（2/0/2）；跨零点归属（120/31 点、区间归属前一日）；增量重算幂等（只改 03-07 时 03-05 的 updated_at 不变）；全量与明细对账且查询不扫 `trajectory_points`、必须读取 `daily_vehicle_stats`，并覆盖 §3.2 边界夹具（间隔 900 秒计入、901 秒不计；停留 2.9 km/h 计入、3.0 km/h 不计；超速 80.0 km/h 不计、80.1 km/h 计入） |
| 导出 | 3 | 10 万点 NDJSON 10 万行且首尾 id 正确；10 万点进程内存峰值 < 40 MiB；7 天 120,961 点超限拒绝（413 EXPORT_LIMIT_EXCEEDED）；缺 start/end（含只给一端）→ 422 INVALID_WINDOW |
| 回归 | 3 | 权限隔离（401/403、viewer 调写接口含 summary/recompute → 403 FORBIDDEN、车队密钥越权访问详情/trajectory/track/summary/export → 404 VEHICLE_NOT_FOUND 与列表过滤）；非法车辆 404；错误结构统一（无顶层 detail） |

### 5.1 规模数据（`seed_gps.py`）

固定 `SEED=20261227`，无随机数：2000 辆车（10 辆热点车每 5 秒一个点 × 180 天 = 31,104,000 点；1,990 辆普通车每 2 天 12:00Z 一个点 = 179,100 点），合计 **31,283,100** 点；2000 个司机档案；`vehicle_latest_positions` 2000 行；`daily_vehicle_stats` 按日构建。热点车 1 的 id 从 1 连续递增（id=1 对应 2026-01-01T00:00:00Z），供深页与导出用例做字面断言。时间为 UTC，数据范围 2026-01-01T00:00:00Z 起 180 天。

### 5.2 判分库

`verifier/` 每次运行创建两个临时库（运行结束自动删除）：字面夹具库（9 辆车、550 个基点；日汇总边界用例随后向车辆 7 直接插入 17 个边界点，仍为 9 辆车，含跨月、跨本地零点、停留、超速、88.8 km/h 最高速等）与规模库（运行 `seed_gps.py` 灌入 31,283,100 点；也可用 `GPSKIT_SCALE_DSN` 复用已灌好的规模库）。夹具与期望值全部是字面常量或独立 Python oracle（`verifier/support.py`），不导入被测实现的查询函数；常规用例通过独立 `uvicorn app.main:app` 子进程与公开环境变量 `GPSKIT_DATABASE_URL` 启动并经 HTTP 调用、读 PostgreSQL 目录/统计/EXPLAIN；**“导出内存峰值”一例例外**：在判分器进程内用公开 ASGI 入口 `app.main:app` + `TestClient` 以 `tracemalloc` 量 Python 堆峰值。车辆列表的 SQL 条数由判分器与 PostgreSQL 之间的本地协议计数代理（`PgStatementProxy`，透明转发并解析 PostgreSQL v3 前端消息）统计。

## 6. 验收标准（平台 AC 原文与本题映射）

1. **一道完整的「FastAPI + React·性能优化」题：任务说明、初始 workspace、参考解、verifier 齐全。** → `TASK.md`、`trajectory.md`、`gpskit/`（28 源文件初始工程）、`solution/fix.patch`（→38 源文件参考解）、`verifier/`（10 文件 32 例）。
2. **环境能独立启动并稳定复现。** → `wheelhouse/` 离线 pip、`alembic upgrade head`、`seed_gps.py`、`uvicorn app.main:app --port 8228`、`vite preview --port 4173`、`run.sh`/`run.ps1`；EVIDENCE.md 的命令与原始输出。
3. **verifier 由工程师独立设计复核，覆盖功能与回归，含正确性检查，适用时含性能/交互。** → 32 例覆盖功能（422/404/分页/汇总/导出）、回归（权限/错误）与性能（分区裁剪/缓冲页/深页 0.30s/内存 40MiB）；人工复核记录见任务交接 `human-review.json`（本文件不代签）。
4. **不完整实现与规避测试不通过；不同正确实现均通过。** → 三种规避样本（不分区大索引 / 实时聚合日汇总 / 前端全量点抽稀）均被拦；四种正确实现（月分区 + 父表分区复合索引；单表 + BRIN + 两查询日汇总；`tp_YYYY_MM` 分区命名 + 每叶子分区独立复合索引；重命名内部函数并改用原生 psycopg 执行列表/汇总）均 32/32，且日汇总与抽稀里程逐组一致；**反例：把车辆列表拆成 count + items 两条 SQL 的实现被新判分器判失败（30 通过/2 失败，两个列表用例）**。
5. **附来源与授权说明。** → `SOURCES.md`、`LICENSE`、`THIRD_PARTY_NOTICES.md`；数据全合成，授权覆盖 AI 训练/评测与改写。

## 7. 复现

```bash
# 1) PostgreSQL 17.6（5433）上建库；口令只放环境变量 / pgpass
export GPSKIT_ADMIN_DSN=postgresql://postgres@127.0.0.1:5433/postgres
export PGPASSWORD=...   # 或使用 ~/.pgpass
python -m venv .venv && . .venv/bin/activate
pip install --no-index --find-links wheelhouse -r gpskit/backend/requirements-dev.txt

# 2) 判分（32 例；自动建夹具库 + 规模库，规模库默认现场 seed）
bash run.sh

# 3) 手动起服务
export GPSKIT_DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:5433/gpskit
cd gpskit/backend && alembic upgrade head && python scripts/seed_gps.py
uvicorn app.main:app --port 8228
cd ../frontend && npm ci && npm run build && npm run preview -- --port 4173
```

Windows 对应 `run.ps1`；判分器参数与期望结果见 `README.md` 与 `EVIDENCE.md`。

## 8. 交付物

`TASK.md`；`trajectory.md`（三轮）；`gpskit/` 初始工程（28 源文件）；`solution/fix.patch`（参考解，38 源文件）；`verifier/`（10 文件 32 例）；`run.sh`（及 `run.ps1`）；`SOURCES.md`；`EVIDENCE.md`；`MANIFEST.sha256`；`README.md`、`docs/AC-MAP.md`、`docs/VERIFIER-DESIGN.md`、`docs/BRANCHES.md`、`FIXLOG.md`；`evidence/`（各分支判分原始输出、EXPLAIN 基线/参考、等价性、版本、干净 workspace 校验）。
