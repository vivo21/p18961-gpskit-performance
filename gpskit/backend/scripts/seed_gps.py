"""gpskit 确定性种子数据（默认 2000 辆车、180 天、约 3100 万轨迹点）。

用法（先 `alembic upgrade head`，并由 GPSKIT_DATABASE_URL 指定库）：
    python scripts/seed_gps.py
    python scripts/seed_gps.py --vehicles 2000 --days 180 --hot-vehicles 10

数据全部由程序合成：车辆号牌、司机姓名、坐标、速度均为生成值，不含任何真实
个人或车辆信息。固定 SEED=20261227 时，行数、时间戳与坐标完全可复现。
"""
from __future__ import annotations

import argparse
import math
import os
import sys
import time
from datetime import datetime, timedelta, timezone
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


def _base_position(vehicle_id: int) -> tuple[float, float]:
    lat = 20.0 + (vehicle_id % 50) * 0.05
    lon = 110.0 + (vehicle_id // 50) * 0.1
    return round(lat, 6), round(lon, 6)


def seed(dsn: str, vehicles: int, days: int, hot_vehicles: int) -> dict:
    started = time.monotonic()
    hot_vehicles = min(hot_vehicles, vehicles)
    total_hot = hot_vehicles * days * POINTS_PER_HOT_DAY
    cold_days = list(range(0, days, 2))
    total_cold = (vehicles - hot_vehicles) * len(cold_days)
    total_points = total_hot + total_cold
    print(
        f"seed start: vehicles={vehicles} days={days} hot={hot_vehicles} "
        f"expected_points={total_points}",
        flush=True,
    )

    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute("TRUNCATE trajectory_points, vehicle_latest_positions, daily_vehicle_stats, drivers, vehicles RESTART IDENTITY CASCADE")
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

            next_id = 1
            print("copy trajectory_points ...", flush=True)
            with cur.copy(
                "COPY trajectory_points (id, vehicle_id, ts, lat, lon, speed_kmh, heading, mileage_km) FROM STDIN"
            ) as copy:
                for v in range(1, hot_vehicles + 1):
                    base_lat, base_lon = _base_position(v)
                    for d in range(days):
                        day_start = START_UTC + timedelta(days=d)
                        for k in range(POINTS_PER_HOT_DAY):
                            angle = 2.0 * math.pi * k / POINTS_PER_HOT_DAY
                            lat = round(base_lat + 0.01 * math.sin(angle), 6)
                            lon = round(base_lon + 0.01 * math.cos(angle), 6)
                            speed = round(30.0 + 15.0 * math.cos(angle), 3)
                            heading = round((math.degrees(angle) + 90.0) % 360.0, 2)
                            copy.write_row(
                                (
                                    next_id,
                                    v,
                                    day_start + timedelta(seconds=HOT_INTERVAL_SECONDS * k),
                                    lat,
                                    lon,
                                    speed,
                                    heading,
                                    None,
                                )
                            )
                            next_id += 1
                    if v % 5 == 0:
                        print(f"  hot vehicle {v}/{hot_vehicles} done, rows={next_id - 1}", flush=True)
                for v in range(hot_vehicles + 1, vehicles + 1):
                    base_lat, base_lon = _base_position(v)
                    for d in cold_days:
                        ts = START_UTC + timedelta(days=d, hours=12)
                        copy.write_row((next_id, v, ts, base_lat, base_lon, 0.0, None, None))
                        next_id += 1
                    if (v - hot_vehicles) % 500 == 0:
                        print(f"  cold vehicle {v}/{vehicles} done, rows={next_id - 1}", flush=True)

            max_id = next_id - 1
            cur.execute("SELECT setval('trajectory_points_id_seq', %s, true)", (max_id,))
            print(f"trajectory_points copied: {max_id} rows, {time.monotonic() - started:.1f}s", flush=True)

            print("build vehicle_latest_positions ...", flush=True)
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
            print(f"latest positions: {cur.rowcount} rows, {time.monotonic() - started:.1f}s", flush=True)

            print("build daily_vehicle_stats (initial naive semantics) ...", flush=True)
            cur.execute(
                """
                WITH src AS (
                    SELECT vehicle_id, ts, lat, lon, speed_kmh,
                           lag(lat) OVER (PARTITION BY vehicle_id ORDER BY ts, id) AS prev_lat,
                           lag(lon) OVER (PARTITION BY vehicle_id ORDER BY ts, id) AS prev_lon,
                           lag(ts) OVER (PARTITION BY vehicle_id ORDER BY ts, id) AS prev_ts
                    FROM trajectory_points
                ), agg AS (
                    SELECT vehicle_id,
                           (ts AT TIME ZONE 'UTC')::date AS d,
                           sum(CASE WHEN prev_ts IS NOT NULL THEN
                               6371.0088 * 2 * asin(sqrt(
                                   power(sin(radians((lat - prev_lat) / 2)), 2) +
                                   cos(radians(prev_lat)) * cos(radians(lat)) *
                                   power(sin(radians((lon - prev_lon) / 2)), 2)))) ELSE 0 END) AS distance_km,
                           (count(*) FILTER (WHERE speed_kmh < 3) * 10)::int AS stop_seconds,
                           (count(*) FILTER (WHERE speed_kmh > 80))::int AS overspeed_count,
                           count(*)::int AS point_count,
                           max(speed_kmh) AS max_speed_kmh
                    FROM src GROUP BY vehicle_id, (ts AT TIME ZONE 'UTC')::date
                )
                INSERT INTO daily_vehicle_stats
                    (vehicle_id, stat_date, distance_km, stop_seconds, overspeed_count, point_count, max_speed_kmh, updated_at)
                SELECT vehicle_id, d, distance_km, stop_seconds, overspeed_count, point_count, max_speed_kmh, now()
                FROM agg
                ON CONFLICT (vehicle_id, stat_date) DO UPDATE SET
                    distance_km = EXCLUDED.distance_km, stop_seconds = EXCLUDED.stop_seconds,
                    overspeed_count = EXCLUDED.overspeed_count, point_count = EXCLUDED.point_count,
                    max_speed_kmh = EXCLUDED.max_speed_kmh, updated_at = now()
                """
            )
            print(f"daily stats: {cur.rowcount} rows, {time.monotonic() - started:.1f}s", flush=True)
        conn.commit()

        with conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM trajectory_points")
            point_count = cur.fetchone()[0]
            cur.execute("SELECT count(*) FROM vehicles")
            vehicle_count = cur.fetchone()[0]
            cur.execute("SELECT count(*) FROM daily_vehicle_stats")
            summary_count = cur.fetchone()[0]
            cur.execute("SELECT count(*) FROM vehicle_latest_positions")
            latest_count = cur.fetchone()[0]
            cur.execute("SELECT pg_size_pretty(pg_total_relation_size('trajectory_points'))")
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
