"""对当前分支的规模库实测性能数字（供 EVIDENCE.md 引用）。

用法（仓库根目录；GPSKIT_DATABASE_URL 指向已灌数的规模库）：
    GPSKIT_DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:5433/gpskit_p18961_scale_base \
        python scripts/measure_perf.py 2>&1 | tee evidence/measure-main.txt
"""
from __future__ import annotations

import json
import os
import statistics
import sys
import time
import tracemalloc
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "verifier"))
sys.path.insert(0, str(ROOT / "gpskit" / "backend"))
os.environ.setdefault(
    "GPSKIT_API_KEYS",
    '{"verify-admin":{"role":"admin","fleet":"*"},"verify-viewer":{"role":"viewer","fleet":"*"},'
    '"verify-north":{"role":"operator","fleet":"north"},"verify-south":{"role":"operator","fleet":"south"}}',
)

from fastapi.testclient import TestClient  # noqa: E402

import support  # noqa: E402
from app.main import app  # noqa: E402

HEADERS = {"X-API-Key": "verify-admin"}
NARROW_SQL = (
    "SELECT id, ts, lat, lon, speed_kmh FROM trajectory_points "
    "WHERE vehicle_id = 1 AND ts >= '2026-03-15T00:00:00+00' AND ts < '2026-03-16T00:00:00+00' "
    "ORDER BY ts, id LIMIT 500"
)


def main() -> None:
    dsn = os.environ.get("GPSKIT_DATABASE_URL")
    if not dsn:
        raise SystemExit("未设置 GPSKIT_DATABASE_URL")
    client = TestClient(app)
    print("== measure run ==")
    print("database:", dsn.split("@")[-1])
    print("sqlalchemy:", __import__("sqlalchemy").__version__)
    print("fastapi:", __import__("fastapi").__version__)

    # 1) 执行计划
    try:
        explain = support.explain_json(support.pg_url(dsn), NARROW_SQL)
        nodes = support.plan_nodes(explain)
        relations = sorted({n.get("Relation Name") for n in nodes if n.get("Relation Name")})
        indexes = sorted({n.get("Index Name") for n in nodes if n.get("Index Name")})
        seq = [n.get("Relation Name") for n in nodes if n.get("Node Type") == "Seq Scan"]
        print(
            "explain narrow: buffers=%d execution_ms=%.1f relations=%s indexes=%s seq_scan=%s"
            % (
                support.plan_buffers(explain),
                float(explain[0].get("Execution Time", 0)),
                relations,
                indexes,
                seq,
            )
        )
    except Exception as exc:  # noqa: BLE001
        print("explain narrow: ERROR", exc)

    # 2) 深页延迟
    start = "2026-01-01T00:00:00Z"
    end = "2026-01-08T00:00:00Z"
    cursor = None
    pages_ok = 0
    first_deep_ids = None
    deep_timings: list[float] = []
    try:
        for page in range(30):
            params = {"start": start, "end": end, "limit": 100}
            if cursor:
                params["cursor"] = cursor
            response = client.get("/api/vehicles/1/trajectory", params=params, headers=HEADERS)
            if response.status_code != 200:
                print("deep page: HTTP", response.status_code, response.text[:200])
                break
            body = response.json()
            if len(body.get("points", [])) > 100 or not body.get("next_cursor"):
                print(
                    "deep page: stop at page %d (points=%d, next_cursor=%s)"
                    % (page + 1, len(body.get("points", [])), bool(body.get("next_cursor")))
                )
                break
            cursor = body["next_cursor"]
            pages_ok += 1
        if pages_ok == 30 and cursor:
            for _ in range(5):
                started = time.perf_counter()
                response = client.get(
                    "/api/vehicles/1/trajectory",
                    params={"start": start, "end": end, "limit": 100, "cursor": cursor},
                    headers=HEADERS,
                )
                deep_timings.append(time.perf_counter() - started)
            first_deep_ids = [p["id"] for p in response.json().get("points", [])][:3]
            print(
                "deep page: pages=%d timings_s=%s median_s=%.4f first_ids=%s"
                % (pages_ok, [round(t, 4) for t in deep_timings], statistics.median(deep_timings), first_deep_ids)
            )
        else:
            print("deep page: pages_ok=%d (未能在参考解/alt 上取得 30 页游标)" % pages_ok)
    except Exception as exc:  # noqa: BLE001
        print("deep page: ERROR", exc)

    # 3) 列表 200 辆：协议计数代理统计业务 SQL 条数 + 表扫描增量（pg_stat_user_tables）与耗时
    try:
        db_dsn = support.pg_url(dsn)
        with support.ScanMeasure(db_dsn) as scans:
            with support.proxied_client(dsn) as (iso, proxy):
                warm = iso.get("/api/health", headers=HEADERS)
                if warm.status_code != 200:
                    raise RuntimeError(f"health {warm.status_code}")
                proxy.reset()
                started = time.perf_counter()
                response = iso.get("/api/vehicles", params={"limit": 200, "offset": 0}, headers=HEADERS)
                elapsed = time.perf_counter() - started
                queries = proxy.business_queries()
        body = response.json() if response.status_code == 200 else {}
        print(
            "list200: status=%d items=%s total=%s business_sql=%d trajectory_scans=%d elapsed_s=%.4f"
            % (
                response.status_code,
                len(body.get("items", [])),
                body.get("total"),
                len(queries),
                scans.total(support.trajectory_relations(db_dsn)),
                elapsed,
            )
        )
    except Exception as exc:  # noqa: BLE001
        print("list200: ERROR", exc)

    # 4) 导出 10 万点内存峰值
    try:
        with client.stream(
            "GET",
            "/api/vehicles/1/trajectory/export",
            params={"start": "2026-01-01T00:00:00Z", "end": "2026-01-01T00:10:00Z"},
            headers=HEADERS,
        ) as warm:
            for _ in warm.iter_raw():
                pass
        tracemalloc.start()
        lines = 0
        status = None
        try:
            with client.stream(
                "GET",
                "/api/vehicles/1/trajectory/export",
                params={"start": "2026-01-01T00:00:00Z", "end": "2026-01-06T18:53:15Z"},
                headers=HEADERS,
            ) as response:
                status = response.status_code
                for chunk in response.iter_raw():
                    lines += chunk.count(b"\n")
            _current, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        print(
            "export100k: status=%s lines=%d peak_mib=%.2f"
            % (status, lines, peak / 1024 / 1024)
        )
    except Exception as exc:  # noqa: BLE001
        print("export100k: ERROR", exc)

    # 5) 体积
    try:
        import psycopg

        with psycopg.connect(support.pg_url(dsn)) as conn:
            with conn.cursor() as cur:
                rels = sorted(support.trajectory_relations(support.pg_url(dsn)))
                cur.execute(
                    "SELECT pg_size_pretty(COALESCE((SELECT sum(pg_total_relation_size(c.oid)) FROM pg_class c "
                    "WHERE c.relname = ANY(%s)), 0))",
                    (rels,),
                )
                size = cur.fetchone()[0]
                cur.execute("SELECT count(*) FROM trajectory_points")
                rows = cur.fetchone()[0]
        print("table: rows=%d total_size=%s" % (rows, size))
    except Exception as exc:  # noqa: BLE001
        print("table: ERROR", exc)


if __name__ == "__main__":
    main()
