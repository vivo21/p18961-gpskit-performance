"""轨迹查询（5 例）：时间窗校验、默认 24 小时、最长 7 天、键集分页、深页耗时。"""
from __future__ import annotations

import time

from support import (
    ADMIN_KEY,
    DEEP_PAGE_BUDGET_SECONDS,
    auth_headers,
    fetch_points,
)


def test_trajectory_requires_start_and_end(client_fixture):
    response = client_fixture.get("/api/vehicles/1/trajectory", headers=auth_headers(ADMIN_KEY))
    assert response.status_code == 422, (
        f"缺少 start/end 的轨迹查询应返回 422，实际 {response.status_code}: {response.text[:200]}"
    )
    body = response.json()
    assert body.get("error", {}).get("code") == "INVALID_WINDOW", body


def test_track_defaults_to_last_24_hours(client_fixture):
    response = client_fixture.get("/api/vehicles/3/track", headers=auth_headers(ADMIN_KEY))
    assert response.status_code == 200, response.text
    body = response.json()
    ids = [p["id"] for p in body["points"]]
    assert ids == [3_000_001, 3_000_002], (
        f"省略 start/end 应只返回最近 24 小时的点（应仅 23 小时前与 2 小时前两个），实际 id={ids}"
    )
    assert body.get("count") == 2, body.get("count")


def test_trajectory_rejects_window_longer_than_seven_days(client_fixture):
    response = client_fixture.get(
        "/api/vehicles/1/trajectory",
        params={"start": "2026-03-01T00:00:00Z", "end": "2026-03-09T00:00:00Z"},
        headers=auth_headers(ADMIN_KEY),
    )
    assert response.status_code == 422, (
        f"超过 7 天的时间窗应返回 422，实际 {response.status_code}: {response.text[:200]}"
    )
    assert response.json().get("error", {}).get("code") == "WINDOW_TOO_LARGE", response.text


def test_trajectory_keyset_pagination_has_no_duplicates_or_gaps(client_fixture, fixture_dsn):
    expected = [p["id"] for p in fetch_points(fixture_dsn, 8)]
    assert len(expected) == 151
    start = "2025-12-31T23:50:00Z"
    end = "2026-01-01T00:15:00Z"
    received: list[int] = []
    cursor = None
    pages = 0
    while True:
        params: dict[str, object] = {"start": start, "end": end, "limit": 37}
        if cursor:
            params["cursor"] = cursor
        response = client_fixture.get(
            "/api/vehicles/8/trajectory", params=params, headers=auth_headers(ADMIN_KEY)
        )
        assert response.status_code == 200, response.text
        body = response.json()
        page = [p["id"] for p in body["points"]]
        assert len(page) <= 37, f"limit=37 但单页返回 {len(page)} 个点"
        received.extend(page)
        pages += 1
        assert pages <= 10, "分页没有在预期页数内结束"
        cursor = body.get("next_cursor")
        if not cursor:
            break
    assert received == expected, (
        f"键集分页应无重无漏：期望 {len(expected)} 个点，实际 {len(received)} 个；"
        f"重复 {len(received) - len(set(received))} 个，缺 {len(set(expected) - set(received))} 个"
    )
    assert pages == 5, f"151 个点按每页 37 个应分 5 页，实际 {pages} 页"


def test_trajectory_deep_page_latency(client_scale):
    start = "2026-01-01T00:00:00Z"
    end = "2026-01-08T00:00:00Z"
    limit = 100
    cursor = None
    pages = 0
    while pages < 30:
        params: dict[str, object] = {"start": start, "end": end, "limit": limit}
        if cursor:
            params["cursor"] = cursor
        started = time.perf_counter()
        response = client_scale.get(
            "/api/vehicles/1/trajectory", params=params, headers=auth_headers(ADMIN_KEY)
        )
        elapsed = time.perf_counter() - started
        assert response.status_code == 200, response.text
        body = response.json()
        points = body["points"]
        assert len(points) <= limit, f"limit=100 但单页返回 {len(points)} 个点（未按 limit 分页）"
        assert elapsed <= DEEP_PAGE_BUDGET_SECONDS, (
            f"第 {pages + 1} 页耗时 {elapsed:.3f}s，超过单页预算 {DEEP_PAGE_BUDGET_SECONDS}s"
        )
        pages += 1
        cursor = body.get("next_cursor")
        assert cursor, f"第 {pages} 页后没有 next_cursor（期望继续翻到第 30 页）"

    timings: list[float] = []
    for _ in range(5):
        started = time.perf_counter()
        response = client_scale.get(
            "/api/vehicles/1/trajectory",
            params={"start": start, "end": end, "limit": limit, "cursor": cursor},
            headers=auth_headers(ADMIN_KEY),
        )
        timings.append(time.perf_counter() - started)
        assert response.status_code == 200, response.text
        points = response.json()["points"]
        ids = [p["id"] for p in points]
        assert ids == list(range(3001, 3101)), (
            f"深页游标应返回第 3001..3100 个点（id 3001..3100），实际首个 id={ids[0] if ids else None}，"
            f"共 {len(ids)} 个"
        )
    median = sorted(timings)[2]
    assert median <= DEEP_PAGE_BUDGET_SECONDS, (
        f"深页 5 次请求中位数 {median:.3f}s，超过预算 {DEEP_PAGE_BUDGET_SECONDS}s（单次 {timings}）"
    )
