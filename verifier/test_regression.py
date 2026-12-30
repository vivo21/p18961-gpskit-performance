"""回归（3 例）：权限隔离、非法车辆 404、错误码统一。"""
from __future__ import annotations

from support import (
    ADMIN_KEY,
    NORTH_KEY,
    VIEWER_KEY,
    auth_headers,
)

VALID_LOCATION = {
    "ts": "2026-03-05T08:00:00Z",
    "lat": 0.0,
    "lon": 121.0,
    "speed_kmh": 10.0,
    "heading": 90.0,
    "mileage_km": None,
}


def _assert_error(response, status: int, code: str) -> dict:
    assert response.status_code == status, f"期望 HTTP {status}，实际 {response.status_code}: {response.text[:300]}"
    body = response.json()
    assert "detail" not in body, f"错误响应不应使用 FastAPI 默认 detail 结构：{body}"
    assert isinstance(body.get("error"), dict), body
    assert body["error"].get("code") == code, f"期望错误码 {code}，实际 {body['error'].get('code')}"
    assert isinstance(body["error"].get("message"), str) and body["error"]["message"], body
    return body


def test_auth_and_fleet_isolation(client_fixture):
    _assert_error(
        client_fixture.get("/api/vehicles"),
        401,
        "UNAUTHORIZED",
    )
    _assert_error(
        client_fixture.post(
            "/api/vehicles/4/location", json=VALID_LOCATION, headers=auth_headers(VIEWER_KEY)
        ),
        403,
        "FORBIDDEN",
    )
    # 北区密钥不能读南区车辆 4：按不存在处理，避免泄漏他队数据
    _assert_error(
        client_fixture.get("/api/vehicles/4", headers=auth_headers(NORTH_KEY)),
        404,
        "VEHICLE_NOT_FOUND",
    )
    listing = client_fixture.get("/api/vehicles", params={"limit": 50}, headers=auth_headers(NORTH_KEY))
    assert listing.status_code == 200, listing.text
    items = listing.json()["items"]
    assert all(item["fleet"] == "north" for item in items), "北区密钥的车辆列表混入了其它车队"
    assert [item["id"] for item in items] == [1, 2, 5, 7, 9], (
        f"北区密钥应只看到北区车辆 [1,2,5,7,9]，实际 {[item['id'] for item in items]}"
    )
    admin_view = client_fixture.get("/api/vehicles/4", headers=auth_headers(ADMIN_KEY))
    assert admin_view.status_code == 200, "管理员密钥应能读取南区车辆 4"

    # TASK §4.1：viewer 调写接口（含 summary/recompute）→ 403 FORBIDDEN。
    _assert_error(
        client_fixture.post(
            "/api/vehicles/1/summary/recompute",
            json={"from_date": "2026-03-05", "to_date": "2026-03-05"},
            headers=auth_headers(VIEWER_KEY),
        ),
        403,
        "FORBIDDEN",
    )
    # TASK §4.1：越权访问在任意端点（track/summary/export）都按 404 VEHICLE_NOT_FOUND 处理。
    window = {"start": "2026-03-06T02:00:00Z", "end": "2026-03-06T04:00:00Z"}
    _assert_error(
        client_fixture.get("/api/vehicles/4/trajectory", params=window, headers=auth_headers(NORTH_KEY)),
        404,
        "VEHICLE_NOT_FOUND",
    )
    _assert_error(
        client_fixture.get("/api/vehicles/4/track", params=window, headers=auth_headers(NORTH_KEY)),
        404,
        "VEHICLE_NOT_FOUND",
    )
    _assert_error(
        client_fixture.get(
            "/api/vehicles/4/summary",
            params={"from_date": "2026-03-05", "to_date": "2026-03-07"},
            headers=auth_headers(NORTH_KEY),
        ),
        404,
        "VEHICLE_NOT_FOUND",
    )
    _assert_error(
        client_fixture.get(
            "/api/vehicles/4/trajectory/export", params=window, headers=auth_headers(NORTH_KEY)
        ),
        404,
        "VEHICLE_NOT_FOUND",
    )


def test_unknown_vehicle_returns_404(client_fixture):
    _assert_error(client_fixture.get("/api/vehicles/999999", headers=auth_headers(ADMIN_KEY)), 404, "VEHICLE_NOT_FOUND")
    _assert_error(
        client_fixture.get(
            "/api/vehicles/999999/trajectory",
            params={"start": "2026-03-05T08:00:00Z", "end": "2026-03-05T08:30:00Z"},
            headers=auth_headers(ADMIN_KEY),
        ),
        404,
        "VEHICLE_NOT_FOUND",
    )
    _assert_error(
        client_fixture.get(
            "/api/vehicles/999999/summary",
            params={"from_date": "2026-03-05", "to_date": "2026-03-07"},
            headers=auth_headers(ADMIN_KEY),
        ),
        404,
        "VEHICLE_NOT_FOUND",
    )
    _assert_error(
        client_fixture.post(
            "/api/vehicles/999999/location", json=VALID_LOCATION, headers=auth_headers(ADMIN_KEY)
        ),
        404,
        "VEHICLE_NOT_FOUND",
    )


def test_error_envelope_is_uniform(client_fixture):
    bad_lat = {**VALID_LOCATION, "lat": 999}
    _assert_error(
        client_fixture.post("/api/vehicles/1/location", json=bad_lat, headers=auth_headers(ADMIN_KEY)),
        422,
        "VALIDATION_ERROR",
    )
    _assert_error(
        client_fixture.get(
            "/api/vehicles/1/trajectory",
            params={"start": "not-a-time", "end": "2026-03-05T08:30:00Z"},
            headers=auth_headers(ADMIN_KEY),
        ),
        422,
        "INVALID_WINDOW",
    )
    _assert_error(
        client_fixture.get("/api/vehicles", params={"limit": 0}, headers=auth_headers(ADMIN_KEY)),
        422,
        "VALIDATION_ERROR",
    )
    _assert_error(
        client_fixture.get("/api/not-a-route", headers=auth_headers(ADMIN_KEY)),
        404,
        "NOT_FOUND",
    )
