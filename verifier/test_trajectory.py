"""轨迹查询（5 例）：时间窗校验、默认 24 小时、最长 7 天、键集分页、深页耗时。

时间窗/游标/limit 的边界断言按 TASK §3.4/§4.2 原文：/track 只给一端→422 INVALID_WINDOW、
start>end→422 INVALID_WINDOW、limit=0/2001→422 VALIDATION_ERROR、非法 cursor→422 INVALID_CURSOR。
"""
from __future__ import annotations

import time

from support import (
    ADMIN_KEY,
    DEEP_PAGE_BUDGET_SECONDS,
    auth_headers,
    fetch_points,
)


def _error(response, status: int, code: str) -> dict:
    assert response.status_code == status, (
        f"期望 HTTP {status}，实际 {response.status_code}: {response.text[:300]}"
    )
    body = response.json()
    assert body.get("error", {}).get("code") == code, (
        f"期望错误码 {code}，实际 {body.get('error', {}).get('code')}: {body}"
    )
    return body


def test_trajectory_requires_start_and_end(client_fixture):
    headers = auth_headers(ADMIN_KEY)
    response = client_fixture.get("/api/vehicles/1/trajectory", headers=headers)
    assert response.status_code == 422, (
        f"缺少 start/end 的轨迹查询应返回 422，实际 {response.status_code}: {response.text[:200]}"
    )
    body = response.json()
    assert body.get("error", {}).get("code") == "INVALID_WINDOW", body

    window = {"start": "2026-03-05T08:00:00Z", "end": "2026-03-05T08:30:00Z"}
    # TASK §3.4：start > end 同样 422 INVALID_WINDOW。
    _error(
        client_fixture.get(
            "/api/vehicles/1/trajectory",
            params={"start": "2026-03-05T08:30:00Z", "end": "2026-03-05T08:00:00Z"},
            headers=headers,
        ),
        422,
        "INVALID_WINDOW",
    )
    # TASK §3.4：/track 的 start/end 只提供一个 → 422 INVALID_WINDOW。
    for partial in ({"start": window["start"]}, {"end": window["end"]}):
        _error(
            client_fixture.get("/api/vehicles/1/track", params=partial, headers=headers),
            422,
            "INVALID_WINDOW",
        )
    # TASK §3.4：轨迹分页 limit 范围 1..2000。
    for bad_limit in (0, 2001):
        _error(
            client_fixture.get(
                "/api/vehicles/1/trajectory",
                params={**window, "limit": bad_limit},
                headers=headers,
            ),
            422,
            "VALIDATION_ERROR",
        )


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
    # TASK §3.4/§4.2：非法游标 → 422 INVALID_CURSOR。
    _error(
        client_fixture.get(
            "/api/vehicles/8/trajectory",
            params={"start": start, "end": end, "limit": 37, "cursor": "not-a-valid-cursor"},
            headers=auth_headers(ADMIN_KEY),
        ),
        422,
        "INVALID_CURSOR",
    )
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
    headers = auth_headers(ADMIN_KEY)

    def timed(params: dict[str, object]):
        started = time.perf_counter()
        response = client_scale.get("/api/vehicles/1/trajectory", params=params, headers=headers)
        return response, time.perf_counter() - started

    cursor = None
    pages = 0
    while pages < 30:
        params: dict[str, object] = {"start": start, "end": end, "limit": limit}
        if cursor:
            params["cursor"] = cursor
        response, elapsed = timed(params)
        assert response.status_code == 200, response.text
        body = response.json()
        points = body["points"]
        assert len(points) <= limit, f"limit=100 但单页返回 {len(points)} 个点（未按 limit 分页）"
        if elapsed > DEEP_PAGE_BUDGET_SECONDS:
            # 共享机器可能瞬时抖动：同一页重试一次仍须满足预算。
            response, elapsed = timed(params)
            assert response.status_code == 200, response.text
            body = response.json()
            points = body["points"]
            assert len(points) <= limit, f"limit=100 但单页返回 {len(points)} 个点（未按 limit 分页）"
        assert elapsed <= DEEP_PAGE_BUDGET_SECONDS, (
            f"第 {pages + 1} 页耗时 {elapsed:.3f}s，超过单页预算 {DEEP_PAGE_BUDGET_SECONDS}s（重试一次后仍超时）"
        )
        pages += 1
        cursor = body.get("next_cursor")
        assert cursor, f"第 {pages} 页后没有 next_cursor（期望继续翻到第 30 页）"

    def sample() -> tuple[list[float], list[int]]:
        timings: list[float] = []
        ids: list[int] = []
        for _ in range(5):
            response, elapsed = timed(
                {"start": start, "end": end, "limit": limit, "cursor": cursor}
            )
            timings.append(elapsed)
            assert response.status_code == 200, response.text
            points = response.json()["points"]
            page_ids = [p["id"] for p in points]
            ids = page_ids
            assert page_ids == list(range(3001, 3101)), (
                f"深页游标应返回第 3001..3100 个点（id 3001..3100），实际首个 id={page_ids[0] if page_ids else None}，"
                f"共 {len(page_ids)} 个"
            )
        return timings, ids

    timings, _ids = sample()
    median = sorted(timings)[2]
    if median > DEEP_PAGE_BUDGET_SECONDS:
        # 共享机器瞬时负载可能影响墙钟；再取一组 5 次中位数，取两组中较小者，并在消息中保留两组原始值。
        retry_timings, _ids = sample()
        retry_median = sorted(retry_timings)[2]
        assert min(median, retry_median) <= DEEP_PAGE_BUDGET_SECONDS, (
            f"深页 5 次请求中位数第一组 {median:.3f}s（{timings}）、重试组 {retry_median:.3f}s（{retry_timings}），"
            f"两组都超过预算 {DEEP_PAGE_BUDGET_SECONDS}s"
        )
    else:
        assert median <= DEEP_PAGE_BUDGET_SECONDS, (
            f"深页 5 次请求中位数 {median:.3f}s，超过预算 {DEEP_PAGE_BUDGET_SECONDS}s（单次 {timings}）"
        )
