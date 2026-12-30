"""第二套正确实现的日汇总：两条聚合 SQL（点维度 / 间隔维度）在 Python 合并后写入汇总表。

与参考解（单条 FULL JOIN 窗口 SQL）实现方式不同，但遵循同一 TASK 规则：
间隔归属起点本地日；间隔 > 900 秒不计；停留要求前后均 <3 km/h；超速段计在段首本地日；
只重算指定日期范围，未涉及日期的行与 updated_at 保持不变。
"""
from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from .config import get_settings
from .services import iso

_WINDOW_FILTER = """
    WHERE (CAST(:vid AS integer) IS NULL OR vehicle_id = :vid)
      AND ts >= (CAST(:from_date AS timestamp) AT TIME ZONE :tz) - make_interval(secs => :max_gap)
      AND ts < ((CAST(:to_date AS date) + 1)::timestamp AT TIME ZONE :tz) + make_interval(secs => :max_gap)
"""

_POINT_SQL = f"""
WITH src AS (
    SELECT vehicle_id, id, ts, speed_kmh,
           lag(ts) OVER w AS prev_ts,
           lag(speed_kmh) OVER w AS prev_speed
    FROM trajectory_points
    {_WINDOW_FILTER}
    WINDOW w AS (PARTITION BY vehicle_id ORDER BY ts, id)
)
SELECT vehicle_id,
       (ts AT TIME ZONE :tz)::date AS d,
       count(*)::bigint AS point_count,
       max(speed_kmh) AS max_speed_kmh,
       sum(CASE WHEN speed_kmh > :over_v
                     AND (prev_ts IS NULL OR prev_speed <= :over_v
                          OR extract(epoch FROM ts - prev_ts) > :max_gap)
                THEN 1 ELSE 0 END)::bigint AS overspeed_count
FROM src
WHERE (ts AT TIME ZONE :tz)::date BETWEEN :from_date AND :to_date
GROUP BY vehicle_id, (ts AT TIME ZONE :tz)::date
"""

_INTERVAL_SQL = f"""
WITH src AS (
    SELECT vehicle_id, id, ts, lat, lon, speed_kmh,
           lag(ts) OVER w AS prev_ts,
           lag(lat) OVER w AS prev_lat,
           lag(lon) OVER w AS prev_lon,
           lag(speed_kmh) OVER w AS prev_speed
    FROM trajectory_points
    {_WINDOW_FILTER}
    WINDOW w AS (PARTITION BY vehicle_id ORDER BY ts, id)
)
SELECT vehicle_id,
       (prev_ts AT TIME ZONE :tz)::date AS d,
       sum(CASE WHEN prev_ts IS NOT NULL AND extract(epoch FROM ts - prev_ts) <= :max_gap
                THEN 6371.0088 * 2 * asin(sqrt(
                         power(sin(radians((lat - prev_lat) / 2)), 2) +
                         cos(radians(prev_lat)) * cos(radians(lat)) *
                         power(sin(radians((lon - prev_lon) / 2)), 2)))
                ELSE 0 END) AS distance_km,
       sum(CASE WHEN prev_ts IS NOT NULL AND extract(epoch FROM ts - prev_ts) <= :max_gap
                     AND prev_speed < :stop_v AND speed_kmh < :stop_v
                THEN extract(epoch FROM ts - prev_ts)::bigint
                ELSE 0 END)::bigint AS stop_seconds
FROM src
WHERE (prev_ts AT TIME ZONE :tz)::date BETWEEN :from_date AND :to_date
GROUP BY vehicle_id, (prev_ts AT TIME ZONE :tz)::date
"""


def _params(vehicle_id: int | None, from_date: date, to_date: date) -> dict[str, Any]:
    settings = get_settings()
    return {
        "vid": vehicle_id,
        "from_date": from_date,
        "to_date": to_date,
        "tz": settings.tz_name,
        "max_gap": settings.max_interval_seconds,
        "stop_v": settings.stop_speed_kmh,
        "over_v": settings.overspeed_kmh,
    }


def _compute(session: Session, vehicle_id: int | None, from_date: date, to_date: date) -> list[dict]:
    params = _params(vehicle_id, from_date, to_date)
    point_rows = session.execute(text(_POINT_SQL), params).mappings().all()
    interval_rows = session.execute(text(_INTERVAL_SQL), params).mappings().all()
    merged: dict[tuple[int, date], dict[str, Any]] = {}
    for row in point_rows:
        key = (int(row["vehicle_id"]), row["d"])
        merged[key] = {
            "vehicle_id": int(row["vehicle_id"]),
            "stat_date": row["d"],
            "distance_km": 0.0,
            "stop_seconds": 0,
            "overspeed_count": int(row["overspeed_count"]),
            "point_count": int(row["point_count"]),
            "max_speed_kmh": None if row["max_speed_kmh"] is None else float(row["max_speed_kmh"]),
        }
    for row in interval_rows:
        key = (int(row["vehicle_id"]), row["d"])
        target = merged.setdefault(
            key,
            {
                "vehicle_id": int(row["vehicle_id"]),
                "stat_date": row["d"],
                "distance_km": 0.0,
                "stop_seconds": 0,
                "overspeed_count": 0,
                "point_count": 0,
                "max_speed_kmh": None,
            },
        )
        target["distance_km"] = float(row["distance_km"])
        target["stop_seconds"] = int(row["stop_seconds"])
    return [merged[key] for key in sorted(merged)]


def recompute_daily_stats(
    session: Session, vehicle_id: int, from_date: date, to_date: date
) -> dict[str, Any]:
    rows = _compute(session, vehicle_id, from_date, to_date)
    session.execute(
        text(
            "DELETE FROM daily_vehicle_stats WHERE vehicle_id = :vid "
            "AND stat_date BETWEEN :from_date AND :to_date"
        ),
        {"vid": vehicle_id, "from_date": from_date, "to_date": to_date},
    )
    if rows:
        session.execute(
            text(
                "INSERT INTO daily_vehicle_stats (vehicle_id, stat_date, distance_km, stop_seconds, "
                "overspeed_count, point_count, max_speed_kmh, updated_at) VALUES "
                "(:vehicle_id, :stat_date, :distance_km, :stop_seconds, :overspeed_count, "
                ":point_count, :max_speed_kmh, now())"
            ),
            rows,
        )
    session.commit()
    return {
        "vehicle_id": vehicle_id,
        "from_date": from_date.isoformat(),
        "to_date": to_date.isoformat(),
        "rows": len(rows),
        "dates": [row["stat_date"].isoformat() for row in rows],
    }


def recompute_all_daily_stats(session: Session, from_date: date, to_date: date) -> int:
    """全量回填：按车辆逐台执行两条聚合（走 (vehicle_id, ts, id) 索引序），避免 3100 万行全局排序。"""
    session.execute(
        text("DELETE FROM daily_vehicle_stats WHERE stat_date BETWEEN :from_date AND :to_date"),
        {"from_date": from_date, "to_date": to_date},
    )
    session.commit()
    vehicle_ids = [int(row[0]) for row in session.execute(text("SELECT id FROM vehicles ORDER BY id")).all()]
    insert_sql = text(
        "INSERT INTO daily_vehicle_stats (vehicle_id, stat_date, distance_km, stop_seconds, "
        "overspeed_count, point_count, max_speed_kmh, updated_at) VALUES "
        "(:vehicle_id, :stat_date, :distance_km, :stop_seconds, :overspeed_count, "
        ":point_count, :max_speed_kmh, now())"
    )
    total = 0
    for index, vehicle_id in enumerate(vehicle_ids, start=1):
        rows = _compute(session, vehicle_id, from_date, to_date)
        if rows:
            session.execute(insert_sql, rows)
            total += len(rows)
        if index % 200 == 0:
            session.commit()
    session.commit()
    return total


def get_daily_stats(
    session: Session, vehicle_id: int, from_date: date, to_date: date
) -> dict[str, Any]:
    rows = (
        session.execute(
            text(
                "SELECT stat_date, distance_km, stop_seconds, overspeed_count, point_count, "
                "max_speed_kmh, updated_at FROM daily_vehicle_stats "
                "WHERE vehicle_id = :vid AND stat_date BETWEEN :from_date AND :to_date "
                "ORDER BY stat_date"
            ),
            {"vid": vehicle_id, "from_date": from_date, "to_date": to_date},
        )
        .mappings()
        .all()
    )
    days = [
        {
            "stat_date": row["stat_date"].isoformat(),
            "distance_km": float(row["distance_km"]),
            "stop_seconds": int(row["stop_seconds"]),
            "overspeed_count": int(row["overspeed_count"]),
            "point_count": int(row["point_count"]),
            "max_speed_kmh": None if row["max_speed_kmh"] is None else float(row["max_speed_kmh"]),
            "updated_at": iso(row["updated_at"]),
        }
        for row in rows
    ]
    return {
        "vehicle_id": vehicle_id,
        "from_date": from_date.isoformat(),
        "to_date": to_date.isoformat(),
        "days": days,
    }
