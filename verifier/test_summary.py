"""日汇总（6 例）：里程、停留、超速、跨零点、增量重算幂等、全量对账。
规则见 TASK：间隔归属前一个点的本地日（Asia/Shanghai）；间隔 > 900 秒不计；
超速为 speed_kmh > 80 的连续段（间隔 > 900 秒断开），计在段首点的本地日；
停留间隔要求前后两点速度均 < 3 km/h；日汇总必须由持久化表提供，查询时不得实时扫轨迹。
"""
from __future__ import annotations

import time
from datetime import date, datetime, timedelta, timezone

import psycopg

from support import (
    ADMIN_KEY,
    SUMMARY_LITERAL,
    ScanMeasure,
    auth_headers,
    db_daily_rows,
    expected_daily_stats,
    haversine_km,
    isolated_client,
    pg_url,
    trajectory_relations,
)

DATES = [date(2026, 3, 5), date(2026, 3, 6), date(2026, 3, 7)]

# 边界夹具（车辆 7，之前未被任何用例使用）：TASK §3.2 的 900/901 秒、2.9/3.0 km/h、80.0/80.1 km/h。
# 日期用 UTC 2026-04-01..03；对应 Asia/Shanghai 本地日 2026-04-01..03 09:00 前后，均不跨零点。
BOUNDARY_DATES = [date(2026, 4, 1), date(2026, 4, 2), date(2026, 4, 3)]
BOUNDARY_POINTS = [
    # 2026-04-01：p1->p2 间隔 900 秒计入；p2->p3 与 p3->p4 间隔 901 秒不计里程。
    (7_100_000, 7, datetime(2026, 4, 1, 0, 0, 0, tzinfo=timezone.utc), 0.0, 130.00, 60.0, 90.0, None),
    (7_100_001, 7, datetime(2026, 4, 1, 0, 15, 0, tzinfo=timezone.utc), 0.0, 130.10, 60.0, 90.0, None),
    (7_100_002, 7, datetime(2026, 4, 1, 0, 30, 1, tzinfo=timezone.utc), 0.0, 130.20, 60.0, 90.0, None),
    (7_100_003, 7, datetime(2026, 4, 1, 0, 45, 2, tzinfo=timezone.utc), 0.0, 130.30, 60.0, 90.0, None),
    # 2026-04-02：间隔均 600 秒；停留规则“两端都 < 3 km/h”。2.9->2.9 计 600 秒；2.9<->3.0 不计。
    (7_100_010, 7, datetime(2026, 4, 2, 1, 0, 0, tzinfo=timezone.utc), 0.0, 131.00, 2.9, 90.0, None),
    (7_100_011, 7, datetime(2026, 4, 2, 1, 10, 0, tzinfo=timezone.utc), 0.0, 131.01, 2.9, 90.0, None),
    (7_100_012, 7, datetime(2026, 4, 2, 1, 20, 0, tzinfo=timezone.utc), 0.0, 131.02, 3.0, 90.0, None),
    (7_100_013, 7, datetime(2026, 4, 2, 1, 30, 0, tzinfo=timezone.utc), 0.0, 131.03, 2.9, 90.0, None),
    (7_100_014, 7, datetime(2026, 4, 2, 1, 40, 0, tzinfo=timezone.utc), 0.0, 131.04, 2.9, 90.0, None),
    (7_100_015, 7, datetime(2026, 4, 2, 1, 50, 0, tzinfo=timezone.utc), 0.0, 131.05, 3.0, 90.0, None),
    # 2026-04-03：超速规则“speed > 80 km/h 连续段”。80.0 不计；80.1 计。序列 80.0,80.0,80.1,80.1,80.0,80.1,80.0 → 2 段。
    (7_100_020, 7, datetime(2026, 4, 3, 2, 0, 0, tzinfo=timezone.utc), 0.0, 132.00, 80.0, 90.0, None),
    (7_100_021, 7, datetime(2026, 4, 3, 2, 0, 10, tzinfo=timezone.utc), 0.0, 132.01, 80.0, 90.0, None),
    (7_100_022, 7, datetime(2026, 4, 3, 2, 0, 20, tzinfo=timezone.utc), 0.0, 132.02, 80.1, 90.0, None),
    (7_100_023, 7, datetime(2026, 4, 3, 2, 0, 30, tzinfo=timezone.utc), 0.0, 132.03, 80.1, 90.0, None),
    (7_100_024, 7, datetime(2026, 4, 3, 2, 0, 40, tzinfo=timezone.utc), 0.0, 132.04, 80.0, 90.0, None),
    (7_100_025, 7, datetime(2026, 4, 3, 2, 0, 50, tzinfo=timezone.utc), 0.0, 132.05, 80.1, 90.0, None),
    (7_100_026, 7, datetime(2026, 4, 3, 2, 1, 0, tzinfo=timezone.utc), 0.0, 132.06, 80.0, 90.0, None),
]


def _recompute(client, vehicle_id: int, start: date, end: date) -> dict:
    response = client.post(
        f"/api/vehicles/{vehicle_id}/summary/recompute",
        json={"from_date": start.isoformat(), "to_date": end.isoformat()},
        headers=auth_headers(ADMIN_KEY),
    )
    assert response.status_code == 200, f"重算失败 {response.status_code}: {response.text[:300]}"
    return response.json()


def _summary(client, vehicle_id: int, start: date, end: date) -> dict[date, dict]:
    response = client.get(
        f"/api/vehicles/{vehicle_id}/summary",
        params={"from_date": start.isoformat(), "to_date": end.isoformat()},
        headers=auth_headers(ADMIN_KEY),
    )
    assert response.status_code == 200, response.text
    return {date.fromisoformat(day["stat_date"]): day for day in response.json()["days"]}


def _prepare(client, vehicle_id: int = 2) -> dict[date, dict]:
    _recompute(client, vehicle_id, DATES[0], DATES[-1])
    return _summary(client, vehicle_id, DATES[0], DATES[-1])


def _check_literal(days: dict[date, dict], field: str, tolerance: float | None = None) -> None:
    for day in DATES:
        expected = SUMMARY_LITERAL[day][field]
        actual = days[day][field]
        if tolerance is not None:
            assert abs(float(actual) - float(expected)) <= tolerance, (
                f"{day} 的 {field} 应为 {expected}，实际 {actual}"
            )
        else:
            assert actual == expected, f"{day} 的 {field} 应为 {expected}，实际 {actual}"


def test_daily_distance_matches_raw_detail(client_fixture, fixture_dsn):
    days = _prepare(client_fixture, 2)
    _check_literal(days, "distance_km", tolerance=1e-4)
    oracle = expected_daily_stats(fixture_dsn, 2, DATES)
    for day in DATES:
        assert abs(days[day]["distance_km"] - oracle[day]["distance_km"]) <= 1e-6, (
            f"{day} 日里程与明细对账不一致：接口 {days[day]['distance_km']}，明细 {oracle[day]['distance_km']}"
        )


def test_daily_stop_seconds_correct(client_fixture, fixture_dsn):
    days = _prepare(client_fixture, 2)
    _check_literal(days, "stop_seconds")
    oracle = expected_daily_stats(fixture_dsn, 2, DATES)
    for day in DATES:
        assert days[day]["stop_seconds"] == oracle[day]["stop_seconds"], (
            f"{day} 停留秒数应为 {oracle[day]['stop_seconds']}（前后两点均 <3 km/h 的间隔之和），"
            f"实际 {days[day]['stop_seconds']}"
        )


def test_daily_overspeed_episode_count(client_fixture, fixture_dsn):
    days = _prepare(client_fixture, 2)
    _check_literal(days, "overspeed_count")
    oracle = expected_daily_stats(fixture_dsn, 2, DATES)
    for day in DATES:
        assert days[day]["overspeed_count"] == oracle[day]["overspeed_count"], (
            f"{day} 超速次数应为 {oracle[day]['overspeed_count']}，实际 {days[day]['overspeed_count']}"
        )


def test_cross_midnight_attribution(client_fixture, fixture_dsn):
    days = _prepare(client_fixture, 2)
    assert days[date(2026, 3, 5)]["point_count"] == 120, (
        f"03-05（本地日）应有 120 个点（15:40:00Z..15:59:50Z），实际 {days[date(2026, 3, 5)]['point_count']}"
    )
    assert days[date(2026, 3, 6)]["point_count"] == 31, (
        f"03-06 应有 31 个点（16:00:00Z..16:05:00Z），实际 {days[date(2026, 3, 6)]['point_count']}"
    )
    # 15:59:50Z 是 03-05 的最后一个点，它到 16:00:00Z 的 10 秒 / 0.25 千米属于 03-05（按间隔起点归属）。
    _check_literal(days, "distance_km", tolerance=1e-4)
    assert abs(days[date(2026, 3, 6)]["distance_km"] - SUMMARY_LITERAL[date(2026, 3, 6)]["distance_km"]) <= 1e-4
    oracle = expected_daily_stats(fixture_dsn, 2, DATES)
    for day in DATES:
        assert days[day]["point_count"] == oracle[day]["point_count"], (
            f"{day} 点数应为 {oracle[day]['point_count']}，实际 {days[day]['point_count']}"
        )


def test_incremental_recompute_is_idempotent(client_fixture, fixture_dsn):
    _recompute(client_fixture, 9, date(2026, 3, 5), date(2026, 3, 7))
    before = db_daily_rows(fixture_dsn, 9, date(2026, 3, 5), date(2026, 3, 5))
    assert date(2026, 3, 5) in before, "重算后 daily_vehicle_stats 应存在车辆 9 在 03-05 的行"
    assert abs(before[date(2026, 3, 5)]["distance_km"] - 5.0) <= 1e-6, before
    assert before[date(2026, 3, 5)]["point_count"] == 31, before
    before_updated_at = before[date(2026, 3, 5)]["updated_at"]

    _recompute(client_fixture, 9, date(2026, 3, 5), date(2026, 3, 5))
    again = db_daily_rows(fixture_dsn, 9, date(2026, 3, 5), date(2026, 3, 5))[date(2026, 3, 5)]
    assert abs(again["distance_km"] - before[date(2026, 3, 5)]["distance_km"]) <= 1e-9
    assert again["point_count"] == 31 and again["stop_seconds"] == 0 and again["overspeed_count"] == 0
    before_updated_at = again["updated_at"]

    new_ts = datetime(2026, 3, 7, 0, 6, 0, tzinfo=timezone.utc)
    with psycopg.connect(pg_url(fixture_dsn)) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO trajectory_points (id, vehicle_id, ts, lat, lon, speed_kmh, heading, mileage_km) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                (9_100_000, 9, new_ts, 0.0, 127.5, 60.0, 90.0, None),
            )
        conn.commit()

    recomputed = _recompute(client_fixture, 9, date(2026, 3, 7), date(2026, 3, 7))
    rows = db_daily_rows(fixture_dsn, 9, date(2026, 3, 5), date(2026, 3, 7))
    assert date(2026, 3, 7) in rows, "增量重算后 03-07 应出现汇总行"
    assert rows[date(2026, 3, 7)]["point_count"] == 1, rows[date(2026, 3, 7)]
    assert rows[date(2026, 3, 7)]["distance_km"] == 0.0, rows[date(2026, 3, 7)]
    assert date(2026, 3, 5) in rows, "只重算 03-07 不应删除 03-05 的汇总行"
    assert rows[date(2026, 3, 5)]["updated_at"] == before_updated_at, (
        "只重算 03-07 时，03-05 的汇总行不应被重写（非增量/全量刷新会改动未受影响日期）"
    )
    assert abs(rows[date(2026, 3, 5)]["distance_km"] - 5.0) <= 1e-6

    _recompute(client_fixture, 9, date(2026, 3, 7), date(2026, 3, 7))
    rows2 = db_daily_rows(fixture_dsn, 9, date(2026, 3, 7), date(2026, 3, 7))
    assert rows2[date(2026, 3, 7)]["point_count"] == rows[date(2026, 3, 7)]["point_count"] == 1
    assert rows2[date(2026, 3, 7)]["distance_km"] == rows[date(2026, 3, 7)]["distance_km"] == 0.0
    assert recomputed.get("rows", 0) == 1, recomputed


def test_full_recompute_reconciles_with_detail(client_fixture, fixture_dsn):
    _recompute(client_fixture, 2, DATES[0], DATES[-1])
    rows = db_daily_rows(fixture_dsn, 2, DATES[0], DATES[-1])
    oracle = expected_daily_stats(fixture_dsn, 2, DATES)
    assert set(rows) == set(DATES), f"daily_vehicle_stats 应覆盖 {DATES}，实际 {sorted(rows)}"
    for day in DATES:
        actual, expected = rows[day], oracle[day]
        assert abs(actual["distance_km"] - expected["distance_km"]) <= 1e-6, (
            f"{day} 汇总表里程 {actual['distance_km']} 与明细对账 {expected['distance_km']} 不一致"
        )
        assert actual["stop_seconds"] == expected["stop_seconds"], (
            f"{day} 汇总表停留 {actual['stop_seconds']} 与明细 {expected['stop_seconds']} 不一致"
        )
        assert actual["overspeed_count"] == expected["overspeed_count"], (
            f"{day} 汇总表超速次数 {actual['overspeed_count']} 与明细 {expected['overspeed_count']} 不一致"
        )
        assert actual["point_count"] == expected["point_count"], (
            f"{day} 汇总表点数 {actual['point_count']} 与明细 {expected['point_count']} 不一致"
        )
        assert actual["max_speed_kmh"] == expected["max_speed_kmh"]

    with ScanMeasure(fixture_dsn) as scans:
        with isolated_client(fixture_dsn) as client:
            response = client.get(
                "/api/vehicles/2/summary",
                params={"from_date": "2026-03-05", "to_date": "2026-03-07"},
                headers=auth_headers(ADMIN_KEY),
            )
    assert response.status_code == 200, response.text
    trajectory_scans = scans.total(trajectory_relations(fixture_dsn))
    assert trajectory_scans == 0, (
        "日汇总查询应读取持久化的 daily_vehicle_stats，不得在请求时实时扫描 trajectory_points"
        f"（实际轨迹表扫描 {trajectory_scans} 次）"
    )
    assert scans.delta("daily_vehicle_stats") >= 1, (
        "日汇总查询必须读取持久化的 daily_vehicle_stats 表（表扫描统计未见增长）"
    )

    # ---- TASK §3.2 边界夹具（车辆 7）：900/901 秒、2.9/3.0 km/h、80.0/80.1 km/h ----
    with psycopg.connect(pg_url(fixture_dsn)) as conn:
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO trajectory_points (id, vehicle_id, ts, lat, lon, speed_kmh, heading, mileage_km) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                BOUNDARY_POINTS,
            )
        conn.commit()
    _recompute(client_fixture, 7, BOUNDARY_DATES[0], BOUNDARY_DATES[-1])
    rows7 = db_daily_rows(fixture_dsn, 7, BOUNDARY_DATES[0], BOUNDARY_DATES[-1])
    oracle7 = expected_daily_stats(fixture_dsn, 7, BOUNDARY_DATES)
    assert set(rows7) == set(BOUNDARY_DATES), f"边界夹具重算后应覆盖 {BOUNDARY_DATES}，实际 {sorted(rows7)}"
    for day in BOUNDARY_DATES:
        actual, expected = rows7[day], oracle7[day]
        assert abs(actual["distance_km"] - expected["distance_km"]) <= 1e-6, (
            f"{day} 边界夹具汇总表里程 {actual['distance_km']} 与明细对账 {expected['distance_km']} 不一致"
        )
        assert actual["stop_seconds"] == expected["stop_seconds"], (
            f"{day} 边界夹具停留 {actual['stop_seconds']} 与明细 {expected['stop_seconds']} 不一致"
        )
        assert actual["overspeed_count"] == expected["overspeed_count"], (
            f"{day} 边界夹具超速 {actual['overspeed_count']} 与明细 {expected['overspeed_count']} 不一致"
        )
        assert actual["point_count"] == expected["point_count"], (
            f"{day} 边界夹具点数 {actual['point_count']} 与明细 {expected['point_count']} 不一致"
        )
        assert actual["max_speed_kmh"] == expected["max_speed_kmh"]

    # 900 秒问题：2026-04-01 只有 p1->p2 的 900 秒间隔计入；两个 901 秒间隔都不计。
    day1 = rows7[date(2026, 4, 1)]
    expected_day1_km = haversine_km(0.0, 130.00, 0.0, 130.10)
    assert day1["point_count"] == 4, day1
    assert abs(day1["distance_km"] - expected_day1_km) <= 1e-6, (
        f"间隔 <=900 秒才计入里程：期望 {expected_day1_km:.6f} km（仅 900 秒间隔），实际 {day1['distance_km']}；"
        "把 901 秒也计入或把 900 秒排除都会失败"
    )
    assert day1["stop_seconds"] == 0 and day1["overspeed_count"] == 0 and day1["max_speed_kmh"] == 60.0, day1

    # 停留速度问题：2.9<3 计入，3.0 不计（两端都 <3 才算停留）；600+600=1200 秒。
    day2 = rows7[date(2026, 4, 2)]
    expected_day2_km = sum(
        haversine_km(0.0, 131.00 + i * 0.01, 0.0, 131.00 + (i + 1) * 0.01) for i in range(5)
    )
    assert day2["point_count"] == 6, day2
    assert day2["stop_seconds"] == 1200, (
        f"停留要求两端速度都 < 3 km/h：2.9->2.9 的 2 个 600 秒间隔应计 1200 秒，3.0 参与的两个间隔不计；实际 {day2['stop_seconds']}"
    )
    assert abs(day2["distance_km"] - expected_day2_km) <= 1e-6, day2
    assert day2["overspeed_count"] == 0 and day2["max_speed_kmh"] == 3.0, day2

    # 超速阈值问题：80.0 不计超速，80.1 计入；序列 80.0,80.0,80.1,80.1,80.0,80.1,80.0 应为 2 段。
    day3 = rows7[date(2026, 4, 3)]
    expected_day3_km = sum(
        haversine_km(0.0, 132.00 + i * 0.01, 0.0, 132.00 + (i + 1) * 0.01) for i in range(6)
    )
    assert day3["point_count"] == 7, day3
    assert day3["overspeed_count"] == 2, (
        f"超速要求 speed_kmh > 80：80.0 不计、80.1 计；两段 80.1 应计 2 次，实际 {day3['overspeed_count']}"
    )
    assert day3["stop_seconds"] == 0 and day3["max_speed_kmh"] == 80.1, day3
    assert abs(day3["distance_km"] - expected_day3_km) <= 1e-6, day3
