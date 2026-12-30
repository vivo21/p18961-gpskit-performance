"""Pydantic v2 请求模型。"""
from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, Field, field_validator


class LocationReport(BaseModel):
    ts: datetime
    lat: float = Field(ge=-90.0, le=90.0)
    lon: float = Field(ge=-180.0, le=180.0)
    speed_kmh: float = Field(ge=0.0, le=400.0)
    heading: float | None = Field(default=None, ge=0.0, le=360.0)
    mileage_km: float | None = Field(default=None, ge=0.0)

    @field_validator("ts")
    @classmethod
    def ts_must_be_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("ts 必须携带时区偏移（例如 2026-03-05T08:00:00Z）")
        return value


class RecomputeRequest(BaseModel):
    from_date: date
    to_date: date
