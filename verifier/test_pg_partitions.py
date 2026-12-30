"""分区与索引（6 例）。验收口径同时接受两种方案：
A. trajectory_points 按月原生 RANGE 分区 + (vehicle_id, ts, id) 复合索引；
B. 单表 + ts 的 BRIN 索引 + (vehicle_id, ts, id) 复合索引。
仅建普通大索引不算完成月裁剪（B 方案必须有 BRIN）。

所有分区/索引发现都通过 pg_inherits 递归与 pg_index/pg_class 目录按 indrelid 关联完成，
不按分区名或索引名前缀匹配；月分区方案同时接受“父表上的分区复合索引（自动下发子分区）”
与“每个叶子分区上各自的等效复合索引”。
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

import pytest

from support import (
    ADMIN_KEY,
    BUFFER_BUDGET_PAGES,
    auth_headers,
    explain_json,
    get_index_defs,
    is_vehicle_time_composite,
    month_first,
    parse_bound,
    partition_info,
    partitions_covering,
    plan_buffers,
    plan_nodes,
    run_maintenance,
    trajectory_relations,
)

NARROW_QUERY = (
    "SELECT id, ts, lat, lon, speed_kmh FROM trajectory_points "
    "WHERE vehicle_id = 1 AND ts >= '2026-03-15T00:00:00+00' AND ts < '2026-03-16T00:00:00+00' "
    "ORDER BY ts, id LIMIT 500"
)
NARROW_START = datetime(2026, 3, 15, 0, 0, 0, tzinfo=timezone.utc)
NARROW_END = datetime(2026, 3, 16, 0, 0, 0, tzinfo=timezone.utc)


def test_monthly_partitions_or_brin_equivalent_exist(scale_dsn):
    info = partition_info(scale_dsn)
    assert info["exists"], "trajectory_points 表不存在"
    indexes = get_index_defs(scale_dsn)
    if info["partitioned"]:
        assert "RANGE" in (info["partkey"] or "").upper(), f"分区键不是 RANGE: {info['partkey']}"
        assert "ts" in (info["partkey"] or ""), f"分区键必须包含 ts: {info['partkey']}"
        leaves = info["leaves"]
        assert leaves, "trajectory_points 是分区表但没有叶子分区"
        by_month: dict[tuple[int, int], str] = {}
        for child in leaves:
            parsed = parse_bound(child["bound"])
            assert parsed is not None, f"分区 {child['name']} 边界无法解析: {child['bound']}"
            lower, upper = parsed
            assert (lower.day, lower.hour, lower.minute, lower.second) == (1, 0, 0, 0), (
                f"分区 {child['name']} 下界不是整月起点: {child['bound']}"
            )
            expected_upper = (
                month_first(lower.year + 1, 1) if lower.month == 12 else month_first(lower.year, lower.month + 1)
            )
            assert upper == expected_upper, f"分区 {child['name']} 上界不是下个月 1 日 0 点: {child['bound']}"
            by_month[(lower.year, lower.month)] = child["name"]
        for month in range(1, 7):
            assert (2026, month) in by_month, f"缺少 2026-{month:02d} 的整月分区"
    else:
        brin = [
            i
            for i in indexes
            if i["method"] == "brin" and i["valid"] and re.search(r"\(ts\)", i["definition"])
        ]
        assert brin, "单表实现必须在 ts 上建立有效 BRIN 索引（否则视为既未分区也未做等效月裁剪）"
        composite = [i for i in indexes if is_vehicle_time_composite(i)]
        assert composite, "单表实现必须提供 (vehicle_id, ts) 复合索引"


def test_time_window_query_prunes_to_matching_month(scale_dsn):
    info = partition_info(scale_dsn)
    explain = explain_json(scale_dsn, NARROW_QUERY)
    nodes = plan_nodes(explain)
    buffers = plan_buffers(explain)
    assert buffers < BUFFER_BUDGET_PAGES, (
        f"只查 2026-03-15 一天却读取 {buffers} 个共享页（阈值 {BUFFER_BUDGET_PAGES}），没有做到按月裁剪"
    )
    if info["partitioned"]:
        leaves = {c["name"] for c in info["leaves"]}
        relations = {n.get("Relation Name") for n in nodes if n.get("Relation Name")}
        used_children = {name for name in relations if name in leaves}
        expected = partitions_covering(info, NARROW_START, NARROW_END)
        assert expected, "没有边界覆盖 2026-03-15 的叶子分区"
        assert used_children, f"执行计划没有扫描任何月分区: {sorted(relations)}"
        assert used_children <= expected, (
            f"时间窗只落在 2026-03-15（UTC），执行计划却扫描了窗口外的分区: "
            f"{sorted(used_children - expected)}；窗口内叶子分区={sorted(expected)}"
        )
    else:
        used_indexes = {n.get("Index Name") for n in nodes if n.get("Index Name")}
        defs = {d["name"]: d for d in get_index_defs(scale_dsn)}
        qualifying = []
        for name in used_indexes:
            definition = defs.get(name)
            if not definition or not definition["valid"]:
                continue
            composite = definition["method"] == "btree" and re.search(r"\(vehicle_id,\s*ts", definition["definition"])
            brin = definition["method"] == "brin" and re.search(r"\(ts\)", definition["definition"])
            if composite or brin:
                qualifying.append(name)
        assert qualifying, (
            "单表实现的月窗查询必须命中 (vehicle_id, ts) 复合索引或 ts BRIN 索引；"
            f"实际使用的索引={sorted(used_indexes)}"
        )
        assert not any(
            n.get("Node Type") == "Seq Scan" and n.get("Relation Name") in trajectory_relations(scale_dsn)
            for n in nodes
        ), "单表实现仍在做全表顺序扫描"


def test_vehicle_time_composite_index_used(scale_dsn):
    info = partition_info(scale_dsn)
    defs = get_index_defs(scale_dsn)
    composite = [d for d in defs if is_vehicle_time_composite(d)]
    if info.get("partitioned"):
        leaves = [c["name"] for c in info["leaves"]]
        parent_composite = [d for d in composite if d["table"] == "trajectory_points"]
        missing = [leaf for leaf in leaves if not any(d["table"] == leaf for d in composite)]
        assert parent_composite or (leaves and not missing), (
            "月分区表缺少 (vehicle_id, ts[, id]) 复合索引：既没有父表上的分区复合索引，"
            f"也没有覆盖全部叶子分区；缺少复合索引的叶子分区={missing[:10]}"
        )
    else:
        assert composite, "trajectory_points 上没有 (vehicle_id, ts[, id]) 复合索引"
    explain = explain_json(scale_dsn, NARROW_QUERY)
    nodes = plan_nodes(explain)
    used = {n.get("Index Name") for n in nodes if n.get("Index Name")}
    by_name = {d["name"]: d for d in defs}
    composite_used = [name for name in used if name in by_name and is_vehicle_time_composite(by_name[name])]
    assert composite_used, f"执行计划没有使用车辆+时间复合索引；使用的索引={sorted(used)}"
    assert not any(
        n.get("Node Type") == "Seq Scan" and n.get("Relation Name") in trajectory_relations(scale_dsn)
        for n in nodes
    ), "复合索引存在但查询仍走全表顺序扫描"


def test_large_table_narrow_query_has_no_full_table_scan(scale_dsn):
    explain = explain_json(scale_dsn, NARROW_QUERY)
    nodes = plan_nodes(explain)
    relations = trajectory_relations(scale_dsn)
    seq_scans = [
        n
        for n in nodes
        if n.get("Node Type") == "Seq Scan" and n.get("Relation Name") in relations
    ]
    assert not seq_scans, f"窄时间窗查询出现全表顺序扫描: {[n.get('Relation Name') for n in seq_scans]}"
    buffers = plan_buffers(explain)
    assert buffers < BUFFER_BUDGET_PAGES, (
        f"车辆 1 单日窄窗查询读取 {buffers} 个共享页（阈值 {BUFFER_BUDGET_PAGES}），说明扫描了整表/整段历史"
    )
    top = explain[0]["Plan"]
    assert int(top.get("Actual Rows", 0)) <= 500, "LIMIT 500 的结果却返回了更多行"


def test_cross_month_query_complete(client_fixture, fixture_dsn):
    import psycopg
    from support import pg_url

    start = "2025-12-31T23:50:00Z"
    end = "2026-01-01T00:15:00Z"
    with psycopg.connect(pg_url(fixture_dsn)) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id FROM trajectory_points WHERE vehicle_id = 8 AND ts >= %s AND ts <= %s ORDER BY ts, id",
                (start, end),
            )
            expected_ids = [r[0] for r in cur.fetchall()]
    assert len(expected_ids) == 151, "夹具库跨月窗口应有 151 个点"
    response = client_fixture.get(
        "/api/vehicles/8/trajectory",
        params={"start": start, "end": end, "limit": 500},
        headers=auth_headers(ADMIN_KEY),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    ids = [p["id"] for p in body["points"]]
    assert ids == expected_ids, (
        f"跨月查询应返回全部 151 个点；实际 {len(ids)} 个，前 3 个={ids[:3]}，后 3 个={ids[-3:]}"
    )
    assert body.get("next_cursor") is None


def test_partition_maintenance_script_is_idempotent(scale_dsn):
    info_before = partition_info(scale_dsn)
    first = run_maintenance(scale_dsn, "2026-07", "2026-09")
    assert first.returncode == 0, f"第一次执行分区维护失败：{first.stdout} {first.stderr}"
    info_after_first = partition_info(scale_dsn)
    second = run_maintenance(scale_dsn, "2026-07", "2026-09")
    assert second.returncode == 0, f"第二次执行分区维护失败：{second.stdout} {second.stderr}"
    info_after_second = partition_info(scale_dsn)

    if info_after_first["partitioned"]:
        assert info_after_second["children"] == info_after_first["children"], "重复执行维护改变了分区集合或边界"
        bounds = {}
        for child in info_after_second["leaves"]:
            parsed = parse_bound(child["bound"])
            if parsed:
                bounds[(parsed[0].year, parsed[0].month)] = child["name"]
        for month in (6, 7, 8, 9):
            assert (2026, month) in bounds, f"维护后缺少 2026-{month:02d} 分区"
    else:
        assert info_before["partitioned"] is False
        indexes = get_index_defs(scale_dsn)
        assert any(
            i["method"] == "brin" and i["valid"] and re.search(r"\(ts\)", i["definition"]) for i in indexes
        ), "单表实现执行维护脚本后必须存在有效的 ts BRIN 索引"
        assert info_after_second["children"] == [], "非分区实现不应出现分区子表"
