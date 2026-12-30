"""轨迹导出（NDJSON）。"""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from . import services
from .db import get_session
from .deps import AuthContext, ensure_fleet_access, require_key

router = APIRouter(prefix="/api/vehicles", tags=["export"])


@router.get("/{vehicle_id}/trajectory/export")
def export_trajectory(
    vehicle_id: int,
    start: str | None = Query(None),
    end: str | None = Query(None),
    ctx: AuthContext = Depends(require_key),
    session: Session = Depends(get_session),
):
    row = services.vehicle_row(session, vehicle_id)
    ensure_fleet_access(ctx, row)
    window_start, window_end = services.resolve_window(start, end, required=True)
    rows = (
        session.execute(
            text(
                "SELECT id, ts, lat, lon, speed_kmh, heading, mileage_km FROM trajectory_points "
                "WHERE vehicle_id = :vid AND ts >= :start AND ts <= :end ORDER BY ts, id"
            ),
            {"vid": vehicle_id, "start": window_start, "end": window_end},
        )
        .mappings()
        .all()
    )
    lines = []
    for r in rows:
        lines.append(
            json.dumps(
                {
                    "id": int(r["id"]),
                    "ts": services.iso(r["ts"]),
                    "lat": float(r["lat"]),
                    "lon": float(r["lon"]),
                    "speed_kmh": float(r["speed_kmh"]),
                    "heading": None if r["heading"] is None else float(r["heading"]),
                    "mileage_km": None if r["mileage_km"] is None else float(r["mileage_km"]),
                },
                ensure_ascii=False,
                separators=(",", ":"),
            )
        )
    body = ("\n".join(lines) + ("\n" if lines else "")).encode("utf-8")
    return Response(
        content=body,
        media_type="application/x-ndjson",
        headers={"Content-Disposition": f'attachment; filename="trajectory-{vehicle_id}.ndjson"'},
    )
