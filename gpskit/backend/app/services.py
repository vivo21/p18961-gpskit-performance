"""初始实现的数据访问层。

这是既有车队平台的朴素实现：车辆列表逐车查询最新位置；轨迹按 OFFSET/硬上限取数；
日汇总每次实时聚合；导出把全部行读进内存。性能问题正是本题要优化的对象。
"""
from __future__ import annotations

import base64
import json
import math
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.orm import Session

from .config import get_settings
from .errors import AppError

EARTH_RADIUS_KM = 6371.0088


def iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def point_dict(row: Any) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "ts": iso(row["ts"]),
        "lat": float(row["lat"]),
        "lon": float(row["lon"]),
        "speed_kmh": float(row["speed_kmh"]),
        "heading": None if row["heading"] is None else float(row["heading"]),
        "mileage_km": None if row["mileage_km"] is None else float(row["mileage_km"]),
    }


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return EARTH_RADIUS_KM * 2 * math.asin(min(1.0, math.sqrt(a)))


def parse_iso_datetime(value: str) -> datetime:
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise AppError("INVALID_WINDOW", "时间格式不合法，需为 ISO 8601", 422) from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise AppError("INVALID_WINDOW", "时间必须携带时区偏移（例如 Z 或 +08:00）", 422)
    return parsed.astimezone(timezone.utc)


def resolve_window(
    start_raw: str | None,
    end_raw: str | None,
    *,
    required: bool,
) -> tuple[datetime, datetime]:
    settings = get_settings()
    if required and (start_raw is None or end_raw is None):
        raise AppError("INVALID_WINDOW", "start 与 end 必须同时提供", 422)
    if not required and (start_raw is None) != (end_raw is None):
        raise AppError("INVALID_WINDOW", "start 与 end 必须同时提供或同时省略", 422)
    if start_raw is None:
        end = datetime.now(timezone.utc)
        start = end - timedelta(hours=settings.default_track_hours)
    else:
        start = parse_iso_datetime(start_raw)
        end = parse_iso_datetime(end_raw or "")
    if start > end:
        raise AppError("INVALID_WINDOW", "start 不能晚于 end", 422)
    if end - start > timedelta(days=settings.max_window_days):
        raise AppError(
            "WINDOW_TOO_LARGE",
            f"查询时间窗不能超过 {settings.max_window_days} 天",
            422,
        )
    return start, end


def resolve_window_naive(start_raw: str | None, end_raw: str | None) -> tuple[datetime, datetime]:
    """既有实现的窗口解析：缺失时默认最近 24 小时，不做最长 7 天与成对校验。"""
    settings = get_settings()
    end = parse_iso_datetime(end_raw) if end_raw else datetime.now(timezone.utc)
    if start_raw:
        start = parse_iso_datetime(start_raw)
    else:
        start = end - timedelta(hours=settings.default_track_hours)
    if start > end:
        raise AppError("INVALID_WINDOW", "start 不能晚于 end", 422)
    return start, end


def vehicle_row(session: Session, vehicle_id: int) -> Any:
    row = (
        session.execute(
            text(
                "SELECT id, plate_no, driver_name, driver_phone, fleet, model, created_at "
                "FROM vehicles WHERE id = :vid"
            ),
            {"vid": vehicle_id},
        )
        .mappings()
        .first()
    )
    if row is None:
        raise AppError("VEHICLE_NOT_FOUND", "车辆不存在", 404)
    return row


def latest_from_trajectory(session: Session, vehicle_id: int) -> Any:
    return (
        session.execute(
            text(
                "SELECT id, ts, lat, lon, speed_kmh, heading, mileage_km "
                "FROM trajectory_points WHERE vehicle_id = :vid "
                "ORDER BY ts DESC, id DESC LIMIT 1"
            ),
            {"vid": vehicle_id},
        )
        .mappings()
        .first()
    )


def list_vehicles(session: Session, *, fleet: str, limit: int, offset: int) -> dict[str, Any]:
    total = session.execute(
        text("SELECT count(*) FROM vehicles WHERE (:fleet = '*' OR fleet = :fleet)"),
        {"fleet": fleet},
    ).scalar_one()
    rows = (
        session.execute(
            text(
                "SELECT id, plate_no, driver_name, fleet, model, created_at FROM vehicles "
                "WHERE (:fleet = '*' OR fleet = :fleet) ORDER BY id LIMIT :limit OFFSET :offset"
            ),
            {"fleet": fleet, "limit": limit, "offset": offset},
        )
        .mappings()
        .all()
    )
    items: list[dict[str, Any]] = []
    for row in rows:
        latest = latest_from_trajectory(session, int(row["id"]))
        items.append(
            {
                "id": int(row["id"]),
                "plate_no": row["plate_no"],
                "driver_name": row["driver_name"],
                "fleet": row["fleet"],
                "model": row["model"],
                "online": latest is not None,
                "latest": point_dict(latest) if latest is not None else None,
            }
        )
    return {"items": items, "total": int(total), "limit": limit, "offset": offset}


def vehicle_detail(session: Session, vehicle_id: int) -> dict[str, Any]:
    row = vehicle_row(session, vehicle_id)
    latest = latest_from_trajectory(session, vehicle_id)
    return {
        "id": int(row["id"]),
        "plate_no": row["plate_no"],
        "driver_name": row["driver_name"],
        "driver_phone": row["driver_phone"],
        "fleet": row["fleet"],
        "model": row["model"],
        "online": latest is not None,
        "latest": point_dict(latest) if latest is not None else None,
    }


def report_location(session: Session, vehicle_id: int, payload: Any) -> dict[str, Any]:
    vehicle_row(session, vehicle_id)
    inserted = (
        session.execute(
            text(
                "INSERT INTO trajectory_points (vehicle_id, ts, lat, lon, speed_kmh, heading, mileage_km) "
                "VALUES (:vid, :ts, :lat, :lon, :speed, :heading, :mileage) "
                "RETURNING id, ts, lat, lon, speed_kmh, heading, mileage_km"
            ),
            {
                "vid": vehicle_id,
                "ts": payload.ts,
                "lat": payload.lat,
                "lon": payload.lon,
                "speed": payload.speed_kmh,
                "heading": payload.heading,
                "mileage": payload.mileage_km,
            },
        )
        .mappings()
        .one()
    )
    session.commit()
    latest = latest_from_trajectory(session, vehicle_id)
    return {
        "vehicle_id": vehicle_id,
        "point": point_dict(inserted),
        "latest": point_dict(latest) if latest is not None else None,
        "online": latest is not None,
    }


def list_points_limited(
    session: Session,
    vehicle_id: int,
    start: datetime,
    end: datetime,
    limit: int,
) -> list[Any]:
    return (
        session.execute(
            text(
                "SELECT id, ts, lat, lon, speed_kmh, heading, mileage_km FROM trajectory_points "
                "WHERE vehicle_id = :vid AND ts >= :start AND ts <= :end "
                "ORDER BY ts, id LIMIT :limit"
            ),
            {"vid": vehicle_id, "start": start, "end": end, "limit": limit},
        )
        .mappings()
        .all()
    )


def trajectory_page(
    session: Session,
    vehicle_id: int,
    start: datetime,
    end: datetime,
    cursor: str | None,
    limit: int,
    downsample: bool,
) -> dict[str, Any]:
    rows = list_points_limited(session, vehicle_id, start, end, 100)
    return {
        "vehicle_id": vehicle_id,
        "start": iso(start),
        "end": iso(end),
        "limit": limit,
        "downsampled": False,
        "points": [point_dict(r) for r in rows],
        "next_cursor": None,
    }


def track(
    session: Session,
    vehicle_id: int,
    start: datetime,
    end: datetime,
    downsample: bool,
) -> dict[str, Any]:
    rows = list_points_limited(session, vehicle_id, start, end, 100)
    return {
        "vehicle_id": vehicle_id,
        "start": iso(start),
        "end": iso(end),
        "downsampled": False,
        "count": len(rows),
        "points": [point_dict(r) for r in rows],
    }


def summary_naive(
    session: Session, vehicle_id: int, from_date: date, to_date: date
) -> dict[str, Any]:
    """既有实现：每次请求实时聚合（UTC 日界、停留按点数×10 秒、超速按点数计）。"""
    start_utc = datetime.combine(from_date, time.min, tzinfo=timezone.utc)
    end_utc = datetime.combine(to_date + timedelta(days=1), time.min, tzinfo=timezone.utc)
    rows = (
        session.execute(
            text(
                """
                WITH src AS (
                    SELECT id, ts, lat, lon, speed_kmh,
                           lag(lat) OVER (ORDER BY ts, id) AS prev_lat,
                           lag(lon) OVER (ORDER BY ts, id) AS prev_lon,
                           lag(ts) OVER (ORDER BY ts, id) AS prev_ts
                    FROM trajectory_points
                    WHERE vehicle_id = :vid AND ts >= :start AND ts < :end
                )
                SELECT (ts AT TIME ZONE 'UTC')::date AS d,
                       COALESCE(sum(CASE WHEN prev_ts IS NOT NULL THEN
                           6371.0088 * 2 * asin(sqrt(
                               power(sin(radians((lat - prev_lat) / 2)), 2) +
                               cos(radians(prev_lat)) * cos(radians(lat)) *
                               power(sin(radians((lon - prev_lon) / 2)), 2)))) ELSE 0 END), 0) AS distance_km,
                       (count(*) FILTER (WHERE speed_kmh < 3) * 10)::int AS stop_seconds,
                       (count(*) FILTER (WHERE speed_kmh > 80))::int AS overspeed_count,
                       count(*)::int AS point_count,
                       max(speed_kmh) AS max_speed_kmh
                FROM src GROUP BY 1 ORDER BY 1
                """
            ),
            {"vid": vehicle_id, "start": start_utc, "end": end_utc},
        )
        .mappings()
        .all()
    )
    days = [
        {
            "stat_date": r["d"].isoformat(),
            "distance_km": float(r["distance_km"]),
            "stop_seconds": int(r["stop_seconds"]),
            "overspeed_count": int(r["overspeed_count"]),
            "point_count": int(r["point_count"]),
            "max_speed_kmh": None if r["max_speed_kmh"] is None else float(r["max_speed_kmh"]),
        }
        for r in rows
    ]
    return {
        "vehicle_id": vehicle_id,
        "from_date": from_date.isoformat(),
        "to_date": to_date.isoformat(),
        "days": days,
    }


def encode_cursor(ts: datetime, point_id: int) -> str:
    raw = json.dumps({"ts": iso(ts), "id": int(point_id)}).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
