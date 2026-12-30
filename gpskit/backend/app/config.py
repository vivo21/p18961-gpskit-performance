"""运行时配置。

所有敏感值（数据库口令、API 密钥）都从环境变量读取；源码里只有本地演示用的
合成测试密钥，不对应任何真实服务。运行方式见仓库根目录 README.md。
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass

# 本地演示用合成密钥（可在 GPSKIT_API_KEYS 中覆盖为 JSON）：
#   {"key": {"role": "admin|operator|viewer", "fleet": "*|north|south"}}
DEFAULT_DEV_API_KEYS = {
    "gps-admin-local": {"role": "admin", "fleet": "*"},
    "gps-viewer-local": {"role": "viewer", "fleet": "*"},
    "gps-north-local": {"role": "operator", "fleet": "north"},
}


@dataclass(frozen=True)
class Settings:
    database_url: str
    tz_name: str
    offline_after_seconds: int
    stop_speed_kmh: float
    overspeed_kmh: float
    max_interval_seconds: int
    export_max_points: int
    max_window_days: int
    default_track_hours: int
    trajectory_default_limit: int
    trajectory_max_limit: int
    api_keys: dict


def get_settings() -> Settings:
    raw_keys = os.environ.get("GPSKIT_API_KEYS")
    keys = json.loads(raw_keys) if raw_keys else dict(DEFAULT_DEV_API_KEYS)
    return Settings(
        database_url=(
            os.environ.get("GPSKIT_DATABASE_URL")
            or os.environ.get("DATABASE_URL")
            or ""
        ),
        tz_name=os.environ.get("GPSKIT_TZ", "Asia/Shanghai"),
        offline_after_seconds=int(os.environ.get("GPSKIT_OFFLINE_AFTER_SECONDS", "300")),
        stop_speed_kmh=float(os.environ.get("GPSKIT_STOP_SPEED_KMH", "3")),
        overspeed_kmh=float(os.environ.get("GPSKIT_OVERSPEED_KMH", "80")),
        max_interval_seconds=int(os.environ.get("GPSKIT_MAX_INTERVAL_SECONDS", "900")),
        export_max_points=int(os.environ.get("GPSKIT_EXPORT_MAX_POINTS", "100000")),
        max_window_days=int(os.environ.get("GPSKIT_MAX_WINDOW_DAYS", "7")),
        default_track_hours=int(os.environ.get("GPSKIT_DEFAULT_TRACK_HOURS", "24")),
        trajectory_default_limit=int(os.environ.get("GPSKIT_TRAJECTORY_LIMIT", "500")),
        trajectory_max_limit=int(os.environ.get("GPSKIT_TRAJECTORY_MAX_LIMIT", "2000")),
        api_keys=keys,
    )
