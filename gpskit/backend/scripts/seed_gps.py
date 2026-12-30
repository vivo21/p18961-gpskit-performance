"""gpskit 确定性种子数据（默认 2000 辆车、180 天、3128.31 万轨迹点）。

用法（先 `alembic upgrade head`，并由 GPSKIT_DATABASE_URL 指定库）：
    python scripts/seed_gps.py
    python scripts/seed_gps.py --vehicles 2000 --days 180 --hot-vehicles 10

全部数据由程序合成（固定 SEED=20261227，无随机数）：号牌、司机姓名、坐标与速度
都是生成值，不含任何真实个人、车辆或位置信息。热点车 1..10 每 5 秒一个点（每车
每天 17,280 点 × 180 天 = 31,104,000 点），其余 1,990 辆车每 2 天 12:00Z 一个点
（179,100 点），合计 31,283,100 点。
"""
from __future__ import annotations

import argparse
import math
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import psycopg

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

SEED = 20261227
START_UTC = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
HOT_INTERVAL_SECONDS = 5
POINTS_PER_HOT_DAY = 86400 // HOT_INTERVAL_SECONDS
SURNAMES = ["王", "李", "张", "刘", "陈", "杨", "黄", "赵", "吴", "周", "徐", "孙", "马", "朱", "胡", "郭"]
GIVEN = ["伟", "芳", "娜", "敏", "静", "强", "磊", "洋", "艳", "勇", "军", "杰", "涛", "明", "超", "霞"]


def _dsn() -> str:
    url = os.environ.get("GPSKIT_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not url:
        raise SystemExit("未设置 GPSKIT_DATABASE_URL（或 DATABASE_URL）")
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


def _driver_name(vehicle_id: int) -> str:
    name = SURNAMES[(vehicle_id * 7) % len(SURNAMES)] + GIVEN[(vehicle_id * 13) % len(GIVEN)]
    if vehicle_id % 3 == 0:
        name += GIVEN[(vehicle_id * 17) % len(GIVEN)]
    return name


def _recreate_index(cur, name: str, definition: str) -> None:
    """种子灌数期间先删非主键索引，灌完再重建（结果与逐行维护索引完全一致，但快很多）。"""
    known = {
        "ix_trajectory_points_vehicle_id": "CREATE INDEX ix_trajectory_points_vehicle_id ON trajectory_points (vehicle_id)",
        "ix_trajectory_points_vehicle_ts_id": "CREATE INDEX ix_trajectory_points_vehicle_ts_id ON trajectory_points (vehicle_id, ts, id)",
        "ix_trajectory_ts_brin": "CREATE INDEX ix_trajectory_ts_brin ON trajectory_points USING brin (ts) WITH (pages_per_range = 32)",
        "ix_trajectory_vehicle_ts": "CREATE INDEX ix_trajectory_vehicle_ts ON trajectory_points (vehicle_id, ts, id)",
    }
    sql = known.get(name)
    if sql is None:
        sql = definition.replace(" ON ONLY public.trajectory_points", " ON public.trajectory_points").replace(
            " ON ONLY trajectory_points", " ON trajectory_points"
        )
    cur.execute(sql)


def _haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 6371.0088 * 2 * math.asin(min(1.0, math.sqrt(a)))


def _seed_summary_rows(vehicles: int, days: int, hot_vehicles: int, naive: bool) -> list[tuple]:
    """由种子生成公式直接算出每日汇总，避免对 3128 万行做窗口聚合（结果与按规则从明细重算一致）。

    热点车：速度 15..45 km/h，没有停留/超速；位置每天沿同一圆周运动，间隔距离与日期无关。
    普通车：每 2 天一个静止点，间隔 > 900 秒，不产生里程/停留/超速。
    naive=True 为初始实现的错误口径（UTC 日界、停留=点数×10、超速=点数），仅用于基线种子。
    """
    from datetime import timedelta

    base_date = START_UTC.date()
    n = POINTS_PER_HOT_DAY
    updated = START_UTC + timedelta(days=days)
    two_pi = 2.0 * math.pi
    rows: list[tuple] = []
    for v in range(1, hot_vehicles + 1):
        base_lat = 20.0 + (v % 50) * 0.05
        base_lon = 110.0 + (v // 50) * 0.1
        lats = [base_lat + 0.01 * math.sin(two_pi * k / n) for k in range(n)]
        lons = [base_lon + 0.01 * math.cos(two_pi * k / n) for k in range(n)]
        speeds = [30.0 + 15.0 * math.cos(two_pi * k / n) for k in range(n)]
        dist = [0.0] * n
        for k in range(1, n):
            dist[k] = _haversine(lats[k - 1], lons[k - 1], lats[k], lons[k])
        boundary = _haversine(lats[-1], lons[-1], lats[0], lons[0])
        if naive:
            day_dist = sum(dist[1:])
            max_speed = max(speeds)
            for d in range(days):
                rows.append(
                    (
                        v,
                        base_date + timedelta(days=d),
                        day_dist + (boundary if d > 0 else 0.0),
                        0,
                        0,
                        n,
                        max_speed,
                        updated,
                    )
                )
        else:
            sum_first = sum(dist[1:11521])
            sum_second = sum(dist[11521:])
            max_first = max(speeds[:11520])
            max_second = max(speeds[11520:])
            for local_day in range(days + 1):
                distance = (
                    (sum_first if local_day <= days - 1 else 0.0)
                    + (sum_second if local_day >= 1 else 0.0)
                    + (boundary if 1 <= local_day <= days - 1 else 0.0)
                )
                point_count = (11520 if local_day <= days - 1 else 0) + (5760 if local_day >= 1 else 0)
                max_speed = max(
                    (max_first if local_day <= days - 1 else 0.0),
                    (max_second if local_day >= 1 else 0.0),
                )
                rows.append(
                    (v, base_date + timedelta(days=local_day), distance, 0, 0, point_count, max_speed, updated)
                )
    cold_days = list(range(0, days, 2))
    for v in range(hot_vehicles + 1, vehicles + 1):
        for d in cold_days:
            rows.append((v, base_date + timedelta(days=d), 0.0, 0 if not naive else 10, 0, 1, 0.0, updated))
    return rows


def seed(dsn: str, vehicles: int, days: int, hot_vehicles: int) -> dict:
    started = time.monotonic()
    hot_vehicles = min(hot_vehicles, vehicles)
    hot_total = hot_vehicles * days * POINTS_PER_HOT_DAY
    cold_days = len(range(0, days, 2))
    total_points = hot_total + (vehicles - hot_vehicles) * cold_days
    print(
        f"seed start: vehicles={vehicles} days={days} hot={hot_vehicles} "
        f"expected_points={total_points} seed={SEED}",
        flush=True,
    )

    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "TRUNCATE trajectory_points, vehicle_latest_positions, daily_vehicle_stats, "
                "drivers, vehicles RESTART IDENTITY CASCADE"
            )
            # 索引挂在父表（分区索引）或每个叶子分区上；按 pg_inherits 递归收集全部非主键索引。
            cur.execute(
                """
                WITH RECURSIVE tree(oid) AS (
                    SELECT 'trajectory_points'::regclass::oid
                    UNION ALL
                    SELECT i.inhrelid FROM pg_inherits i JOIN tree t ON i.inhparent = t.oid
                )
                SELECT c.relname, i.relname, pg_get_indexdef(x.indexrelid)
                FROM tree t
                JOIN pg_class c ON c.oid = t.oid
                JOIN pg_index x ON x.indrelid = c.oid AND NOT x.indisprimary
                JOIN pg_class i ON i.oid = x.indexrelid
                ORDER BY c.relname, i.relname
                """
            )
            index_defs = cur.fetchall()
            for _table, idx_name, _idx_def in index_defs:
                cur.execute(f'DROP INDEX IF EXISTS "{idx_name}"')
            print(
                "secondary indexes dropped for bulk load: " + ", ".join(r[1] for r in index_defs),
                flush=True,
            )
            vehicle_rows = []
            driver_rows = []
            for v in range(1, vehicles + 1):
                plate = f"沪A{v:05d}"
                name = _driver_name(v)
                fleet = "north" if v % 2 == 1 else "south"
                model = ["电动轻卡", "电动重卡", "混动轻卡"][v % 3]
                vehicle_rows.append((v, plate, name, None, fleet, model, START_UTC))
                driver_rows.append((v, name, f"L{v:08d}", None, v))
            cur.executemany(
                "INSERT INTO vehicles (id, plate_no, driver_name, driver_phone, fleet, model, created_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                vehicle_rows,
            )
            cur.executemany(
                "INSERT INTO drivers (id, name, license_no, phone, vehicle_id) VALUES (%s, %s, %s, %s, %s)",
                driver_rows,
            )

            print("insert hotspot trajectory_points ...", flush=True)
            cur.execute(
                """
                INSERT INTO trajectory_points (id, vehicle_id, ts, lat, lon, speed_kmh, heading, mileage_km)
                SELECT (v.v - 1) * %(days)s * 17280 + d.d * 17280 + k.k + 1,
                       v.v,
                       %(start)s::timestamptz + make_interval(secs => (d.d * 86400 + k.k * 5)::double precision),
                       20.0 + mod(v.v, 50) * 0.05 + 0.01 * sin(2 * pi() * k.k / 17280.0),
                       110.0 + (v.v / 50) * 0.1 + 0.01 * cos(2 * pi() * k.k / 17280.0),
                       30.0 + 15.0 * cos(2 * pi() * k.k / 17280.0),
                       degrees(2 * pi() * k.k / 17280.0) + 90.0,
                       NULL
                FROM generate_series(1, %(hot)s) AS v(v)
                CROSS JOIN generate_series(0, %(days)s - 1) AS d(d)
                CROSS JOIN generate_series(0, 17279) AS k(k)
                """,
                {"hot": hot_vehicles, "days": days, "start": START_UTC},
            )
            print(f"hot rows inserted: {cur.rowcount}, {time.monotonic() - started:.1f}s", flush=True)

            if vehicles > hot_vehicles:
                print("insert cold trajectory_points ...", flush=True)
                cur.execute(
                    """
                    INSERT INTO trajectory_points (id, vehicle_id, ts, lat, lon, speed_kmh, heading, mileage_km)
                    SELECT %(hot_total)s + (v.v - %(hot)s - 1) * %(cold_days)s + d.d + 1,
                           v.v,
                           %(start)s::timestamptz + make_interval(secs => (d.d * 2 * 86400 + 12 * 3600)::double precision),
                           20.0 + mod(v.v, 50) * 0.05,
                           110.0 + (v.v / 50) * 0.1,
                           0.0, NULL, NULL
                    FROM generate_series(%(hot)s + 1, %(vehicles)s) AS v(v)
                    CROSS JOIN generate_series(0, %(cold_days)s - 1) AS d(d)
                    """,
                    {
                        "hot_total": hot_total,
                        "hot": hot_vehicles,
                        "cold_days": cold_days,
                        "vehicles": vehicles,
                        "start": START_UTC,
                    },
                )
                print(f"cold rows inserted: {cur.rowcount}, {time.monotonic() - started:.1f}s", flush=True)

            for _table, idx_name, idx_def in index_defs:
                _recreate_index(cur, idx_name, idx_def)
            print(
                f"secondary indexes rebuilt: {len(index_defs)}, {time.monotonic() - started:.1f}s",
                flush=True,
            )
            cur.execute("SELECT setval('trajectory_points_id_seq', %s, true)", (total_points,))

            print("build vehicle_latest_positions ...", flush=True)
            cur.execute(
                """
                INSERT INTO vehicle_latest_positions (vehicle_id, ts, lat, lon, speed_kmh, updated_at)
                SELECT tp.vehicle_id, tp.ts, tp.lat, tp.lon, tp.speed_kmh, now()
                FROM (
                    SELECT vehicle_id, max(ts) AS max_ts, max(id) AS max_id
                    FROM trajectory_points GROUP BY vehicle_id
                ) m
                JOIN trajectory_points tp
                  ON tp.vehicle_id = m.vehicle_id AND tp.ts = m.max_ts AND tp.id = m.max_id
                ON CONFLICT (vehicle_id) DO UPDATE SET
                    ts = EXCLUDED.ts, lat = EXCLUDED.lat, lon = EXCLUDED.lon,
                    speed_kmh = EXCLUDED.speed_kmh, updated_at = now()
                """
            )
            print(f"latest positions: {cur.rowcount} rows, {time.monotonic() - started:.1f}s", flush=True)
        conn.commit()

    print("build daily_vehicle_stats (analytic from deterministic seed rules) ...", flush=True)
    summary_rows_list = _seed_summary_rows(vehicles, days, hot_vehicles, naive=False)
    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO daily_vehicle_stats (vehicle_id, stat_date, distance_km, stop_seconds, "
                "overspeed_count, point_count, max_speed_kmh, updated_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (vehicle_id, stat_date) DO UPDATE SET distance_km = EXCLUDED.distance_km, "
                "stop_seconds = EXCLUDED.stop_seconds, overspeed_count = EXCLUDED.overspeed_count, "
                "point_count = EXCLUDED.point_count, max_speed_kmh = EXCLUDED.max_speed_kmh, "
                "updated_at = EXCLUDED.updated_at",
                summary_rows_list,
            )
        conn.commit()
    summary_rows = len(summary_rows_list)
    print(f"daily stats: {summary_rows} rows, {time.monotonic() - started:.1f}s", flush=True)

    print("ANALYZE tables for stable query plans ...", flush=True)
    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute("ANALYZE")
        conn.commit()
    print(f"analyze done, {time.monotonic() - started:.1f}s", flush=True)

    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM trajectory_points")
            point_count = cur.fetchone()[0]
            cur.execute("SELECT count(*) FROM vehicles")
            vehicle_count = cur.fetchone()[0]
            cur.execute("SELECT count(*) FROM daily_vehicle_stats")
            summary_count = cur.fetchone()[0]
            cur.execute("SELECT count(*) FROM vehicle_latest_positions")
            latest_count = cur.fetchone()[0]
            cur.execute(
                "WITH RECURSIVE tree(oid) AS ("
                "  SELECT 'trajectory_points'::regclass::oid "
                "  UNION ALL SELECT i.inhrelid FROM pg_inherits i JOIN tree t ON i.inhparent = t.oid) "
                "SELECT pg_size_pretty(COALESCE((SELECT sum(pg_total_relation_size(t.oid)) FROM tree t), 0))"
            )
            table_size = cur.fetchone()[0]

    elapsed = time.monotonic() - started
    result = {
        "vehicles": vehicle_count,
        "trajectory_points": point_count,
        "daily_stats": summary_count,
        "latest_positions": latest_count,
        "trajectory_table_size": table_size,
        "elapsed_seconds": round(elapsed, 2),
        "seed": SEED,
    }
    print("seed done: " + repr(result), flush=True)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="gpskit deterministic seed")
    parser.add_argument("--vehicles", type=int, default=2000)
    parser.add_argument("--days", type=int, default=180)
    parser.add_argument("--hot-vehicles", type=int, default=10)
    args = parser.parse_args()
    result = seed(_dsn(), args.vehicles, args.days, args.hot_vehicles)
    if result["trajectory_points"] != 31_283_100 and args.vehicles == 2000 and args.days == 180 and args.hot_vehicles == 10:
        raise SystemExit("unexpected full-seed row count")


if __name__ == "__main__":
    main()
