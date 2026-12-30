"""按车按日日汇总。"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from . import services
from .config import get_settings
from .db import get_session
from .deps import AuthContext, ensure_fleet_access, require_key, require_write
from .errors import AppError
from .schemas import RecomputeRequest

router = APIRouter(prefix="/api/vehicles", tags=["summary"])


def _resolve_dates(from_date: date | None, to_date: date | None) -> tuple[date, date]:
    settings = get_settings()
    today = datetime.now(ZoneInfo(settings.tz_name)).date()
    end = to_date or today
    start = from_date or (end - timedelta(days=6))
    if start > end:
        raise AppError("INVALID_RANGE", "from_date 不能晚于 to_date", 422)
    if (end - start).days > 366:
        raise AppError("INVALID_RANGE", "日期范围不能超过 366 天", 422)
    return start, end


@router.get("/{vehicle_id}/summary")
def get_summary(
    vehicle_id: int,
    from_date: date | None = Query(None),
    to_date: date | None = Query(None),
    ctx: AuthContext = Depends(require_key),
    session: Session = Depends(get_session),
):
    row = services.vehicle_row(session, vehicle_id)
    ensure_fleet_access(ctx, row)
    start, end = _resolve_dates(from_date, to_date)
    return services.summary_naive(session, vehicle_id, start, end)


@router.post("/{vehicle_id}/summary/recompute")
def recompute_summary(
    vehicle_id: int,
    payload: RecomputeRequest,
    ctx: AuthContext = Depends(require_write),
    session: Session = Depends(get_session),
):
    row = services.vehicle_row(session, vehicle_id)
    ensure_fleet_access(ctx, row)
    start, end = _resolve_dates(payload.from_date, payload.to_date)
    # 初始实现：日汇总在查询时实时计算，没有增量重算命令。
    raise AppError("NOT_IMPLEMENTED", "日汇总增量重算尚未实现", 501, {"from_date": start.isoformat()})
