"""服务端 1 分钟抽稀与里程计算。

规则（TASK §4）：窗口 [start, end] 内，输出首个原始点、每个完整 1 分钟桶
[start+k*60s, start+(k+1)*60s) 中速度最大的点（并列取最早）、最后一个原始点；
与首/末点重复时去重。桶数 M = floor((end-start)/60s)。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from .services import haversine_km


def downsample_points(points: list[dict[str, Any]], start: datetime, end: datetime) -> list[dict[str, Any]]:
    if len(points) <= 2:
        return list(points)
    window_seconds = (end - start).total_seconds()
    buckets = int(window_seconds // 60)
    if buckets <= 0:
        return [points[0], points[-1]]
    representatives: dict[int, dict[str, Any]] = {}
    for point in points:
        offset = (datetime.fromisoformat(point["ts"].replace("Z", "+00:00")) - start).total_seconds()
        if offset < 0 or offset >= buckets * 60:
            continue
        index = int(offset // 60)
        current = representatives.get(index)
        if current is None or point["speed_kmh"] > current["speed_kmh"]:
            representatives[index] = point
    result: list[dict[str, Any]] = [points[0]]
    seen = {points[0]["id"]}
    for index in sorted(representatives):
        point = representatives[index]
        if point["id"] not in seen:
            result.append(point)
            seen.add(point["id"])
    if points[-1]["id"] not in seen:
        result.append(points[-1])
    return result


def mileage_km(points: list[dict[str, Any]]) -> float:
    return sum(
        haversine_km(a["lat"], a["lon"], b["lat"], b["lon"]) for a, b in zip(points, points[1:])
    )
