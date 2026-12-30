"""车辆列表、详情与位置上报（优化版：列表单查询 + 最新位置 upsert）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from . import query_latest, services
from .db import get_session
from .deps import AuthContext, ensure_fleet_access, require_key, require_write
from .schemas import LocationReport

router = APIRouter(prefix="/api/vehicles", tags=["vehicles"])


@router.get("")
def list_vehicles(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    fleet: str | None = Query(None, min_length=1, max_length=16),
    ctx: AuthContext = Depends(require_key),
    session: Session = Depends(get_session),
):
    effective_fleet = ctx.fleet if ctx.fleet != "*" else (fleet or "*")
    return query_latest.list_vehicles(session, fleet=effective_fleet, limit=limit, offset=offset)


@router.get("/{vehicle_id}")
def get_vehicle(
    vehicle_id: int,
    ctx: AuthContext = Depends(require_key),
    session: Session = Depends(get_session),
):
    row = services.vehicle_row(session, vehicle_id)
    ensure_fleet_access(ctx, row)
    return query_latest.vehicle_detail(session, vehicle_id)


@router.post("/{vehicle_id}/location", status_code=201)
def report_location(
    vehicle_id: int,
    payload: LocationReport,
    ctx: AuthContext = Depends(require_write),
    session: Session = Depends(get_session),
):
    row = services.vehicle_row(session, vehicle_id)
    ensure_fleet_access(ctx, row)
    return query_latest.report_location(session, vehicle_id, payload)
