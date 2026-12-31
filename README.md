# p18961 · gpskit 车队轨迹查询性能优化题包

FastAPI 0.115 + SQLAlchemy 2.0 + PostgreSQL 17（原生月分区）+ React 18 + Vite 5 + TypeScript 5 的性能优化题包。

- 题目说明：`TASK.md`
- 三轮需求轨迹：`trajectory.md`
- 初始工程（28 源文件）：`gpskit/`
- 参考解补丁（→38 源文件）：`solution/fix.patch`
- 第二正确实现：`alt/fix.patch`（单表 + BRIN + 两查询日汇总）
- 三类规避样本：`evasion/evade-1.patch`、`evasion/evade-2.patch`、`evasion/evade-3.patch`
- 判分器（10 文件 32 例）：`verifier/`
- 证据账本：`EVIDENCE.md` 与 `evidence/`
- 交付物清单与摘要哈希：`MANIFEST.sha256`
- 分支模型：`docs/BRANCHES.md`
- 依赖来源与授权：`SOURCES.md`、`THIRD_PARTY_NOTICES.md`、`LICENSE`

## 快速复现（判分 32 例）

要求：Python 3.13.14、Node.js 22.23.4、PostgreSQL 17.6（127.0.0.1:5433）、Playwright 1.51.0（使用系统 Edge，无需下载浏览器）。

```bash
# 数据库连接（口令只放环境变量或 pgpass，不写进仓库）
export GPSKIT_ADMIN_DSN=postgresql://postgres@127.0.0.1:5433/postgres
export PGPASSWORD=...        # 或配置 ~/.pgpass

# 离线安装后端（wheelhouse 为 Python 3.13 win_amd64 全量 wheel）
python -m venv .venv && . .venv/bin/activate
pip install --no-index --find-links wheelhouse -r gpskit/backend/requirements-dev.txt

# 一条命令跑 32 例：自动建夹具库与规模库（规模库现场 seed 31,283,100 点）
bash run.sh
```

Windows：`run.ps1`（`$env:GPSKIT_PYTHON` 指向 Python 3.13 解释器）。

说明：

- 判分器默认每次现场执行 `seed_gps.py` 灌入 31,283,100 点（约数分钟，取决于机器）；设置 `GPSKIT_SCALE_DSN=postgresql+psycopg://postgres@127.0.0.1:5433/<已灌好的库>` 可复用已灌好的规模库（判分器会核对行数为 31,283,100）。
- 判分器运行结束会删除它自己创建的临时库；`GPSKIT_SCALE_DSN` 指向的库不会被删除。
- 初始基线（`review-p18961`/main）应得到 **5 通过 / 27 失败**；应用 `solution/fix.patch` 或 `alt/fix.patch` 后为 **32 passed**；分支 `solution-ref`、`alt-ref`、`ref-3-renamed-partitions`、`ref-4-renamed-internals` 均 **32 passed**；三个规避样本分别被对应分组拦截（evade-1 为 27/5，evade-2 为 31/1，evade-3 为 26/6）。实测与原始输出见 `EVIDENCE.md`。

## 跑初始工程（手动）

```bash
export GPSKIT_DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:5433/gpskit
cd gpskit/backend
alembic upgrade head
python scripts/seed_gps.py                 # 2000 辆车 / 180 天 / 31,283,100 点
uvicorn app.main:app --port 8228

cd ../frontend
npm ci && npm run build
npm run preview -- --port 4173             # 默认 API 代理指向 127.0.0.1:8228（开发用 npm run dev）
```

可见测试：

```bash
cd gpskit/backend && python -m pytest -q            # 5 个纯函数冒烟
cd gpskit/frontend && npm test                      # 2 个 Vitest
cd gpskit/frontend && npm run e2e                   # 1 个 Playwright（需先 npm run build）
```

## 初始工程结构

```
gpskit/
  backend/
    app/                  FastAPI 路由、模型、配置、错误、服务（初始为朴素实现）
    migrations/           Alembic（0001_initial：车辆/司机/轨迹点单表/最新位置/日汇总）
    scripts/              seed_gps.py（确定性合成数据）、maintain_partitions.py
    tests/                可见冒烟单测
    alembic.ini, pytest.ini, requirements*.txt
  frontend/
    src/                  React 18 + TS 5 页面（车辆列表、轨迹、日汇总、导出）
    tests/ e2e/           可见 Vitest / Playwright
    package.json, package-lock.json, vite/vitest/playwright 配置
```

## 参考解做了什么（`solution/fix.patch`）

1. **按月原生分区**：`trajectory_points` 改为 `PARTITION BY RANGE (ts)`，建 2025-01..2027-12 整月子表，父表 `(vehicle_id, ts, id)` 复合索引自动下发；`partitioning.py` 实现幂等的 `CREATE TABLE IF NOT EXISTS ... PARTITION OF`。
2. **键集分页 + 服务端抽稀**：`cursors.py` 不透明游标（严格校验）、`query_trajectory.py` 键集查询、`downsample.py` 1 分钟分桶（最高速代表 + 首尾点）、`GET /track` 默认抽稀；前端 `useTrack.ts` 直接使用服务端抽稀结果。
3. **最新位置表单查询**：`query_latest.py` 用 `vehicles LEFT JOIN vehicle_latest_positions` + `count(*) OVER()` 一条 SQL；上报 location 时 insert 轨迹点 + upsert 最新位置（更早的 ts 不覆盖）。
4. **日汇总增量重算**：`query_summary.py` 单条窗口 CTE 同时算间隔维度（归属 prev 本地日）与点维度（归属当前本地日），只删/写指定日期范围；`GET summary` 只读 `daily_vehicle_stats`。
5. **流式导出**：`query_export.py` 先 `count(*)` 判断 100,000 上限，再 `stream_results=True + yield_per=1000` 分批产出 NDJSON；超限 413 `EXPORT_LIMIT_EXCEEDED`。

第二正确实现（`alt-ref`）保留单表，加 `BRIN(ts)` 与 `(vehicle_id, ts, id)` 复合 B-tree，日汇总用两条独立聚合 SQL 在 Python 合并；同跑 32/32，日汇总与抽稀里程与参考解逐组一致（见 `evidence/equivalence-solution-vs-alt.txt`）。

## 分支模型

| 分支 | 说明 |
|---|---|
| `review-p18961`（默认分支；V1=`0912912f…` 已发布，返工 V2 在其上新增工程师复核记录） | 基线工程 + 题面 + 判分器 + 文档 + 证据；应用补丁后 32/32 |
| `solution-ref` | 参考解（月分区 + 日汇总表 + 流式导出） |
| `alt-ref` | 第二正确实现（单表 + BRIN + 两查询日汇总） |
| `ref-3-renamed-partitions` | 第三正确实现（`tp_YYYY_MM` 分区命名 + 每个叶子分区独立复合索引） |
| `ref-4-renamed-internals` | 第四正确实现（重命名内部引擎函数 + 原生 psycopg 执行列表与日汇总 GET） |
| `evade-1` | 不分区，只建一个大的 `ts` B-tree 索引 |
| `evade-2` | 日汇总每次请求实时聚合轨迹明细（不读汇总表） |
| `evade-3` | 后端返回全量原始点，抽稀与分页交给前端 |

## AC3 独立工程师复核（2026-12-31 已完成 · 结论：通过）

平台验收第 3 条原文：「verifier 由工程师独立设计复核，覆盖功能与回归，含正确性检查，适用时含性能/交互。」V1（`0912912f…`，平台 version 1）曾把该项列为待完成的阻塞项，平台据此退回返工（rework 事件 77445，2026-12-31T07:41:48Z）。该项其后由真实人类工程师完成：

- 复核人（脱敏）：**软件开发工程师**——真实人类工程师，独立于实现方（非实现方启动的 AI 子代理或审查代理）；不提供任何个人姓名、账号、签名或联系方式。
- 复核日期：2026-12-31；结论：**通过**（复核人同意脱敏记录与原始结果日志写入公开仓库与平台订单消息）。
- 受审版本：`main` `0912912f088da70dd410c0a46939f4e5d0610a48`；verifier 树哈希 `6b54a48b494a6df69c562f5ab4967dc772ddede7`（10 文件 32 例）、gpskit 树 `305d476e…`、scripts 树 `3dd39e2b…`。
- 复核范围：依据 TASK.md、trajectory.md、平台 AC3 与中标竞标 bid 179140（accepted）原文，独立设计复核 32 例（月分区与索引 6、轨迹查询 5、最新位置 4、降采样 5、日汇总 6、导出 3、回归 3），核对功能/回归预期结果、「车辆列表恰好 1 条业务 SQL」协议计数口径、性能/资源断言（深页耗时、EXPLAIN、导出内存）与四套正确实现对三类规避样本的区分度。
- 实际结果：main 基线 5 通过 / 27 失败（exit 1，352.4s）；solution-ref / alt-ref / ref-3 / ref-4 各 32/32（exit 0）；evade-1 27/5、evade-2 31/1、evade-3 26/6（exit 1）。结果与预期一致，未发现新增阻塞性问题。
- 记录与原始日志（脱敏副本）存于 `evidence/engineer-review-2026-12-31/`（记录 json/md、SANITIZATION.md、8 份结果日志）并纳入 `MANIFEST.sha256`；详见 `EVIDENCE.md` §13。
- 本返工 V2 commit 只新增上述记录/日志并修订相关文档与清单；`verifier/`、`gpskit/`、`scripts/` 与受审版本逐字节相同（三树哈希一致，`git diff 0912912f..HEAD -- verifier gpskit scripts solution alt evasion wheelhouse` 为空）。
- 旧记录（受审 `4a6ee9dd…`，旧 GridLens 题包）不覆盖当前题包，不复用。工作台独立 AI 审查与本仓库自动化检查为补充自动证据（AI 身份如实披露），不与本工程师复核混同或替代。

## 判分口径摘要

- 32 例 = 分区与索引 6 + 轨迹查询 5 + 最新位置 4 + 降采样 5 + 日汇总 6 + 导出 3 + 回归 3。
- 硬阈值（与 `TASK.md` 一致）：深页/单页预算 0.30 秒；窄窗执行计划共享页 < 4000 页；10 万点导出进程内存峰值 < 40 MiB；在线阈值 300 秒；最大时间窗 7 天；导出上限 100,000 点。
- 判分器不绑定索引名、分区子表名、CSS 类名、内部函数名或模块名：常规用例以独立 `uvicorn app.main:app` 子进程 + 公开环境变量 `GPSKIT_DATABASE_URL` 发真实 HTTP 请求（**唯一例外**：导出 10 万点内存峰值一例在判分器进程内用公开 ASGI 入口 `app.main:app` + `TestClient` 以 `tracemalloc` 量 Python 堆峰值）；分区/索引从 `pg_inherits`/`pg_index` 递归动态发现（父表分区复合索引与每叶子分区独立复合索引都接受）。
- **车辆列表查询数为 1**：判分器在应用与 PostgreSQL 之间串一个本地协议计数代理（`PgStatementProxy`），统计一次 `GET /api/vehicles` 期间被测应用执行的业务 SQL（SELECT/WITH，排除连接探活 `SELECT 1` 与驱动初始化）必须**恰好 1 条**（含 total）。该口径与 ORM/驱动无关（SQLAlchemy 与原生 psycopg 实现均可）；把列表拆成 count + items 两条 SQL 或逐车 N+1 都会失败。
- 表访问用 PostgreSQL `pg_stat_user_tables` 扫描增量度量（辅助断言：列表不扫 `trajectory_points`；`GET summary` 不扫 `trajectory_points` 且读取 `daily_vehicle_stats`），不依赖 SQLAlchemy 事件或特定驱动。
- 接受两种存储方案（原生月分区 / 单表+BRIN+复合索引），只按可观察行为、目录事实、执行计划与量测结果判定。

## 已知取舍

- 性能判定用确定性/可复现指标（业务 SQL 条数、表扫描增量、执行计划缓冲页、行数、请求延迟中位数、进程内存峰值），不使用波动的 FPS；延迟阈值在参考解上实测约一个数量级的余量。
- 深页用例使用 30 次顺序翻页得到不透明游标，再测 5 次；游标格式不作为契约。共享机器瞬时抖动时单页重试一次、中位数超预算时再取一组 5 次取较小值，两次都超预算才判失败。
- 车辆列表“恰好 1 条业务 SQL”由本地 PostgreSQL 协议计数代理统计（每次测量启动全新 uvicorn 进程并让它经代理连库；统计 `Parse/Bind/Execute` 与简单查询中实际执行的 SELECT/WITH，忽略 `SELECT 1` 探活与连接建立期驱动初始化）；`SELECT 1` 这类探活与连接池历史不计入，结果与 ORM/驱动/内部函数名无关。日汇总“读汇总表、不扫轨迹表”与列表“不扫轨迹表”用 PostgreSQL 表统计增量作辅助断言（每次统计测量启动全新 uvicorn 进程并在请求后关闭它以刷新表统计）。
- 导出内存用 `tracemalloc` 测进程峰值，旧实现（整表读入 + 拼接字符串）会显著超出 40 MiB。
- React 端为可运行的业务页面与可见 Vitest/Playwright 冒烟；32 例判分聚焦 API/数据库契约与性能，前端交互由可见测试与 EVIDENCE 记录佐证。
