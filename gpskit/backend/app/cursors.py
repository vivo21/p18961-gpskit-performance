"""键集分页游标（对客户端不透明，服务端严格校验）。"""
from __future__ import annotations

import base64
from datetime import datetime, timezone

from .errors import AppError


def encode_cursor(ts: datetime, point_id: int) -> str:
    raw = f"{int(round(ts.timestamp() * 1_000_000))}:{int(point_id)}"
    return base64.urlsafe_b64encode(raw.encode("ascii")).decode("ascii").rstrip("=")


def decode_cursor(value: str) -> tuple[datetime, int]:
    try:
        padded = value + "=" * (-len(value) % 4)
        raw = base64.urlsafe_b64decode(padded.encode("ascii")).decode("ascii")
        micros_text, id_text = raw.split(":", 1)
        ts = datetime.fromtimestamp(int(micros_text) / 1_000_000, tz=timezone.utc)
        return ts, int(id_text)
    except Exception as exc:  # noqa: BLE001
        raise AppError("INVALID_CURSOR", "分页游标不合法", 422) from exc
