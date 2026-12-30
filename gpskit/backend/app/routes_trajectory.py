"""轨迹查询与地图抽稀。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from . import services
from .config import get_settings
from .db import get_session
from .deps import AuthContext, ensure_fleet_access, require_key

router = APIRouter(prefix="/api/vehicles", tags=["trajectory"])


@router.get("/{vehicle_id}/trajectory")
def get_trajectory(
    vehicle_id: int,
    start: str | None = Query(None),
    end: str | None = Query(None),
    cursor: str | None = Query(None),
    limit: int | None = Query(None, ge=1, le=2000),
    downsample: bool = Query(False),
    ctx: AuthContext = Depends(require_key),
    session: Session = Depends(get_session),
):
    row = services.vehicle_row(session, vehicle_id)
    ensure_fleet_access(ctx, row)
    settings = get_settings()
    effective_limit = limit or settings.trajectory_default_limit
    if effective_limit > settings.trajectory_max_limit:
        from .errors import AppError

        raise AppError(
            "VALIDATION_ERROR",
            f"limit 不能超过 {settings.trajectory_max_limit}",
            422,
        )
    window_start, window_end = services.resolve_window(start, end, required=True)
    return services.trajectory_page(
        session,
        vehicle_id,
        window_start,
        window_end,
        cursor,
        effective_limit,
        downsample,
    )


@router.get("/{vehicle_id}/track")
def get_track(
    vehicle_id: int,
    start: str | None = Query(None),
    end: str | None = Query(None),
    downsample: bool = Query(True),
    ctx: AuthContext = Depends(require_key),
    session: Session = Depends(get_session),
):
    row = services.vehicle_row(session, vehicle_id)
    ensure_fleet_access(ctx, row)
    window_start, window_end = services.resolve_window(start, end, required=False)
    return services.track(session, vehicle_id, window_start, window_end, downsample)
