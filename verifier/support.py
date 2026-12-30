"""判分器共享支持：数据库准备、字面夹具、独立 oracle、EXPLAIN 解析与量测工具。

判分器只依赖 TASK.md 公布的 HTTP 契约与表结构，不导入被测实现的查询/服务函数
（仅通过公开入口 app.main:app 发请求），因此不同正确实现可以用同一套断言。
"""
from __future__ import annotations

import math
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterator
from zoneinfo import ZoneInfo

import httpx
import psycopg

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "gpskit" / "backend"
TZ = "Asia/Shanghai"
MAX_GAP_SECONDS = 900
STOP_KMH = 3.0
OVERSPEED_KMH = 80.0
EARTH_RADIUS_KM = 6371.0088
KM_PER_DEGREE_AT_EQUATOR = EARTH_RADIUS_KM * math.pi / 180.0

ADMIN_KEY = "verify-admin"
VIEWER_KEY = "verify-viewer"
NORTH_KEY = "verify-north"
SOUTH_KEY = "verify-south"
API_KEYS_JSON = (
    '{"verify-admin":{"role":"admin","fleet":"*"},'
    '"verify-viewer":{"role":"viewer","fleet":"*"},'
    '"verify-north":{"role":"operator","fleet":"north"},'
    '"verify-south":{"role":"operator","fleet":"south"}}'
)

DEEP_PAGE_BUDGET_SECONDS = 0.30
EXPORT_MEMORY_BUDGET_BYTES = 40 * 1024 * 1024
BUFFER_BUDGET_PAGES = 4000

FIXTURE_VEHICLES = {
    1: ("沪A10001", "王伟", "north", "电动重卡"),
    2: ("沪A10002", "李芳", "north", "电动轻卡"),
    3: ("沪A10003", "张娜", "south", "混动轻卡"),
    4: ("沪A10004", "刘敏", "south", "电动重卡"),
    5: ("沪A10005", "陈静", "north", "电动轻卡"),
    6: ("沪A10006", "杨强", "south", "混动轻卡"),
    7: ("沪A10007", "黄磊", "north", "电动重卡"),
    8: ("沪A10008", "赵洋", "south", "电动轻卡"),
    9: ("沪A10009", "周艳", "north", "混动轻卡"),
}


def pg_url(url: str) -> str:
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


def admin_dsn() -> str:
    return os.environ.get("GPSKIT_ADMIN_DSN", "postgresql://postgres@127.0.0.1:5433/postgres")


def create_database(name: str) -> None:
    with psycopg.connect(admin_dsn(), autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
            cur.execute(f'CREATE DATABASE "{name}"')


def drop_database(name: str) -> None:
    try:
        with psycopg.connect(admin_dsn(), autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
    except Exception:  # noqa: BLE001
        pass


def _sub_env(dsn: str) -> dict[str, str]:
    env = dict(os.environ)
    env["GPSKIT_DATABASE_URL"] = dsn
    env["PYTHONIOENCODING"] = "utf-8"
    env.setdefault("PYTHONUTF8", "1")
    return env


def run_migrations(dsn: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "alembic.ini", "upgrade", "head"],
        cwd=str(BACKEND_DIR),
        env=_sub_env(dsn),
        capture_output=True,
        text=True,
        timeout=600,
    )


def run_seed(dsn: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "scripts/seed_gps.py"],
        cwd=str(BACKEND_DIR),
        env=_sub_env(dsn),
        capture_output=True,
        text=True,
        timeout=3600,
    )


def run_maintenance(dsn: str, start: str, end: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "scripts/maintain_partitions.py", "--start", start, "--end", end],
        cwd=str(BACKEND_DIR),
        env=_sub_env(dsn),
        capture_output=True,
        text=True,
        timeout=300,
    )


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_http_ready(proc: subprocess.Popen, base_url: str, log_path: Path, timeout: float = 120.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(
                f"uvicorn 提前退出（exit {proc.returncode}）：\n"
                + log_path.read_text(encoding="utf-8", errors="replace")[-4000:]
            )
        try:
            response = httpx.get(base_url + "/api/health", timeout=2.0)
            if response.status_code == 200:
                return
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.2)
    raise RuntimeError(
        f"uvicorn 在 {timeout:.0f}s 内未就绪：\n"
        + log_path.read_text(encoding="utf-8", errors="replace")[-4000:]
    )


def start_uvicorn(dsn: str) -> dict:
    """用公开入口 `app.main:app` 与公开环境变量 `GPSKIT_DATABASE_URL` 启动独立 uvicorn 子进程。"""
    port = free_port()
    base_url = f"http://127.0.0.1:{port}"
    log_dir = Path(tempfile.mkdtemp(prefix="gpskit-uvicorn-"))
    log_path = log_dir / "server.log"
    env = _sub_env(dsn)
    with log_path.open("wb") as handle:
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--log-level",
                "warning",
            ],
            cwd=str(BACKEND_DIR),
            env=env,
            stdout=handle,
            stderr=subprocess.STDOUT,
        )
    try:
        _wait_http_ready(proc, base_url, log_path)
    except Exception:
        stop_uvicorn({"proc": proc, "log_dir": log_dir})
        raise
    return {"proc": proc, "base_url": base_url, "log_path": log_path, "log_dir": log_dir}


def stop_uvicorn(server: dict) -> None:
    proc = server.get("proc")
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
        except Exception:  # noqa: BLE001
            pass
    if proc is not None:
        try:
            proc.wait(timeout=15)
        except Exception:  # noqa: BLE001
            try:
                proc.kill()
                proc.wait(timeout=5)
            except Exception:  # noqa: BLE001
                pass
    log_dir = server.get("log_dir")
    if log_dir is not None:
        shutil.rmtree(log_dir, ignore_errors=True)


@contextmanager
def isolated_client(dsn: str) -> Iterator[httpx.Client]:
    """为一次“只读请求的表扫描统计”启动全新 uvicorn 进程；退出时结束进程以刷新其表统计。

    这样 before 快照不会包含其它连接池里的历史计数，measured 请求的计数也不会遗留到之后：
    新进程连接池无历史挂起统计；请求结束后进程退出，PostgreSQL 后端关闭连接时刷新统计。
    """
    server = start_uvicorn(dsn)
    try:
        with httpx.Client(base_url=server["base_url"], timeout=httpx.Timeout(120.0, connect=10.0)) as client:
            yield client
    finally:
        stop_uvicorn(server)


def _normalize_sql(sql: str) -> str:
    return " ".join(sql.strip().split()).rstrip(";").strip()


# 连接建立时驱动/SQLAlchemy 方言可能发出的探活与元数据查询；与“列表查询数”无关，不计入。
_NON_BUSINESS_SQL_PREFIXES = (
    "SELECT 1",
    "SELECT PG_CATALOG.VERSION()",
    "SELECT CURRENT_SCHEMA()",
    "SELECT CURRENT_SCHEMAS(",
    "SELECT VERSION()",
    "SELECT PG_BACKEND_PID()",
)


def _is_counted_sql(sql: str) -> bool:
    """业务 SQL 判定：SELECT/WITH 语句，排除连接探活与驱动初始化（如 SELECT 1）。"""
    normalized = _normalize_sql(sql)
    if not normalized:
        return False
    upper = normalized.upper()
    first = upper.split(None, 1)[0]
    if first not in {"SELECT", "WITH"}:
        return False
    return not upper.startswith(_NON_BUSINESS_SQL_PREFIXES)


def _split_sql_statements(sql: str) -> list[str]:
    """简单语句分割（用于 simple query 协议的多语句）；只保留非空段。"""
    return [part for part in sql.split(";") if part.strip()]


def _cstr(payload: bytes, start: int) -> tuple[str, int]:
    end = payload.find(b"\x00", start)
    if end < 0:
        return payload[start:].decode("utf-8", "replace"), len(payload)
    return payload[start:end].decode("utf-8", "replace"), end + 1


def _lookup_pgpass(host: str, port: int, dbname: str, user: str) -> str | None:
    candidates: list[Path] = []
    if os.environ.get("PGPASSFILE"):
        candidates.append(Path(os.environ["PGPASSFILE"]))
    if os.name == "nt" and os.environ.get("APPDATA"):
        candidates.append(Path(os.environ["APPDATA"]) / "postgresql" / "pgpass.conf")
    home = Path.home()
    candidates.append(home / ".pgpass")
    candidates.append(home / "AppData" / "Roaming" / "postgresql" / "pgpass.conf")
    for path in candidates:
        try:
            if not path.is_file():
                continue
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                fields = line.split(":")
                if len(fields) < 5:
                    continue
                h, p, db, u = fields[0], fields[1], fields[2], fields[3]
                pw = ":".join(fields[4:])
                if all(pat == "*" or pat == val for pat, val in zip((h, p, db, u), (host, str(port), dbname, user))):
                    return pw
        except Exception:  # noqa: BLE001
            continue
    return None


class _ProxyConnState:
    __slots__ = ("startup_done", "statements", "portals")

    def __init__(self) -> None:
        self.startup_done = False
        self.statements: dict[str, str] = {}
        self.portals: dict[str, str] = {}


class PgStatementProxy:
    """本地 PostgreSQL 协议代理：透明转发，同时按请求统计前端协议里执行过的 SQL 语句。

    只解析客户端→服务器的 PostgreSQL v3 消息：
      - 'Q'（simple query）：按 ';' 分段计每条业务 SQL；
      - 'P'（Parse）记住语句名→SQL 文本；'B'（Bind）记住 portal→语句名；
        'E'（Execute）每执行一次计一条对应 SQL（覆盖扩展协议与预备语句复用）。
    连接建立、认证、事务控制（BEGIN/COMMIT/ROLLBACK 等）与探活/驱动初始化查询不计入。
    """

    def __init__(self, upstream_host: str = "127.0.0.1", upstream_port: int = 5433) -> None:
        self._upstream = (upstream_host, int(upstream_port))
        self._lock = threading.Lock()
        self._queries: list[str] = []
        self._conns: set[tuple[socket.socket, socket.socket]] = set()
        self._closed = False
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(64)
        self._sock.settimeout(0.2)
        self.port = int(self._sock.getsockname()[1])
        self._accept_thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._accept_thread.start()

    @classmethod
    def for_dsn(cls, dsn: str) -> "PgStatementProxy":
        url = dsn.replace("postgresql+psycopg://", "postgresql://", 1)
        parts = urllib.parse.urlsplit(url)
        host = parts.hostname or "127.0.0.1"
        port = parts.port or 5432
        return cls(host, port)

    def dsn_for_app(self, dsn: str) -> str:
        """把 DSN 的主机/端口指向本代理（保留库名、用户、参数；必要时补 pgpass 密码与 sslmode）。"""
        uses_psycopg = dsn.startswith("postgresql+psycopg://")
        url = dsn.replace("postgresql+psycopg://", "postgresql://", 1)
        parts = urllib.parse.urlsplit(url)
        userinfo = ""
        if parts.username is not None:
            userinfo = urllib.parse.quote(parts.username, safe="")
            if parts.password is not None:
                userinfo += ":" + urllib.parse.quote(parts.password, safe="")
            userinfo += "@"
        netloc = f"{userinfo}127.0.0.1:{self.port}"
        params = [p for p in parts.query.split("&") if p]
        if not any(p.lower().startswith("sslmode=") for p in params):
            params.append("sslmode=disable")
        if not os.environ.get("PGPASSWORD") and not any(p.lower().startswith("password=") for p in params):
            real_host = parts.hostname or "127.0.0.1"
            real_port = parts.port or 5432
            pw = _lookup_pgpass(real_host, real_port, parts.path.lstrip("/"), parts.username or "")
            if pw:
                params.append("password=" + urllib.parse.quote(pw, safe=""))
        scheme = "postgresql+psycopg" if uses_psycopg else "postgresql"
        return urllib.parse.urlunsplit((scheme, netloc, parts.path, "&".join(params), parts.fragment))

    def reset(self) -> None:
        with self._lock:
            self._queries.clear()

    def all_queries(self) -> list[str]:
        with self._lock:
            return list(self._queries)

    def business_queries(self) -> list[str]:
        return [q for q in self.all_queries() if _is_counted_sql(q)]

    def business_count(self) -> int:
        return len(self.business_queries())

    def _record(self, sql: str) -> None:
        with self._lock:
            self._queries.append(sql)

    def _accept_loop(self) -> None:
        while not self._closed:
            try:
                client, _addr = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                upstream = socket.create_connection(self._upstream, timeout=10)
            except Exception:  # noqa: BLE001
                try:
                    client.close()
                except Exception:  # noqa: BLE001
                    pass
                continue
            client.settimeout(None)
            upstream.settimeout(None)
            pair = (client, upstream)
            with self._lock:
                self._conns.add(pair)
            threading.Thread(target=self._handle, args=(pair,), daemon=True).start()

    def _handle(self, pair: tuple[socket.socket, socket.socket]) -> None:
        client, upstream = pair
        state = _ProxyConnState()

        def server_to_client() -> None:
            try:
                while True:
                    data = upstream.recv(65536)
                    if not data:
                        break
                    client.sendall(data)
            except Exception:  # noqa: BLE001
                pass
            finally:
                try:
                    client.shutdown(socket.SHUT_WR)
                except Exception:  # noqa: BLE001
                    pass

        pump = threading.Thread(target=server_to_client, daemon=True)
        pump.start()
        buf = bytearray()
        try:
            while True:
                data = client.recv(65536)
                if not data:
                    break
                upstream.sendall(data)
                buf.extend(data)
                self._consume(buf, state)
        except Exception:  # noqa: BLE001
            pass
        finally:
            try:
                upstream.shutdown(socket.SHUT_WR)
            except Exception:  # noqa: BLE001
                pass
            pump.join(timeout=5)
            for sock in (client, upstream):
                try:
                    sock.close()
                except Exception:  # noqa: BLE001
                    pass
            with self._lock:
                self._conns.discard(pair)

    def _consume(self, buf: bytearray, state: _ProxyConnState) -> None:
        while buf:
            if not state.startup_done:
                if len(buf) < 8:
                    return
                length = int.from_bytes(buf[0:4], "big")
                code = int.from_bytes(buf[4:8], "big")
                if code in (80877103, 80877104):  # SSLRequest / GSSENCRequest
                    del buf[:8]
                    continue
                if length < 8 or length > 1_000_000:
                    del buf[:1]
                    continue
                if len(buf) < length:
                    return
                del buf[:length]
                if code == 196608:  # StartupMessage v3.0
                    state.startup_done = True
                continue
            if len(buf) < 5:
                return
            mtype = buf[0]
            length = int.from_bytes(buf[1:5], "big")
            if length < 4 or length > 100_000_000:
                del buf[:1]
                continue
            total = 1 + length
            if len(buf) < total:
                return
            payload = bytes(buf[5:total])
            del buf[:total]
            if mtype == ord("Q"):
                text = payload[:-1].decode("utf-8", "replace") if payload.endswith(b"\x00") else payload.decode("utf-8", "replace")
                for part in _split_sql_statements(text):
                    self._record(part)
            elif mtype == ord("P"):
                name, pos = _cstr(payload, 0)
                query, _pos = _cstr(payload, pos)
                state.statements[name] = query
            elif mtype == ord("B"):
                portal, pos = _cstr(payload, 0)
                stmt, _pos = _cstr(payload, pos)
                state.portals[portal] = stmt
            elif mtype == ord("E"):
                portal, _pos = _cstr(payload, 0)
                stmt = state.portals.get(portal, "")
                query = state.statements.get(stmt)
                if query is None:
                    query = state.statements.get("")
                if query is not None:
                    self._record(query)
            elif mtype == ord("C"):
                kind = payload[0:1]
                name, _pos = _cstr(payload, 1)
                if kind == b"S":
                    state.statements.pop(name, None)
                elif kind == b"P":
                    state.portals.pop(name, None)

    def close(self) -> None:
        self._closed = True
        try:
            self._sock.close()
        except Exception:  # noqa: BLE001
            pass
        with self._lock:
            conns = list(self._conns)
        for client, upstream in conns:
            for sock in (client, upstream):
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except Exception:  # noqa: BLE001
                    pass
                try:
                    sock.close()
                except Exception:  # noqa: BLE001
                    pass
        self._accept_thread.join(timeout=2)


@contextmanager
def proxied_client(dsn: str) -> Iterator[tuple[httpx.Client, PgStatementProxy]]:
    """启动“被测应用 → 本地计数代理 → PostgreSQL”的独立 uvicorn 进程，返回 (HTTP 客户端, 代理)。

    请求前后可用 proxy.reset()/proxy.business_queries() 统计一次请求实际执行的业务 SQL 条数。
    """
    proxy = PgStatementProxy.for_dsn(dsn)
    server: dict | None = None
    try:
        server = start_uvicorn(proxy.dsn_for_app(dsn))
        with httpx.Client(base_url=server["base_url"], timeout=httpx.Timeout(120.0, connect=10.0)) as client:
            yield client, proxy
    finally:
        if server is not None:
            stop_uvicorn(server)
        proxy.close()


def _integrate(
    vehicle_id: int,
    first_id: int,
    start: datetime,
    count: int,
    interval_seconds: int,
    speed_fn: Callable[[int], float],
    start_lon: float,
) -> list[tuple]:
    rows = []
    lon = start_lon
    for i in range(count):
        offset = i * interval_seconds
        speed = float(speed_fn(offset))
        if i > 0:
            lon += speed * interval_seconds / 3600.0 / KM_PER_DEGREE_AT_EQUATOR
        rows.append(
            (
                first_id + i,
                vehicle_id,
                start + timedelta(seconds=offset),
                0.0,
                lon,
                speed,
                90.0,
                None,
            )
        )
    return rows


def _speed_v1(offset: int) -> float:
    if offset == 0:
        return 50.0
    if 600 <= offset <= 900:
        return 0.0
    if offset == 1330:
        return 88.8
    return 60.0


def _speed_v2_main(offset: int) -> float:
    if offset <= 290:
        return 60.0
    if offset <= 420:
        return 0.0
    if offset <= 590:
        return 90.0
    if offset <= 720:
        return 0.0
    if offset <= 890:
        return 70.0
    if offset <= 1020:
        return 0.0
    if offset <= 1370:
        return 90.0
    return 60.0


def _speed_v2_day3(offset: int) -> float:
    if offset <= 50:
        return 90.0
    if offset <= 110:
        return 60.0
    if offset <= 170:
        return 0.0
    if offset <= 230:
        return 85.0
    return 60.0


@dataclass(frozen=True)
class FixtureSpec:
    track_start: datetime = datetime(2026, 3, 5, 8, 0, 0, tzinfo=timezone.utc)
    track_end: datetime = datetime(2026, 3, 5, 8, 30, 0, tzinfo=timezone.utc)
    summary_start: datetime = datetime(2026, 3, 5, 15, 40, 0, tzinfo=timezone.utc)
    summary_day3_start: datetime = datetime(2026, 3, 7, 2, 0, 0, tzinfo=timezone.utc)
    cross_month_start: datetime = datetime(2025, 12, 31, 23, 50, 0, tzinfo=timezone.utc)


SPEC = FixtureSpec()

# 字面期望值（由夹具速度时间线手算，与实现无关）
TRACK_FULL_POINTS = 181
TRACK_DOWNSAMPLED_POINTS = 32
TRACK_FULL_KM = 24.913333333333334
TRACK_ZERO_SPEED_OFFSETS = [600, 660, 720, 780, 840]
TRACK_MAX_SPEED_OFFSET = 1330
SUMMARY_LITERAL = {
    date(2026, 3, 5): {"distance_km": 16.88888888888889, "stop_seconds": 360, "overspeed_count": 2, "point_count": 120, "max_speed_kmh": 90.0},
    date(2026, 3, 6): {"distance_km": 6.416666666666667, "stop_seconds": 0, "overspeed_count": 0, "point_count": 31, "max_speed_kmh": 90.0},
    date(2026, 3, 7): {"distance_km": 4.833333333333333, "stop_seconds": 50, "overspeed_count": 2, "point_count": 31, "max_speed_kmh": 90.0},
}


def insert_fixture(dsn: str) -> dict:
    """插入与实现无关的字面夹具（车辆 1-9）。"""
    now = datetime.now(timezone.utc)
    with psycopg.connect(pg_url(dsn)) as conn:
        with conn.cursor() as cur:
            for vid, (plate, driver, fleet, model) in FIXTURE_VEHICLES.items():
                cur.execute(
                    "INSERT INTO vehicles (id, plate_no, driver_name, driver_phone, fleet, model, created_at) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                    (vid, plate, driver, None, fleet, model, datetime(2026, 1, 1, tzinfo=timezone.utc)),
                )
                cur.execute(
                    "INSERT INTO drivers (id, name, license_no, phone, vehicle_id) VALUES (%s, %s, %s, %s, %s)",
                    (vid, driver, f"L{vid:08d}", None, vid),
                )

            points: list[tuple] = []
            # 车辆 1：2026-03-05 08:00:00Z..08:30:00Z，每 10 秒 181 点；含 5 分钟停留、最高速 88.8
            points += _integrate(1, 1_000_000, SPEC.track_start, 181, 10, _speed_v1, 121.0)
            # 车辆 2：跨本地零点（16:00Z = 次日 00:00 +08:00）的 151 点 + 3 月 7 日的 31 点
            v2_main = _integrate(2, 2_000_000, SPEC.summary_start, 151, 10, _speed_v2_main, 122.0)
            points += v2_main
            points += _integrate(2, 2_100_000, SPEC.summary_day3_start, 31, 10, _speed_v2_day3, v2_main[-1][4] + 0.01)
            # 车辆 3：相对当前时间的 3 个点（25 小时前 / 23 小时前 / 2 小时前）
            points += [
                (3_000_000, 3, now - timedelta(hours=25), 0.0, 124.0, 0.0, None, None),
                (3_000_001, 3, now - timedelta(hours=23), 0.0, 124.01, 10.0, None, None),
                (3_000_002, 3, now - timedelta(hours=2), 0.0, 124.02, 20.0, None, None),
            ]
            # 车辆 4：用于权限与最新位置测试
            points.append((4_000_000, 4, datetime(2026, 3, 6, 3, 0, tzinfo=timezone.utc), 0.0, 125.0, 30.0, None, None))
            # 车辆 6：很久以前的位置（应显示离线）
            points.append((6_000_000, 6, datetime(2025, 12, 1, 0, 0, tzinfo=timezone.utc), 0.0, 126.0, 0.0, None, None))
            # 车辆 8：跨月（2025-12-31 23:50Z .. 2026-01-01 00:15Z），151 点
            points += _integrate(8, 8_000_000, SPEC.cross_month_start, 151, 10, lambda _off: 50.0, 123.0)
            # 车辆 9：增量重算专用（3 月 5 日 31 点）
            points += _integrate(9, 9_000_000, datetime(2026, 3, 5, 0, 0, tzinfo=timezone.utc), 31, 10, lambda _off: 60.0, 127.0)

            cur.executemany(
                "INSERT INTO trajectory_points (id, vehicle_id, ts, lat, lon, speed_kmh, heading, mileage_km) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                points,
            )
            cur.execute(
                """
                INSERT INTO vehicle_latest_positions (vehicle_id, ts, lat, lon, speed_kmh, updated_at)
                SELECT DISTINCT ON (vehicle_id) vehicle_id, ts, lat, lon, speed_kmh, now()
                FROM trajectory_points
                ORDER BY vehicle_id, ts DESC, id DESC
                ON CONFLICT (vehicle_id) DO UPDATE SET
                    ts = EXCLUDED.ts, lat = EXCLUDED.lat, lon = EXCLUDED.lon,
                    speed_kmh = EXCLUDED.speed_kmh, updated_at = now()
                """
            )
        conn.commit()
    return {"points": len(points), "now": now.isoformat()}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return EARTH_RADIUS_KM * 2 * math.asin(min(1.0, math.sqrt(a)))


def local_date(value: datetime) -> date:
    return value.astimezone(ZoneInfo(TZ)).date()


def fetch_points(dsn: str, vehicle_id: int) -> list[dict]:
    with psycopg.connect(pg_url(dsn)) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, ts, lat, lon, speed_kmh FROM trajectory_points "
                "WHERE vehicle_id = %s ORDER BY ts, id",
                (vehicle_id,),
            )
            rows = cur.fetchall()
    return [
        {"id": r[0], "ts": r[1], "lat": r[2], "lon": r[3], "speed_kmh": r[4]}
        for r in rows
    ]


def expected_daily_stats(dsn: str, vehicle_id: int, dates: list[date]) -> dict[date, dict]:
    """按 TASK 公布的规则独立计算日汇总（Python oracle，与实现 SQL 无关）。"""
    out: dict[date, dict] = {
        d: {
            "distance_km": 0.0,
            "stop_seconds": 0,
            "overspeed_count": 0,
            "point_count": 0,
            "max_speed_kmh": None,
        }
        for d in dates
    }
    points = fetch_points(dsn, vehicle_id)
    prev = None
    for point in points:
        day = local_date(point["ts"])
        speed = point["speed_kmh"]
        if day in out:
            out[day]["point_count"] += 1
            best = out[day]["max_speed_kmh"]
            out[day]["max_speed_kmh"] = speed if best is None else max(best, speed)
        episode_start = speed > OVERSPEED_KMH and (
            prev is None
            or prev["speed_kmh"] <= OVERSPEED_KMH
            or (point["ts"] - prev["ts"]).total_seconds() > MAX_GAP_SECONDS
        )
        if episode_start and day in out:
            out[day]["overspeed_count"] += 1
        if prev is not None:
            gap = (point["ts"] - prev["ts"]).total_seconds()
            if gap <= MAX_GAP_SECONDS:
                prev_day = local_date(prev["ts"])
                if prev_day in out:
                    out[prev_day]["distance_km"] += haversine_km(
                        prev["lat"], prev["lon"], point["lat"], point["lon"]
                    )
                    if prev["speed_kmh"] < STOP_KMH and speed < STOP_KMH:
                        out[prev_day]["stop_seconds"] += int(round(gap))
        prev = point
    return out


def db_daily_rows(dsn: str, vehicle_id: int, start: date, end: date) -> dict[date, dict]:
    with psycopg.connect(pg_url(dsn)) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT stat_date, distance_km, stop_seconds, overspeed_count, point_count, max_speed_kmh, updated_at "
                "FROM daily_vehicle_stats WHERE vehicle_id = %s AND stat_date BETWEEN %s AND %s ORDER BY stat_date",
                (vehicle_id, start, end),
            )
            rows = cur.fetchall()
    return {
        r[0]: {
            "distance_km": float(r[1]),
            "stop_seconds": int(r[2]),
            "overspeed_count": int(r[3]),
            "point_count": int(r[4]),
            "max_speed_kmh": None if r[5] is None else float(r[5]),
            "updated_at": r[6],
        }
        for r in rows
    }


def scan_counts(dsn: str) -> dict[str, tuple[int, int]]:
    """PostgreSQL 表级扫描计数（seq_scan + idx_scan），与 ORM/驱动/语句形状无关。"""
    with psycopg.connect(pg_url(dsn), autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT relname, COALESCE(seq_scan, 0), COALESCE(idx_scan, 0) "
                "FROM pg_stat_user_tables"
            )
            rows = cur.fetchall()
    return {str(r[0]): (int(r[1]), int(r[2])) for r in rows}


def wait_for_client_idle(dsn: str, timeout: float = 5.0) -> bool:
    """等待被测应用结束请求事务（连接回到 idle），让统计计数刷新到共享内存。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with psycopg.connect(pg_url(dsn), autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
                    "AND pid <> pg_backend_pid() AND backend_type = 'client backend' "
                    "AND state IN ('active', 'idle in transaction', 'idle in transaction (aborted)')"
                )
                active = int(cur.fetchone()[0])
        if active == 0:
            return True
        time.sleep(0.05)
    return False


def settled_scan_counts(dsn: str, min_wait: float = 1.3, max_wait: float = 6.0) -> dict[str, tuple[int, int]]:
    """等后台连接把挂起的表统计刷到共享内存后再读，读数在两次采样一致时视为稳定。

    PostgreSQL 对 SELECT-only 事务的统计刷新由后台周期（约 1 秒）触发，因此：
    进入测量前先等一个刷新周期，避免上一用例的延迟刷新污染 before；请求结束后同样等
    刷新并把统计落定，避免把 before 之后才出现的旧计数算进本次请求。
    """
    time.sleep(min_wait)
    previous = scan_counts(dsn)
    deadline = time.monotonic() + max_wait
    while time.monotonic() < deadline:
        time.sleep(0.4)
        current = scan_counts(dsn)
        if current == previous:
            return current
        previous = current
    return previous


class ScanMeasure:
    """用 pg_stat_user_tables 的 seq_scan+idx_scan 增量度量一次 HTTP 请求的表访问。

    不依赖被测应用使用 SQLAlchemy 事件、特定驱动或特定语句形状：只要它真的去读某张表
    （或其任一分区），PostgreSQL 统计就会增长；不读则不增长。
    """

    def __init__(self, dsn: str) -> None:
        self.dsn = dsn
        self.before: dict[str, tuple[int, int]] = {}
        self.after: dict[str, tuple[int, int]] = {}

    def __enter__(self) -> "ScanMeasure":
        wait_for_client_idle(self.dsn)
        self.before = settled_scan_counts(self.dsn)
        return self

    def __exit__(self, _exc_type, _exc, _tb) -> bool:
        wait_for_client_idle(self.dsn)
        self.after = settled_scan_counts(self.dsn)
        return False

    def delta(self, relname: str) -> int:
        seq0, idx0 = self.before.get(relname, (0, 0))
        seq1, idx1 = self.after.get(relname, (0, 0))
        return max(0, seq1 - seq0) + max(0, idx1 - idx0)

    def total(self, relnames: Any) -> int:
        names = {str(name) for name in relnames}
        return sum(self.delta(name) for name in names)


def auth_headers(key: str = ADMIN_KEY) -> dict[str, str]:
    return {"X-API-Key": key}


def explain_json(dsn: str, sql: str, params: tuple | None = None) -> list:
    with psycopg.connect(pg_url(dsn)) as conn:
        with conn.cursor() as cur:
            cur.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql, params)
            return cur.fetchone()[0]


def walk_plan(node: dict, out: list[dict]) -> list[dict]:
    out.append(node)
    for child in node.get("Plans", []):
        walk_plan(child, out)
    return out


def plan_nodes(explain: list) -> list[dict]:
    out: list[dict] = []
    walk_plan(explain[0]["Plan"], out)
    return out


def plan_buffers(explain: list) -> int:
    top = explain[0]["Plan"]
    return int(top.get("Shared Hit Blocks", 0)) + int(top.get("Shared Read Blocks", 0))


_TRAJECTORY_TREE = """
    WITH RECURSIVE tree(oid) AS (
        SELECT c.oid FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public' AND c.relname = 'trajectory_points'
        UNION ALL
        SELECT i.inhrelid FROM pg_inherits i JOIN tree t ON i.inhparent = t.oid
    )
"""


def trajectory_relations(dsn: str) -> set[str]:
    """trajectory_points 及其全部后代分区的表名（递归 pg_inherits，不按命名约定匹配）。"""
    with psycopg.connect(pg_url(dsn)) as conn:
        with conn.cursor() as cur:
            cur.execute(
                _TRAJECTORY_TREE + "SELECT c.relname FROM tree t JOIN pg_class c ON c.oid = t.oid"
            )
            rows = cur.fetchall()
    return {str(r[0]) for r in rows}


def get_index_defs(dsn: str) -> list[dict]:
    """收集 trajectory_points 及其全部后代分区上的索引（按 indrelid 递归关联，不按索引/表名前缀猜测）。"""
    with psycopg.connect(pg_url(dsn)) as conn:
        with conn.cursor() as cur:
            cur.execute(
                _TRAJECTORY_TREE
                + """
                SELECT i.relname, am.amname, pg_get_indexdef(i.oid), x.indisvalid, c.relname, c.relkind
                FROM pg_index x
                JOIN pg_class i ON i.oid = x.indexrelid
                JOIN pg_class c ON c.oid = x.indrelid
                JOIN pg_am am ON am.oid = i.relam
                JOIN tree t ON t.oid = c.oid
                ORDER BY c.relname, i.relname
                """
            )
            rows = cur.fetchall()
    return [
        {
            "name": r[0],
            "method": r[1],
            "definition": r[2],
            "valid": bool(r[3]),
            "table": r[4],
            "table_kind": r[5],
        }
        for r in rows
    ]


def partition_info(dsn: str) -> dict:
    """递归读取 trajectory_points 的所有后代分区（含叶子标记与边界）。"""
    with psycopg.connect(pg_url(dsn)) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT c.relkind, pg_get_partkeydef(c.oid) FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'public' AND c.relname = 'trajectory_points'"
            )
            row = cur.fetchone()
            if row is None:
                return {"exists": False, "partitioned": False, "children": [], "leaves": []}
            relkind, partkey = row
            cur.execute(
                _TRAJECTORY_TREE
                + """
                SELECT c.relname, pg_get_expr(c.relpartbound, c.oid), c.relkind
                FROM tree t JOIN pg_class c ON c.oid = t.oid
                WHERE c.relname <> 'trajectory_points'
                ORDER BY c.relname
                """
            )
            children = cur.fetchall()
    rows = [{"name": r[0], "bound": r[1], "relkind": r[2]} for r in children]
    return {
        "exists": True,
        "relkind": relkind,
        "partitioned": relkind == "p",
        "partkey": partkey,
        "children": rows,
        "leaves": [r for r in rows if r["relkind"] == "r"],
    }


def partitions_covering(info: dict, start: datetime, end: datetime) -> set[str]:
    """返回边界与 [start, end) 相交的叶子分区名（按分区边界动态判定，不依赖命名）。"""
    names: set[str] = set()
    for child in info.get("leaves", []):
        parsed = parse_bound(child.get("bound") or "")
        if parsed is None:
            continue
        lower, upper = parsed
        if lower < end and upper > start:
            names.add(child["name"])
    return names


_COMPOSITE_INDEX_RE = re.compile(r"\(vehicle_id,\s*ts")


def is_vehicle_time_composite(entry: dict) -> bool:
    return (
        entry.get("valid") is True
        and entry.get("method") == "btree"
        and bool(_COMPOSITE_INDEX_RE.search(entry.get("definition") or ""))
    )


_BOUND_RE = re.compile(r"FOR VALUES FROM \('([^']+)'\) TO \('([^']+)'\)")


def parse_bound(bound: str) -> tuple[datetime, datetime] | None:
    match = _BOUND_RE.search(bound or "")
    if not match:
        return None
    lower = datetime.fromisoformat(match.group(1)).astimezone(timezone.utc)
    upper = datetime.fromisoformat(match.group(2)).astimezone(timezone.utc)
    return lower, upper


def month_first(year: int, month: int) -> datetime:
    return datetime(year, month, 1, tzinfo=timezone.utc)


def next_month_first(year: int, month: int) -> datetime:
    if month == 12:
        return datetime(year + 1, 1, 1, tzinfo=timezone.utc)
    return datetime(year, month + 1, 1, tzinfo=timezone.utc)


def iso_z(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def wait_elapsed(fn: Callable[[], Any]) -> tuple[Any, float]:
    started = time.perf_counter()
    result = fn()
    return result, time.perf_counter() - started
