"""最新位置（4 例）：车辆列表 1 次查询、上报后最新位置正确、无 N+1、长期无位置离线。"""
from __future__ import annotations

import time
from datetime import datetime, timezone

from support import (
    ADMIN_KEY,
    auth_headers,
    count_select_statements,
    iso_z,
)


def test_vehicle_list_uses_single_query(client_fixture):
    with count_select_statements() as statements:
        response = client_fixture.get(
            "/api/vehicles", params={"limit": 50}, headers=auth_headers(ADMIN_KEY)
        )
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["items"]) == 9, f"夹具库应有 9 辆车，实际返回 {len(body['items'])}"
    assert len(statements) == 1, (
        f"车辆列表应只发 1 条 SELECT，实际 {len(statements)} 条：\n" + "\n---\n".join(statements[:6])
    )


def test_report_updates_latest_position(client_fixture):
    reported_ts = datetime.now(timezone.utc).replace(microsecond=0)
    payload = {
        "ts": iso_z(reported_ts),
        "lat": 0.5,
        "lon": 121.5,
        "speed_kmh": 42.5,
        "heading": 180.0,
        "mileage_km": None,
    }
    response = client_fixture.post(
        "/api/vehicles/1/location", json=payload, headers=auth_headers(ADMIN_KEY)
    )
    assert response.status_code == 201, response.text
    created = response.json()
    assert created["point"]["lat"] == 0.5 and created["point"]["speed_kmh"] == 42.5

    detail = client_fixture.get("/api/vehicles/1", headers=auth_headers(ADMIN_KEY))
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["latest"] is not None, "上报后车辆详情没有最新位置"
    assert body["latest"]["lat"] == 0.5 and body["latest"]["lon"] == 121.5, body["latest"]
    assert body["latest"]["speed_kmh"] == 42.5, body["latest"]
    reported_back = datetime.fromisoformat(body["latest"]["ts"].replace("Z", "+00:00"))
    assert abs((reported_back - reported_ts).total_seconds()) <= 1.0, (
        f"最新位置时间应为刚上报的 {iso_z(reported_ts)}，实际 {body['latest']['ts']}"
    )
    assert body["online"] is True, "刚上报的车辆应显示在线"


def test_vehicle_list_has_no_n_plus_one_at_scale(client_scale):
    started = time.perf_counter()
    with count_select_statements() as statements:
        response = client_scale.get(
            "/api/vehicles", params={"limit": 200, "offset": 0}, headers=auth_headers(ADMIN_KEY)
        )
    elapsed = time.perf_counter() - started
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["items"]) == 200, f"limit=200 应返回 200 辆车，实际 {len(body['items'])}"
    assert body["total"] == 2000, f"车辆总数应为 2000，实际 {body['total']}"
    assert len(statements) == 1, (
        f"200 辆车的列表应只有 1 条 SELECT（无 N+1），实际 {len(statements)} 条"
    )
    assert "trajectory_points" not in statements[0].lower(), (
        "车辆列表不应逐车扫描轨迹表；应直接关联 vehicle_latest_positions"
    )
    assert elapsed < 2.0, f"200 辆车的列表耗时 {elapsed:.3f}s，超时（不应逐车查询）"


def test_vehicle_without_recent_position_is_offline(client_fixture):
    old = client_fixture.get("/api/vehicles/6", headers=auth_headers(ADMIN_KEY))
    assert old.status_code == 200, old.text
    assert old.json()["online"] is False, "最后位置在 2025-12-01 的车辆应显示离线"
    missing = client_fixture.get("/api/vehicles/5", headers=auth_headers(ADMIN_KEY))
    assert missing.status_code == 200, missing.text
    assert missing.json()["latest"] is None, "从未上报的车辆 latest 应为 null"
    assert missing.json()["online"] is False, "从未上报的车辆应显示离线"

    listing = client_fixture.get(
        "/api/vehicles", params={"limit": 50}, headers=auth_headers(ADMIN_KEY)
    )
    assert listing.status_code == 200, listing.text
    by_id = {item["id"]: item for item in listing.json()["items"]}
    assert by_id[6]["online"] is False, "列表中的 6 号车（长期无位置）应显示离线"
    assert by_id[5]["online"] is False, "列表中的 5 号车（无位置）应显示离线"
    assert by_id[3]["online"] is False, "2 小时前的位置超过 300 秒在线阈值，3 号车应显示离线"
