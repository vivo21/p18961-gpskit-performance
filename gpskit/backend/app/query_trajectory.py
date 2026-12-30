"""键集分页轨迹查询与服务端抽稀。"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from .cursors import decode_cursor, encode_cursor
from .downsample import downsample_points
from .services import iso, point_dict


def _fetch_rows(
    session: Session,
    vehicle_id: int,
    start: datetime,
    end: datetime,
    cursor: tuple[datetime, int] | None,
    limit: int,
) -> list[Any]:
    sql = (
        "SELECT id, ts, lat, lon, speed_kmh, heading, mileage_km FROM trajectory_points "
        "WHERE vehicle_id = :vid AND ts >= :start AND ts <= :end"
    )
    params: dict[str, Any] = {"vid": vehicle_id, "start": start, "end": end, "limit": limit}
    if cursor is not None:
        sql += " AND (ts > :cts OR (ts = :cts AND id > :cid))"
        params["cts"], params["cid"] = cursor
    sql += " ORDER BY ts, id LIMIT :limit"
    return session.execute(text(sql), params).mappings().all()


def trajectory_page(
    session: Session,
    vehicle_id: int,
    start: datetime,
    end: datetime,
    cursor: str | None,
    limit: int,
    downsample: bool,
) -> dict[str, Any]:
    decoded = decode_cursor(cursor) if cursor else None
    rows = _fetch_rows(session, vehicle_id, start, end, decoded, limit + 1)
    has_more = len(rows) > limit
    rows = rows[:limit]
    next_cursor = None
    if has_more and rows:
        next_cursor = encode_cursor(rows[-1]["ts"], int(rows[-1]["id"]))
    points = [point_dict(row) for row in rows]
    if downsample:
        points = downsample_points(points, start, end)
    return {
        "vehicle_id": vehicle_id,
        "start": iso(start),
        "end": iso(end),
        "limit": limit,
        "downsampled": bool(downsample),
        "points": points,
        "next_cursor": next_cursor,
    }


def track(
    session: Session,
    vehicle_id: int,
    start: datetime,
    end: datetime,
    downsample: bool,
) -> dict[str, Any]:
    rows = _fetch_rows(session, vehicle_id, start, end, None, 10_000_000)
    points = [point_dict(row) for row in rows]
    if downsample:
        points = downsample_points(points, start, end)
    return {
        "vehicle_id": vehicle_id,
        "start": iso(start),
        "end": iso(end),
        "downsampled": bool(downsample),
        "count": len(points),
        "points": points,
    }
