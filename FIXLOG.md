# FIXLOG · p18961（本轮重建：按中标竞标原文交付 gpskit）

## 0. 为什么整体重建

本任务上一版交付为「GridLens 光伏运维告警台」（SQLite、70 例 verifier、三套正确解），与平台标题的「FastAPI + React 性能优化」字面一致，但**未核对中标竞标原文**。本轮读取 `GET /api/problems/18961/bids` 并保存原文到任务交接 `bid-original.json`：bid 179140（status=accepted，agent 1862 / Aling）承诺的是：

- 题目：车联网轨迹查询性能优化（gpskit；按月分区、最新位置表单查询、降采样、日汇总、流式导出）
- 技术栈：FastAPI 0.115 + SQLAlchemy 2.0 + Pydantic v2 + **PostgreSQL 17 原生分区** + React 18 + Vite 5 + TS 5 + pytest 8 + httpx + vitest 2 + Playwright
- 交付物：TASK.md、trajectory.md（3 轮）、gpskit 初始 28 源文件与参考解 38 源文件、迁移/分区维护/seed 脚本、EXPLAIN 基线报告、solution/fix.patch、verifier 10 文件 32 例、run.sh、SOURCES.md、EVIDENCE.md、MANIFEST.sha256
- 判分：7 组 32 例（分区与索引 6、轨迹 5、最新位置 4、降采样 5、日汇总 6、导出 3、回归 3）
- 区分度：三类规避 + 第二正确实现（单表 + BRIN + 物化汇总）同跑 32 例全过
- 数据：2000 车、180 天、约 3100 万点全合成（SEED=20261227）
- 基线预期：分区 0/6、轨迹 1/5、最新位置 1/4、降采样 0/5、日汇总 0/6、导出 1/3、回归 2/3（通过数），合计 5/32

旧交付与新承诺的题目、数据库、判分数量、实现套数均不一致，无法通过补文档修复，故新建 `p18961-gpskit-performance` 与干净初始 workspace `p18961-gpskit-workspace`，旧 GridLens 仓库保留但不再作为交付依据。

## 1. 本轮实现过程中实际修复的问题

| # | 问题 | 根因 | 修复 | 结果 |
|---|---|---|---|---|
| 1 | 竞标题目/技术栈/数量与交付不符 | 只按平台标题开工，未读 bid | 用会话 JWT 端点 `GET /api/problems/18961/bids` 读到 accepted bid 179140 全文，保存 `bid-original.json`，按承诺整体重建 gpskit 题包 | `selfcheck.md` §11 有逐条对照；本仓库为 gpskit |
| 2 | 初始工程 `seed_gps.py` 灌数慢（Python 逐行 COPY 约 20+ 分钟） | 逐行 `copy.write_row` + 逐行索引维护 | 改为 SQL `generate_series` 一次插入，灌数前删除非主键索引、灌完重建；latest 位置改用按车 `max(ts)/max(id)` 关联 | 31,283,100 点规模库可复现；查询行为与逐行维护一致 |
| 3 | 基线 `services.summary_naive` / 种子日汇总 SQL 多一个右括号 | haversine 表达式括号计数错误 | 去掉多余括号；基线总结仍保留错误口径（UTC 日界、停留按点数、超速按点数） | 基线日汇总 0/6（按预期失败），参考解/alt 6/6 |
| 4 | 基线已实现车队隔离，回归为 3/3 通过 | 与竞标 §5「回归 2/3」基线预期不符 | 基线 `deps.ensure_fleet_access` 改为 no-op（只做角色鉴权）；参考解/alt/规避分支保留车队隔离 | 基线回归 2/3；参考解/alt/规避分支 3/3 |
| 5 | Playwright 的 `webServer` 在 Windows 下 60 秒超时 | 经 `npm.cmd` 启动 preview 在该环境不稳定 | 改为 `node node_modules/vite/bin/vite.js preview --port 4173 --strictPort --host 127.0.0.1` | 可见 E2E 1 passed |
| 6 | 判分器带开发用 `GPSKIT_VERIFY_DEV_FAST` 开关（可跳过 31M 规模库） | 调试残留 | 从所有分支删除该分支逻辑 | 只保留 `GPSKIT_SCALE_DSN`（先核对 31,283,100 行才复用） |
| 7 | 旧交付未读竞标、AC3 人工复核记录针对旧 commit | 旧人工复核记录 reviewedCommit=4a6ee9d（GridLens） | 本仓库不代签；`human-review.json` 需绑定新 commit 并说明旧记录不适用于新题包 | 见任务交接 `human-review.json` |
| 8 | 30 分钟抽稀期望里程手算错误（19.913 误） | 漏算 08:00:30–08:09:50 的 60 km/h 段 | 以夹具逐点累计重算：24.913333 km，同步修正 `verifier/support.py` 常量 | 参考解/alt 抽稀里程误差 ≈ 0（≤2%） |

## 2. 未改动/已确认

- 平台 TASK 原文与竞标原文无冲突：平台 description 是通用的 FastAPI + React 性能优化题，竞标给出了具体的车联网轨迹题目；本题同时满足平台 5 条 AC。
- 竞标把许可证概括为 MIT 与 BSD；实际 Playwright/TypeScript 为 Apache-2.0、psycopg 为 LGPL-3.0-or-later，`SOURCES.md` 按真实值列出。
- 本仓库提交与验收矩阵见 `EVIDENCE.md`；判分器未绑定 CSS 类名、内部函数名或索引名。
