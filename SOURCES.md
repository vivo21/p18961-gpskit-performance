# 来源与授权说明（SOURCES）

## 1. 数据来源（全部合成）

- 车辆（2000 辆）、司机（2000 名）、车队（north/south）、号牌、姓名、坐标、速度、轨迹点全部由 `gpskit/backend/scripts/seed_gps.py` 用**确定性公式**生成，固定 `SEED=20261227`，不使用随机数，不读取任何外部数据文件。
- 规模：10 辆热点车每 5 秒一个点 × 180 天 = 31,104,000 点；1,990 辆普通车每 2 天 12:00Z 一个点 = 179,100 点；合计 **31,283,100** 点。时间范围 2026-01-01T00:00:00Z 起 180 天。
- 号牌使用「沪A」+ 五位合成编号，司机姓名由固定字表拼接，坐标分布在 20°–22.5°N / 110°–114°E 的合成网格（热点车在网格点周围 0.01° 半径做圆周运动）。**不含任何真实车辆、真实司机、真实位置或生产数据。**
- 授权：上述合成数据与本题包内全部代码、文档、测试、补丁由交付方编写，授权买方用于 AI 模型训练、评测、改写与其他内部用途；不涉及任何第三方数据授权约束。

## 2. 开源依赖与许可证

运行与测试依赖均以原始 wheel / npm 包形式引用，未修改源码；许可证如下（以各自发行包内的 LICENSE 为准）：

| 组件 | 版本 | 许可证 | 用途 |
|---|---|---|---|
| FastAPI | 0.115.14 | MIT | 后端 Web 框架 |
| Uvicorn | 0.35.0 | BSD-3-Clause | ASGI 服务器 |
| SQLAlchemy | 2.0.41 | MIT | ORM / Core |
| Alembic | 1.16.5 | MIT | 数据库迁移 |
| Pydantic | 2.11.7 | MIT | 请求/响应模型 |
| psycopg（binary） | 3.2.9 | LGPL-3.0-or-later | PostgreSQL 驱动 |
| pytest | 8.4.1 | MIT | 测试运行器 |
| httpx | 0.28.1 | BSD-3-Clause | TestClient 依赖 |
| React / React DOM | 18.3.1 | MIT | 前端框架 |
| Vite | 5.4.14 | MIT | 构建与预览 |
| TypeScript | 5.7.2 | Apache-2.0 | 类型系统 |
| Vitest | 2.1.9 | MIT | 前端单测 |
| @playwright/test | 1.51.0 | Apache-2.0 | 浏览器端到端测试 |
| jsdom | 25.0.1 | MIT | Vitest DOM 环境 |
| @testing-library/react | 16.1.0 | MIT | 组件测试 |
| @vitejs/plugin-react | 4.3.4 | MIT | Vite React 插件 |
| PostgreSQL | 17.6 | PostgreSQL License | 数据库服务（本机共享实例，仅测试用） |

> 竞标文本把开源许可证概括为「MIT 与 BSD」；实际上 Playwright 与 TypeScript 为 Apache-2.0、psycopg 为 LGPL-3.0-or-later，此处按真实许可证逐一列出。全部依赖均允许商业使用与再分发，未修改其源码；分发时随附的 `wheelhouse/` 与 `node_modules` 安装产物保留各自元数据与许可证声明。

## 3. 代码与文档来源

- `gpskit/` 初始工程、`solution/`、`alt/`、`evasion/`、`verifier/`、`TASK.md`、`trajectory.md`、`EVIDENCE.md` 等均为本题原创，未复制任何客户的真实业务代码或第三方题包。
- 判分器只依赖公开的 HTTP 契约、表结构与 PostgreSQL 系统目录，不导入被测实现的查询函数；期望值为字面常量或独立 Python oracle。

## 4. 合规声明

- 仓库中不含任何真实生产数据、有效凭证、个人隐私或无权对外交付的第三方内容。
- 数据库口令、API 密钥均不写入仓库；`gpskit/backend/app/config.py` 中的 `gps-admin-local` 等为本地演示用合成密钥，可在 `GPSKIT_API_KEYS` 中覆盖，不对应任何真实服务。
- 全部依赖锁定版本（`requirements.txt` + `wheelhouse/`、`package.json` + `package-lock.json`），可离线复现。
