"""判分器共享支持：数据库准备、字面夹具、独立 oracle、EXPLAIN 解析与量测工具。

判分器只依赖 TASK.md 公布的 HTTP 契约与表结构，不导入被测实现的查询/服务函数
（仅通过公开入口 app.main:app 发请求），因此不同正确实现可以用同一套断言。
"""
from __future__ import annotations

import math
import os
import re
import subprocess
import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterator
from zoneinfo import ZoneInfo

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


@contextmanager
def use_db(dsn: str) -> Iterator[None]:
    """把被测应用切换到指定数据库（重置 SQLAlchemy 引擎）。"""
    from app import db as app_db

    old = os.environ.get("GPSKIT_DATABASE_URL")
    os.environ["GPSKIT_DATABASE_URL"] = dsn
    app_db.reset_engine()
    try:
        yield
    finally:
        app_db.reset_engine()
        if old is None:
            os.environ.pop("GPSKIT_DATABASE_URL", None)
        else:
            os.environ["GPSKIT_DATABASE_URL"] = old


@contextmanager
def count_select_statements() -> Iterator[list[str]]:
    """统计一次请求期间被测应用发出的 SELECT/WITH 语句。"""
    from app import db as app_db
    from sqlalchemy import event

    engine = app_db.get_engine()
    statements: list[str] = []

    def before(_conn, _cursor, statement, _parameters, _context, _executemany):  # noqa: ANN001
        text = statement.strip()
        if not text or text.upper() == "SELECT 1":
            return
        head = text.split(None, 1)[0].upper()
        if head in {"SELECT", "WITH"}:
            statements.append(statement)

    event.listen(engine, "before_cursor_execute", before)
    try:
        yield statements
    finally:
        event.remove(engine, "before_cursor_execute", before)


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


def get_index_defs(dsn: str) -> list[dict]:
    with psycopg.connect(pg_url(dsn)) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT i.relname, am.amname, pg_get_indexdef(i.oid), x.indisvalid, c.relname
                FROM pg_index x
                JOIN pg_class i ON i.oid = x.indexrelid
                JOIN pg_class c ON c.oid = x.indrelid
                JOIN pg_am am ON am.oid = i.relam
                WHERE c.relname = 'trajectory_points' OR c.relname LIKE 'trajectory_points_y%'
                ORDER BY c.relname, i.relname
                """
            )
            rows = cur.fetchall()
    return [
        {"name": r[0], "method": r[1], "definition": r[2], "valid": bool(r[3]), "table": r[4]}
        for r in rows
    ]


def partition_info(dsn: str) -> dict:
    with psycopg.connect(pg_url(dsn)) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT relkind, pg_get_partkeydef(oid) FROM pg_class WHERE relname = 'trajectory_points'")
            row = cur.fetchone()
            if row is None:
                return {"exists": False}
            relkind, partkey = row
            cur.execute(
                """
                SELECT c.relname, pg_get_expr(c.relpartbound, c.oid)
                FROM pg_inherits i
                JOIN pg_class c ON c.oid = i.inhrelid
                JOIN pg_class p ON p.oid = i.inhparent
                WHERE p.relname = 'trajectory_points'
                ORDER BY c.relname
                """
            )
            children = cur.fetchall()
    return {
        "exists": True,
        "relkind": relkind,
        "partitioned": relkind == "p",
        "partkey": partkey,
        "children": [{"name": r[0], "bound": r[1]} for r in children],
    }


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
