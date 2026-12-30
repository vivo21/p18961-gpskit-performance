"""流式轨迹导出：先用索引统计行数，再以服务端游标分批产出 NDJSON。"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Iterator

from sqlalchemy import text
from sqlalchemy.orm import Session

from .services import iso


def count_export_rows(session: Session, vehicle_id: int, start: datetime, end: datetime) -> int:
    return int(
        session.execute(
            text(
                "SELECT count(*) FROM trajectory_points "
                "WHERE vehicle_id = :vid AND ts >= :start AND ts <= :end"
            ),
            {"vid": vehicle_id, "start": start, "end": end},
        ).scalar_one()
    )


def iter_export_lines(
    session: Session, vehicle_id: int, start: datetime, end: datetime, batch_size: int = 1000
) -> Iterator[bytes]:
    result = session.execute(
        text(
            "SELECT id, ts, lat, lon, speed_kmh, heading, mileage_km FROM trajectory_points "
            "WHERE vehicle_id = :vid AND ts >= :start AND ts <= :end ORDER BY ts, id"
        ),
        {"vid": vehicle_id, "start": start, "end": end},
        execution_options={"stream_results": True, "yield_per": batch_size},
    )
    for row in result:
        line = json.dumps(
            {
                "id": int(row[0]),
                "ts": iso(row[1]),
                "lat": float(row[2]),
                "lon": float(row[3]),
                "speed_kmh": float(row[4]),
                "heading": None if row[5] is None else float(row[5]),
                "mileage_km": None if row[6] is None else float(row[6]),
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )
        yield (line + "\n").encode("utf-8")
