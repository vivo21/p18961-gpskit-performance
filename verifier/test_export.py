"""流式导出（3 例）：10 万点行数一致、内存峰值有界、超过上限拒绝。"""
from __future__ import annotations

import tracemalloc
from datetime import datetime, timezone

from support import (
    ADMIN_KEY,
    EXPORT_MEMORY_BUDGET_BYTES,
    auth_headers,
)

# 车辆 1（热点车）从 2026-01-01T00:00:00Z 起每 5 秒一个点：
# 10 万个点覆盖 [00:00:00, +499,995 秒]（含首尾恰好 100,000 个）。
START = "2026-01-01T00:00:00Z"
END_100K = "2026-01-06T18:53:15Z"
END_7D = "2026-01-08T00:00:00Z"


def _url(vehicle_id: int = 1) -> str:
    return f"/api/vehicles/{vehicle_id}/trajectory/export"


def test_export_100k_rows_line_count(client_scale):
    lines = 0
    first = last = None
    with client_scale.stream(
        "GET",
        _url(),
        params={"start": START, "end": END_100K},
        headers=auth_headers(ADMIN_KEY),
    ) as response:
        assert response.status_code == 200, response.read().decode("utf-8", "replace")[:300]
        assert "ndjson" in response.headers.get("content-type", "").lower(), response.headers
        for line in response.iter_lines():
            if not line.strip():
                continue
            lines += 1
            if first is None:
                first = line
            last = line
    assert lines == 100_000, f"导出窗口恰好 100,000 个点，实际 NDJSON {lines} 行"
    assert first is not None and '"id":1,' in first.replace(" ", ""), f"首行应为 id=1 的点：{first[:120]}"
    assert last is not None and '"id":100000,' in last.replace(" ", ""), f"末行应为 id=100000 的点：{last[:120]}"


def test_export_memory_peak_is_bounded(client_scale):
    # 预热：初始化引擎/连接池，避免把首次连接开销计入峰值
    with client_scale.stream(
        "GET",
        _url(),
        params={"start": START, "end": "2026-01-01T00:10:00Z"},
        headers=auth_headers(ADMIN_KEY),
    ) as warm:
        assert warm.status_code == 200, warm.read().decode("utf-8", "replace")[:200]
        for _ in warm.iter_lines():
            pass

    tracemalloc.start()
    lines = 0
    chunks = 0
    try:
        with client_scale.stream(
            "GET",
            _url(),
            params={"start": START, "end": END_100K},
            headers=auth_headers(ADMIN_KEY),
        ) as response:
            assert response.status_code == 200, response.read().decode("utf-8", "replace")[:300]
            for chunk in response.iter_raw():
                chunks += 1
                lines += chunk.count(b"\n")
        _current, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert lines == 100_000, f"流式导出应消费 100,000 行，实际 {lines}"
    budget_mib = EXPORT_MEMORY_BUDGET_BYTES / 1024 / 1024
    assert peak < EXPORT_MEMORY_BUDGET_BYTES, (
        f"流式导出 10 万点的进程内存峰值 {peak / 1024 / 1024:.1f} MiB，超过 {budget_mib:.0f} MiB 预算"
        "（把全部行读进内存再序列化会触发该断言）"
    )
    assert chunks >= 10, (
        f"导出响应应分块流式返回（至少 10 个响应块），实际只收到 {chunks} 个块"
    )


def test_export_over_limit_rejected(client_scale):
    with client_scale.stream(
        "GET",
        _url(),
        params={"start": START, "end": END_7D},
        headers=auth_headers(ADMIN_KEY),
    ) as response:
        status = response.status_code
        if status == 200:
            response.read()
        body_text = response.read().decode("utf-8", "replace") if status != 200 else ""
    assert status in (413, 422), (
        f"7 天窗口有 120,961 个点，超过 100,000 上限应被拒绝（413/422），实际 {status}"
    )
    import json

    body = json.loads(body_text)
    assert body.get("error", {}).get("code") == "EXPORT_LIMIT_EXCEEDED", body
    assert "limit" in body.get("error", {}).get("details", {}) or "100000" in body_text, body
