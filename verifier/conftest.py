"""pytest 夹具：准备“字面夹具库”和“3100 万行规模库”，并通过公开入口启动被测应用。

被测应用以独立 uvicorn 子进程启动（`python -m uvicorn app.main:app`），每个服务进程
只用公开环境变量 `GPSKIT_DATABASE_URL` 指向对应数据库；判分器进程不导入 `app.db`
等内部模块，也不依赖任何内部函数名。HTTP 客户端使用 httpx 向 127.0.0.1 上的真实
HTTP 服务发请求。仅“流式导出内存峰值”一例需要在判分器进程内测量 Python 堆峰值，
因此额外提供进程内 `fastapi.testclient.TestClient(app.main:app)` 夹具——它只使用
TASK 公布的 ASGI 入口 `app.main:app` 与公开环境变量 `GPSKIT_DATABASE_URL`。
"""
from __future__ import annotations

import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest

VERIFIER_DIR = Path(__file__).resolve().parent
REPO_ROOT = VERIFIER_DIR.parent
BACKEND_DIR = REPO_ROOT / "gpskit" / "backend"
for path in (str(VERIFIER_DIR), str(BACKEND_DIR)):
    if path not in sys.path:
        sys.path.insert(0, path)

import support  # noqa: E402

HTTP_TIMEOUT = httpx.Timeout(120.0, connect=10.0)


@dataclass
class Prepared:
    fixture_dsn: str
    scale_dsn: str
    created: list[str]
    scale_reused: bool


@dataclass
class AppServers:
    fixture_url: str
    scale_url: str
    servers: dict


def _to_sa_url(url: str) -> str:
    if url.startswith("postgresql+psycopg://"):
        return url
    return url.replace("postgresql://", "postgresql+psycopg://", 1)


def _check_seed(dsn: str) -> None:
    import psycopg

    with psycopg.connect(support.pg_url(dsn)) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM vehicles")
            vehicles = cur.fetchone()[0]
            cur.execute("SELECT count(*) FROM trajectory_points")
            points = cur.fetchone()[0]
    if vehicles != 2000 or points != 31_283_100:
        raise RuntimeError(
            f"GPSKIT_SCALE_DSN 不是完整的 3100 万行种子库：vehicles={vehicles}, points={points}"
        )


@pytest.fixture(scope="session")
def prepared():
    os.environ["GPSKIT_API_KEYS"] = support.API_KEYS_JSON
    os.environ["GPSKIT_TZ"] = support.TZ
    os.environ["GPSKIT_OFFLINE_AFTER_SECONDS"] = "300"
    os.environ["GPSKIT_STOP_SPEED_KMH"] = "3"
    os.environ["GPSKIT_OVERSPEED_KMH"] = "80"
    os.environ["GPSKIT_MAX_INTERVAL_SECONDS"] = "900"
    os.environ["GPSKIT_EXPORT_MAX_POINTS"] = "100000"
    os.environ["GPSKIT_MAX_WINDOW_DAYS"] = "7"
    os.environ["GPSKIT_DEFAULT_TRACK_HOURS"] = "24"

    pid = os.getpid()
    created: list[str] = []
    started = time.monotonic()

    fixture_name = f"gpskit_p18961_fix_{pid}"
    support.create_database(fixture_name)
    created.append(fixture_name)
    fixture_dsn = _to_sa_url(f"postgresql://postgres@127.0.0.1:5433/{fixture_name}")
    migrated = support.run_migrations(fixture_dsn)
    if migrated.returncode != 0:
        raise RuntimeError("fixture 库 alembic upgrade head 失败:\n" + migrated.stdout + migrated.stderr)
    fixture_info = support.insert_fixture(fixture_dsn)
    print(f"[setup] fixture db={fixture_name} points={fixture_info['points']} t={time.monotonic() - started:.1f}s", flush=True)

    reuse = os.environ.get("GPSKIT_SCALE_DSN")
    if reuse:
        scale_dsn = _to_sa_url(reuse)
        _check_seed(scale_dsn)
        scale_reused = True
        print(f"[setup] reuse scale db={reuse.split('@')[-1]}", flush=True)
    else:
        scale_name = f"gpskit_p18961_scale_{pid}"
        support.create_database(scale_name)
        created.append(scale_name)
        scale_dsn = _to_sa_url(f"postgresql://postgres@127.0.0.1:5433/{scale_name}")
        migrated = support.run_migrations(scale_dsn)
        if migrated.returncode != 0:
            raise RuntimeError("scale 库 alembic upgrade head 失败:\n" + migrated.stdout + migrated.stderr)
        seeded = support.run_seed(scale_dsn)
        if seeded.returncode != 0:
            raise RuntimeError("scale 库 seed_gps.py 失败:\n" + seeded.stdout[-2000:] + seeded.stderr[-4000:])
        print(seeded.stdout[-2000:], flush=True)
        _check_seed(scale_dsn)
        scale_reused = False
        print(f"[setup] scale db={scale_name} seeded t={time.monotonic() - started:.1f}s", flush=True)

    try:
        yield Prepared(fixture_dsn, scale_dsn, created, scale_reused)
    finally:
        for name in created:
            support.drop_database(name)


@pytest.fixture(scope="session")
def app_servers(prepared: Prepared):
    """启动两个独立 uvicorn 子进程：分别连接夹具库与规模库（只通过公开环境变量切库）。"""
    servers: dict[str, dict] = {}
    try:
        for name, dsn in (("fixture", prepared.fixture_dsn), ("scale", prepared.scale_dsn)):
            server = support.start_uvicorn(dsn)
            servers[name] = server
            print(
                f"[setup] uvicorn {name} -> {server['base_url']} (pid {server['proc'].pid})",
                flush=True,
            )
        yield AppServers(servers["fixture"]["base_url"], servers["scale"]["base_url"], servers)
    finally:
        for server in servers.values():
            support.stop_uvicorn(server)


@pytest.fixture(scope="session")
def fixture_dsn(prepared: Prepared) -> str:
    return prepared.fixture_dsn


@pytest.fixture(scope="session")
def scale_dsn(prepared: Prepared) -> str:
    return prepared.scale_dsn


@pytest.fixture(scope="session")
def client_fixture(app_servers: AppServers):
    with httpx.Client(base_url=app_servers.fixture_url, timeout=HTTP_TIMEOUT) as client:
        yield client


@pytest.fixture(scope="session")
def client_scale(app_servers: AppServers):
    with httpx.Client(base_url=app_servers.scale_url, timeout=HTTP_TIMEOUT) as client:
        yield client


@pytest.fixture(scope="session")
def inproc_scale_app(prepared: Prepared):
    """进程内 ASGI 入口（仅导出内存峰值一例使用）：只设置公开环境变量并导入 app.main:app。"""
    os.environ["GPSKIT_DATABASE_URL"] = prepared.scale_dsn
    from app.main import app as fastapi_app

    return fastapi_app
