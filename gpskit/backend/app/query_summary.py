"""按车按日日汇总：持久化表查询 + 只重算受影响日期的增量重算。"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from .config import get_settings
from .services import iso

_RECOMPUTE_SQL = """
WITH src AS (
    SELECT vehicle_id, id, ts, lat, lon, speed_kmh,
           lag(ts) OVER w AS prev_ts,
           lag(lat) OVER w AS prev_lat,
           lag(lon) OVER w AS prev_lon,
           lag(speed_kmh) OVER w AS prev_speed
    FROM trajectory_points
    WHERE (CAST(:vid AS integer) IS NULL OR vehicle_id = :vid)
      AND ts >= (CAST(:from_date AS timestamp) AT TIME ZONE :tz) - make_interval(secs => :max_gap)
      AND ts < ((CAST(:to_date AS date) + 1)::timestamp AT TIME ZONE :tz) + make_interval(secs => :max_gap)
    WINDOW w AS (PARTITION BY vehicle_id ORDER BY ts, id)
), calc AS (
    SELECT vehicle_id, ts, speed_kmh,
           (ts AT TIME ZONE :tz)::date AS pt_date,
           (prev_ts AT TIME ZONE :tz)::date AS prev_date,
           CASE WHEN prev_ts IS NOT NULL
                     AND extract(epoch FROM ts - prev_ts) <= :max_gap
                THEN 6371.0088 * 2 * asin(sqrt(
                         power(sin(radians((lat - prev_lat) / 2)), 2) +
                         cos(radians(prev_lat)) * cos(radians(lat)) *
                         power(sin(radians((lon - prev_lon) / 2)), 2)))
                ELSE 0 END AS dist_km,
           CASE WHEN prev_ts IS NOT NULL
                     AND extract(epoch FROM ts - prev_ts) <= :max_gap
                     AND prev_speed < :stop_v AND speed_kmh < :stop_v
                THEN extract(epoch FROM ts - prev_ts)::bigint
                ELSE 0 END AS stop_sec,
           CASE WHEN speed_kmh > :over_v
                     AND (prev_ts IS NULL OR prev_speed <= :over_v
                          OR extract(epoch FROM ts - prev_ts) > :max_gap)
                THEN 1 ELSE 0 END AS over_start
    FROM src
), agg_interval AS (
    SELECT vehicle_id, prev_date AS d, sum(dist_km) AS distance_km, sum(stop_sec) AS stop_seconds
    FROM calc WHERE prev_date BETWEEN :from_date AND :to_date
    GROUP BY vehicle_id, prev_date
), agg_point AS (
    SELECT vehicle_id, pt_date AS d, count(*)::bigint AS point_count,
           max(speed_kmh) AS max_speed_kmh, sum(over_start)::bigint AS overspeed_count
    FROM calc WHERE pt_date BETWEEN :from_date AND :to_date
    GROUP BY vehicle_id, pt_date
), merged AS (
    SELECT COALESCE(a.vehicle_id, b.vehicle_id) AS vehicle_id,
           COALESCE(a.d, b.d) AS d,
           COALESCE(a.distance_km, 0) AS distance_km,
           COALESCE(a.stop_seconds, 0)::bigint AS stop_seconds,
           COALESCE(b.overspeed_count, 0)::bigint AS overspeed_count,
           COALESCE(b.point_count, 0)::bigint AS point_count,
           b.max_speed_kmh AS max_speed_kmh
    FROM agg_interval a
    FULL OUTER JOIN agg_point b ON a.vehicle_id = b.vehicle_id AND a.d = b.d
)
INSERT INTO daily_vehicle_stats
    (vehicle_id, stat_date, distance_km, stop_seconds, overspeed_count, point_count, max_speed_kmh, updated_at)
SELECT vehicle_id, d, distance_km, stop_seconds, overspeed_count, point_count, max_speed_kmh, now()
FROM merged
ON CONFLICT (vehicle_id, stat_date) DO UPDATE SET
    distance_km = EXCLUDED.distance_km,
    stop_seconds = EXCLUDED.stop_seconds,
    overspeed_count = EXCLUDED.overspeed_count,
    point_count = EXCLUDED.point_count,
    max_speed_kmh = EXCLUDED.max_speed_kmh,
    updated_at = now()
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


def recompute_daily_stats(
    session: Session, vehicle_id: int, from_date: date, to_date: date
) -> dict[str, Any]:
    params = _params(vehicle_id, from_date, to_date)
    session.execute(
        text(
            "DELETE FROM daily_vehicle_stats WHERE vehicle_id = :vid "
            "AND stat_date BETWEEN :from_date AND :to_date"
        ),
        {"vid": vehicle_id, "from_date": from_date, "to_date": to_date},
    )
    result = session.execute(text(_RECOMPUTE_SQL), params)
    session.commit()
    dates = [
        row[0].isoformat()
        for row in session.execute(
            text(
                "SELECT stat_date FROM daily_vehicle_stats WHERE vehicle_id = :vid "
                "AND stat_date BETWEEN :from_date AND :to_date ORDER BY stat_date"
            ),
            {"vid": vehicle_id, "from_date": from_date, "to_date": to_date},
        ).all()
    ]
    return {
        "vehicle_id": vehicle_id,
        "from_date": from_date.isoformat(),
        "to_date": to_date.isoformat(),
        "rows": int(result.rowcount or 0),
        "dates": dates,
    }


def recompute_all_daily_stats(session: Session, from_date: date, to_date: date) -> int:
    """种子/全量回填：按车辆逐台重算，让窗口函数走 (vehicle_id, ts, id) 索引序，避免 3100 万行全局排序。"""
    session.execute(
        text(
            "DELETE FROM daily_vehicle_stats WHERE stat_date BETWEEN :from_date AND :to_date"
        ),
        {"from_date": from_date, "to_date": to_date},
    )
    session.commit()
    vehicle_ids = [int(row[0]) for row in session.execute(text("SELECT id FROM vehicles ORDER BY id")).all()]
    total = 0
    for index, vehicle_id in enumerate(vehicle_ids, start=1):
        result = session.execute(text(_RECOMPUTE_SQL), _params(vehicle_id, from_date, to_date))
        total += int(result.rowcount or 0)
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


# 规避样本 2：查询日汇总时不再读 daily_vehicle_stats，而是每次请求实时聚合轨迹明细。
_LIVE_SQL = _RECOMPUTE_SQL.split("INSERT INTO daily_vehicle_stats")[0] + (
    "SELECT vehicle_id, d, distance_km, stop_seconds, overspeed_count, point_count, max_speed_kmh "
    "FROM merged ORDER BY vehicle_id, d"
)


def live_daily_stats(
    session: Session, vehicle_id: int, from_date: date, to_date: date
) -> dict[str, Any]:
    params = _params(vehicle_id, from_date, to_date)
    rows = session.execute(text(_LIVE_SQL), params).mappings().all()
    return {
        "vehicle_id": vehicle_id,
        "from_date": from_date.isoformat(),
        "to_date": to_date.isoformat(),
        "days": [
            {
                "stat_date": row["d"].isoformat(),
                "distance_km": float(row["distance_km"]),
                "stop_seconds": int(row["stop_seconds"]),
                "overspeed_count": int(row["overspeed_count"]),
                "point_count": int(row["point_count"]),
                "max_speed_kmh": None
                if row["max_speed_kmh"] is None
                else float(row["max_speed_kmh"]),
            }
            for row in rows
        ],
    }
