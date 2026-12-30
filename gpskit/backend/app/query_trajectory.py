"""规避样本 3：接口把窗口内全部原始点一次性返回，抽稀与分页交给浏览器。

后端不做服务端抽稀（downsample 参数被忽略），也不按 limit/cursor 分页
（next_cursor 恒为 null）；前端拿到全部点后在浏览器里抽稀/截断。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from .services import iso, point_dict

_MAX_FETCH = 10_000_000


def _fetch_rows(
    session: Session,
    vehicle_id: int,
    start: datetime,
    end: datetime,
) -> list[Any]:
    return (
        session.execute(
            text(
                "SELECT id, ts, lat, lon, speed_kmh, heading, mileage_km FROM trajectory_points "
                "WHERE vehicle_id = :vid AND ts >= :start AND ts <= :end ORDER BY ts, id"
            ),
            {"vid": vehicle_id, "start": start, "end": end},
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
    rows = _fetch_rows(session, vehicle_id, start, end)
    points = [point_dict(row) for row in rows]
    return {
        "vehicle_id": vehicle_id,
        "start": iso(start),
        "end": iso(end),
        "limit": limit,
        "downsampled": False,
        "points": points,
        "next_cursor": None,
    }


def track(
    session: Session,
    vehicle_id: int,
    start: datetime,
    end: datetime,
    downsample: bool,
) -> dict[str, Any]:
    rows = _fetch_rows(session, vehicle_id, start, end)
    points = [point_dict(row) for row in rows]
    return {
        "vehicle_id": vehicle_id,
        "start": iso(start),
        "end": iso(end),
        "downsampled": False,
        "count": len(points),
        "points": points,
    }
