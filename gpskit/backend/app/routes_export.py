"""轨迹导出（优化版：先统计行数并按上限拒绝，再以服务端游标流式输出）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from . import query_export, services
from .config import get_settings
from .db import get_session
from .deps import AuthContext, ensure_fleet_access, require_key
from .errors import AppError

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
    settings = get_settings()
    rows = query_export.count_export_rows(session, vehicle_id, window_start, window_end)
    if rows > settings.export_max_points:
        raise AppError(
            "EXPORT_LIMIT_EXCEEDED",
            f"导出点数 {rows} 超过上限 {settings.export_max_points}，请缩小时间窗",
            413,
            {"limit": settings.export_max_points, "rows": rows},
        )
    return StreamingResponse(
        query_export.iter_export_lines(session, vehicle_id, window_start, window_end),
        media_type="application/x-ndjson",
        headers={"Content-Disposition": f'attachment; filename="trajectory-{vehicle_id}.ndjson"'},
    )
