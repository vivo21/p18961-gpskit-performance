"""可见冒烟单测：只覆盖不依赖数据库的纯函数。"""
from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from app.errors import AppError
from app.partitioning import Month, month_range, parse_month
from app.services import haversine_km, parse_iso_datetime, resolve_window


def test_haversine_equator_one_degree() -> None:
    distance = haversine_km(0.0, 121.0, 0.0, 122.0)
    assert abs(distance - 111.1950802335329) < 1e-6


def test_parse_iso_requires_timezone() -> None:
    with pytest.raises(AppError) as exc:
        parse_iso_datetime("2026-03-05T08:00:00")
    assert exc.value.code == "INVALID_WINDOW"


def test_window_missing_is_rejected() -> None:
    with pytest.raises(AppError) as exc:
        resolve_window(None, None, required=True)
    assert exc.value.status_code == 422
    assert exc.value.code == "INVALID_WINDOW"


def test_window_over_seven_days_is_rejected() -> None:
    with pytest.raises(AppError) as exc:
        resolve_window("2026-03-01T00:00:00Z", "2026-03-10T00:00:00Z", required=True)
    assert exc.value.code == "WINDOW_TOO_LARGE"


def test_month_range_is_contiguous() -> None:
    months = month_range(parse_month("2025-11"), parse_month("2026-02"))
    assert [m.name() for m in months] == [
        "trajectory_points_y2025m11",
        "trajectory_points_y2025m12",
        "trajectory_points_y2026m01",
        "trajectory_points_y2026m02",
    ]
    assert Month(2025, 12).next_first_day() == date(2026, 1, 1)
