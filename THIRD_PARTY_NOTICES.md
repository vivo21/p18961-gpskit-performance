# 第三方组件声明

本项目在运行与测试时依赖以下开源组件（未修改其源码）。它们分别受各自许可证约束，完整文本以安装包内 LICENSE 为准。

| 组件 | 版本 | 许可证 | 项目主页 |
|---|---|---|---|
| FastAPI | 0.115.14 | MIT | https://github.com/fastapi/fastapi |
| Uvicorn | 0.35.0 | BSD-3-Clause | https://github.com/encode/uvicorn |
| SQLAlchemy | 2.0.41 | MIT | https://github.com/sqlalchemy/sqlalchemy |
| Alembic | 1.16.5 | MIT | https://github.com/sqlalchemy/alembic |
| Pydantic | 2.11.7 | MIT | https://github.com/pydantic/pydantic |
| pydantic-core | 2.x | MIT | https://github.com/pydantic/pydantic-core |
| psycopg / psycopg-binary | 3.2.9 | LGPL-3.0-or-later | https://github.com/psycopg/psycopg |
| pytest | 8.4.1 | MIT | https://github.com/pytest-dev/pytest |
| httpx | 0.28.1 | BSD-3-Clause | https://github.com/encode/httpx |
| Starlette | 0.46.x | BSD-3-Clause | https://github.com/encode/starlette |
| React / React DOM | 18.3.1 | MIT | https://github.com/facebook/react |
| Vite | 5.4.14 | MIT | https://github.com/vitejs/vite |
| TypeScript | 5.7.2 | Apache-2.0 | https://github.com/microsoft/TypeScript |
| Vitest | 2.1.9 | MIT | https://github.com/vitest-dev/vitest |
| @playwright/test | 1.51.0 | Apache-2.0 | https://github.com/microsoft/playwright |
| jsdom | 25.0.1 | MIT | https://github.com/jsdom/jsdom |
| @testing-library/react | 16.1.0 | MIT | https://github.com/testing-library/react-testing-library |
| @testing-library/jest-dom | 6.6.3 | MIT | https://github.com/testing-library/jest-dom |
| @vitejs/plugin-react | 4.3.4 | MIT | https://github.com/vitejs/vite-plugin-react |
| PostgreSQL | 17.6 | PostgreSQL License | https://www.postgresql.org/about/licence/ |

本仓库不包含上述组件的修改版本。`wheelhouse/` 是 pip 下载的原始发行包（仅用于离线安装）；前端依赖由 `package-lock.json` 锁定，由 npm 从公开 registry 安装。
