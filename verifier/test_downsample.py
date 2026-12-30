"""服务端降采样（5 例）：点数=窗口分钟数+首尾、里程误差≤2%、停留点保留、最高速点保留、可关闭。"""
from __future__ import annotations

from datetime import datetime, timezone

from support import (
    ADMIN_KEY,
    TRACK_DOWNSAMPLED_POINTS,
    TRACK_FULL_KM,
    TRACK_FULL_POINTS,
    TRACK_MAX_SPEED_OFFSET,
    TRACK_ZERO_SPEED_OFFSETS,
    auth_headers,
    haversine_km,
)

START = "2026-03-05T08:00:00Z"
END = "2026-03-05T08:30:00Z"
START_DT = datetime(2026, 3, 5, 8, 0, 0, tzinfo=timezone.utc)


def _track(client, downsample: bool) -> dict:
    response = client.get(
        "/api/vehicles/1/track",
        params={"start": START, "end": END, "downsample": "true" if downsample else "false"},
        headers=auth_headers(ADMIN_KEY),
    )
    assert response.status_code == 200, response.text
    return response.json()


def _offset_seconds(point: dict) -> int:
    ts = datetime.fromisoformat(point["ts"].replace("Z", "+00:00"))
    return int(round((ts - START_DT).total_seconds()))


def test_downsampled_point_count_equals_window_minutes_plus_endpoints(client_fixture):
    body = _track(client_fixture, True)
    points = body["points"]
    assert body.get("downsampled") is True, "downsample=true 时响应应声明 downsampled=true"
    assert len(points) == TRACK_DOWNSAMPLED_POINTS, (
        f"30 分钟窗口按 1 分钟抽稀应为 30+2=32 个点，实际 {len(points)} 个"
    )
    assert _offset_seconds(points[0]) == 0, "第一个点必须是窗口内首个原始点"
    assert _offset_seconds(points[-1]) == 1800, "最后一个点必须是窗口内最后一个原始点"


def test_downsampled_mileage_error_within_two_percent(client_fixture):
    body = _track(client_fixture, True)
    points = body["points"]
    assert len(points) >= 2
    downsampled_km = sum(
        haversine_km(a["lat"], a["lon"], b["lat"], b["lon"]) for a, b in zip(points, points[1:])
    )
    assert abs(downsampled_km - TRACK_FULL_KM) <= 1e-6 or abs(downsampled_km - TRACK_FULL_KM) / TRACK_FULL_KM <= 0.02
    error = abs(downsampled_km - TRACK_FULL_KM) / TRACK_FULL_KM
    assert error <= 0.02, f"抽稀后里程 {downsampled_km:.6f} 与原始 {TRACK_FULL_KM:.6f} 误差 {error:.4%} 超过 2%"


def test_downsampled_keeps_stop_points(client_fixture):
    body = _track(client_fixture, True)
    points = body["points"]
    assert len(points) == TRACK_DOWNSAMPLED_POINTS, (
        f"抽稀后总点数应为 32，实际 {len(points)}（实时返回全部原始点说明未做服务端抽稀）"
    )
    zero_offsets = [_offset_seconds(p) for p in points if p["speed_kmh"] == 0.0]
    assert zero_offsets == TRACK_ZERO_SPEED_OFFSETS, (
        f"5 分钟停留（08:10:00-08:15:00）应保留每分钟一个零速点 {TRACK_ZERO_SPEED_OFFSETS}，实际 {zero_offsets}"
    )


def test_downsampled_keeps_highest_speed_point(client_fixture):
    body = _track(client_fixture, True)
    points = body["points"]
    assert len(points) == TRACK_DOWNSAMPLED_POINTS, (
        f"抽稀后总点数应为 32，实际 {len(points)}"
    )
    best = max(points, key=lambda p: p["speed_kmh"])
    assert best["speed_kmh"] == 88.8, f"最高速应为 88.8，实际抽稀结果最高 {best['speed_kmh']}"
    assert _offset_seconds(best) == TRACK_MAX_SPEED_OFFSET, (
        f"最高速点应在 08:22:10（偏移 1330 秒），实际偏移 {_offset_seconds(best)} 秒"
    )


def test_downsample_can_be_disabled_to_get_raw_points(client_fixture):
    downsampled = _track(client_fixture, True)
    assert len(downsampled["points"]) == TRACK_DOWNSAMPLED_POINTS, (
        f"downsample=true 应为 32 个点，实际 {len(downsampled['points'])}"
    )
    raw = _track(client_fixture, False)
    points = raw["points"]
    assert raw.get("downsampled") is False, "downsample=false 时响应应声明 downsampled=false"
    assert len(points) == TRACK_FULL_POINTS, f"关闭抽稀后应返回全部 181 个原始点，实际 {len(points)}"
    assert [p["id"] for p in points] == list(range(1_000_000, 1_000_000 + TRACK_FULL_POINTS)), (
        "关闭抽稀后应按时间顺序返回窗口内全部原始点"
    )
