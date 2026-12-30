"""车辆列表单查询与最新位置 upsert。"""
from __future__ import annotations

from typing import Any

import psycopg
from sqlalchemy import text
from sqlalchemy.orm import Session

from .config import get_settings
from .errors import AppError
from .services import iso, point_dict, vehicle_row


def _latest_dict(ts: Any, lat: Any, lon: Any, speed: Any) -> dict[str, Any] | None:
    if ts is None:
        return None
    return {"ts": iso(ts), "lat": float(lat), "lon": float(lon), "speed_kmh": float(speed)}


def _psycopg_dsn() -> str:
    url = get_settings().database_url
    if not url:
        raise RuntimeError("未设置 GPSKIT_DATABASE_URL（或 DATABASE_URL），无法连接 PostgreSQL")
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


def list_vehicles(session: Session, *, fleet: str, limit: int, offset: int) -> dict[str, Any]:
    """车辆列表用原生 psycopg 执行单条 SQL（不经过 SQLAlchemy 引擎/事件）。"""
    settings = get_settings()
    with psycopg.connect(_psycopg_dsn()) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT v.id, v.plate_no, v.driver_name, v.fleet, v.model,
                       lp.ts AS latest_ts, lp.lat, lp.lon, lp.speed_kmh,
                       (lp.ts IS NOT NULL AND lp.ts >= now() - (%s * interval '1 second')) AS online,
                       count(*) OVER() AS total
                FROM vehicles v
                LEFT JOIN vehicle_latest_positions lp ON lp.vehicle_id = v.id
                WHERE (%s = '*' OR v.fleet = %s)
                ORDER BY v.id
                LIMIT %s OFFSET %s
                """,
                (settings.offline_after_seconds, fleet, fleet, limit, offset),
            )
            rows = cur.fetchall()
    items = [
        {
            "id": int(row[0]),
            "plate_no": row[1],
            "driver_name": row[2],
            "fleet": row[3],
            "model": row[4],
            "online": bool(row[9]),
            "latest": _latest_dict(row[5], row[6], row[7], row[8]),
        }
        for row in rows
    ]
    total = int(rows[0][10]) if rows else 0
    return {"items": items, "total": total, "limit": limit, "offset": offset}


def vehicle_detail(session: Session, vehicle_id: int) -> dict[str, Any]:
    settings = get_settings()
    row = (
        session.execute(
            text(
                """
                SELECT v.id, v.plate_no, v.driver_name, v.driver_phone, v.fleet, v.model,
                       lp.ts AS latest_ts, lp.lat, lp.lon, lp.speed_kmh,
                       (lp.ts IS NOT NULL AND lp.ts >= now() - (:offline * interval '1 second')) AS online
                FROM vehicles v
                LEFT JOIN vehicle_latest_positions lp ON lp.vehicle_id = v.id
                WHERE v.id = :vid
                """
            ),
            {"vid": vehicle_id, "offline": settings.offline_after_seconds},
        )
        .mappings()
        .first()
    )
    if row is None:
        raise AppError("VEHICLE_NOT_FOUND", "车辆不存在", 404)
    return {
        "id": int(row["id"]),
        "plate_no": row["plate_no"],
        "driver_name": row["driver_name"],
        "driver_phone": row["driver_phone"],
        "fleet": row["fleet"],
        "model": row["model"],
        "online": bool(row["online"]),
        "latest": _latest_dict(row["latest_ts"], row["lat"], row["lon"], row["speed_kmh"]),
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
    session.execute(
        text(
            "INSERT INTO vehicle_latest_positions (vehicle_id, ts, lat, lon, speed_kmh, updated_at) "
            "VALUES (:vid, :ts, :lat, :lon, :speed, now()) "
            "ON CONFLICT (vehicle_id) DO UPDATE SET ts = EXCLUDED.ts, lat = EXCLUDED.lat, "
            "lon = EXCLUDED.lon, speed_kmh = EXCLUDED.speed_kmh, updated_at = now() "
            "WHERE EXCLUDED.ts >= vehicle_latest_positions.ts"
        ),
        {
            "vid": vehicle_id,
            "ts": payload.ts,
            "lat": payload.lat,
            "lon": payload.lon,
            "speed": payload.speed_kmh,
        },
    )
    session.commit()
    latest = (
        session.execute(
            text(
                "SELECT ts, lat, lon, speed_kmh FROM vehicle_latest_positions WHERE vehicle_id = :vid"
            ),
            {"vid": vehicle_id},
        )
        .mappings()
        .first()
    )
    settings = get_settings()
    online = False
    if latest is not None:
        online = (
            session.execute(
                text(
                    "SELECT (:ts >= now() - (:offline * interval '1 second'))"
                ),
                {"ts": latest["ts"], "offline": settings.offline_after_seconds},
            ).scalar_one()
        )
    return {
        "vehicle_id": vehicle_id,
        "point": point_dict(inserted),
        "latest": _latest_dict(
            latest["ts"] if latest else None,
            latest["lat"] if latest else None,
            latest["lon"] if latest else None,
            latest["speed_kmh"] if latest else None,
        ),
        "online": bool(online),
    }
