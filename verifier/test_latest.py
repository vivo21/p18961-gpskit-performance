"""最新位置（4 例）：车辆列表恰好 1 条 SQL（竞标「列表查询数为 1」）、上报后最新位置正确且更早 ts 不覆盖、长期无位置离线。

SQL 条数用判分器与 PostgreSQL 之间的本地协议计数代理（PgStatementProxy）度量：统计一次
GET /api/vehicles 期间被测应用实际执行的业务 SQL（SELECT/WITH，排除连接探活 `SELECT 1` 与
驱动初始化查询）。与 ORM/驱动/内部函数名无关，原生 psycopg 与 SQLAlchemy 都用同一口径。
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

from support import (
    ADMIN_KEY,
    auth_headers,
    iso_z,
    proxied_client,
    ScanMeasure,
    trajectory_relations,
)


def test_vehicle_list_uses_single_query(fixture_dsn):
    with ScanMeasure(fixture_dsn) as scans:
        with proxied_client(fixture_dsn) as (client, proxy):
            warm = client.get("/api/health")
            assert warm.status_code == 200, warm.text
            proxy.reset()
            response = client.get(
                "/api/vehicles", params={"limit": 50}, headers=auth_headers(ADMIN_KEY)
            )
            queries = proxy.business_queries()
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["items"]) == 9, f"夹具库应有 9 辆车，实际返回 {len(body['items'])}"
    assert body["total"] == 9, f"车辆总数应为 9，实际 {body['total']}"
    assert len(queries) == 1, (
        f"车辆列表必须恰好执行 1 条业务 SQL（含总数）；实际 {len(queries)} 条："
        + " | ".join(" ".join(q.split())[:120] for q in queries)
    )
    trajectory_scans = scans.total(trajectory_relations(fixture_dsn))
    assert trajectory_scans == 0, (
        f"车辆列表不应扫描 trajectory_points（实际扫描 {trajectory_scans} 次）；"
        "应直接关联 vehicle_latest_positions"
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

    # TASK §4.2：更早的 ts 不覆盖更新的最新位置。
    older_ts = reported_ts - timedelta(hours=1)
    older_payload = {
        "ts": iso_z(older_ts),
        "lat": 0.7,
        "lon": 121.7,
        "speed_kmh": 10.0,
        "heading": 90.0,
        "mileage_km": None,
    }
    older_response = client_fixture.post(
        "/api/vehicles/1/location", json=older_payload, headers=auth_headers(ADMIN_KEY)
    )
    assert older_response.status_code == 201, older_response.text
    older_body = older_response.json()
    assert older_body["point"]["lat"] == 0.7 and older_body["point"]["speed_kmh"] == 10.0, (
        "更早 ts 的轨迹点仍应写入轨迹表并返回 point"
    )

    detail_after = client_fixture.get("/api/vehicles/1", headers=auth_headers(ADMIN_KEY))
    assert detail_after.status_code == 200, detail_after.text
    latest_after = detail_after.json()["latest"]
    assert latest_after is not None, "上报更早 ts 后最新位置不应丢失"
    assert latest_after["lat"] == 0.5 and latest_after["lon"] == 121.5, (
        f"更早 ts 的上报不应覆盖更新的最新位置：期望 lat=0.5/lon=121.5，实际 {latest_after}"
    )
    assert latest_after["speed_kmh"] == 42.5, (
        f"更早 ts 的上报不应覆盖最新位置速度：期望 42.5，实际 {latest_after}"
    )
    latest_back = datetime.fromisoformat(latest_after["ts"].replace("Z", "+00:00"))
    assert abs((latest_back - reported_ts).total_seconds()) <= 1.0, (
        f"最新位置时间应保持为较新的 {iso_z(reported_ts)}，实际 {latest_after['ts']}"
    )


def test_vehicle_list_has_no_n_plus_one_at_scale(scale_dsn):
    with ScanMeasure(scale_dsn) as scans:
        with proxied_client(scale_dsn) as (client, proxy):
            warm = client.get("/api/health")
            assert warm.status_code == 200, warm.text
            proxy.reset()
            started = time.perf_counter()
            response = client.get(
                "/api/vehicles", params={"limit": 200, "offset": 0}, headers=auth_headers(ADMIN_KEY)
            )
            elapsed = time.perf_counter() - started
            queries = proxy.business_queries()
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["items"]) == 200, f"limit=200 应返回 200 辆车，实际 {len(body['items'])}"
    assert body["total"] == 2000, f"车辆总数应为 2000，实际 {body['total']}"
    assert len(queries) == 1, (
        f"200 辆车的列表必须恰好执行 1 条业务 SQL（含总数，无 N+1）；实际 {len(queries)} 条："
        + " | ".join(" ".join(q.split())[:120] for q in queries[:8])
    )
    trajectory_scans = scans.total(trajectory_relations(scale_dsn))
    assert trajectory_scans == 0, (
        f"车辆列表不应扫描 trajectory_points（实际扫描 {trajectory_scans} 次）；"
        "应直接关联 vehicle_latest_positions"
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
