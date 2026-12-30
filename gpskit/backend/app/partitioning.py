"""月份分区维护（优化版：按月 RANGE 分区，DDL 幂等）。"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone

from sqlalchemy import text
from sqlalchemy.orm import Session

from .errors import AppError


@dataclass(frozen=True)
class Month:
    year: int
    month: int

    def first_day(self) -> date:
        return date(self.year, self.month, 1)

    def next_first_day(self) -> date:
        if self.month == 12:
            return date(self.year + 1, 1, 1)
        return date(self.year, self.month + 1, 1)

    def name(self) -> str:
        return f"tp_{self.year}_{self.month:02d}"


def parse_month(value: str) -> Month:
    try:
        year_s, month_s = value.split("-")
        year, month = int(year_s), int(month_s)
        if not (2000 <= year <= 2100 and 1 <= month <= 12):
            raise ValueError
        return Month(year, month)
    except Exception as exc:  # noqa: BLE001
        raise AppError("INVALID_MONTH", f"月份格式不合法：{value}（示例 2026-01）", 422) from exc


def month_range(start: Month, end: Month) -> list[Month]:
    if start.first_day() > end.first_day():
        raise AppError("INVALID_MONTH", "起始月份不能晚于结束月份", 422)
    months: list[Month] = []
    cur = start
    while cur.first_day() <= end.first_day():
        months.append(cur)
        if cur.month == 12:
            cur = Month(cur.year + 1, 1)
        else:
            cur = Month(cur.year, cur.month + 1)
    return months


def ensure_partitions(session: Session, start: Month, end: Month) -> dict:
    created: list[str] = []
    existing: list[str] = []
    for month in month_range(start, end):
        name = month.name()
        present = session.execute(
            text("SELECT to_regclass(:name) IS NOT NULL"), {"name": f"public.{name}"}
        ).scalar_one()
        if present:
            existing.append(name)
            continue
        lower = datetime(month.year, month.month, 1, tzinfo=timezone.utc)
        upper = datetime.combine(month.next_first_day(), datetime.min.time(), tzinfo=timezone.utc)
        sql = (
            f'CREATE TABLE IF NOT EXISTS {name} PARTITION OF trajectory_points '
            f"FOR VALUES FROM ('{lower.isoformat()}') TO ('{upper.isoformat()}')"
        )
        session.execute(text(sql))
        # 每个叶子分区各自建 (vehicle_id, ts, id) 复合索引（与父表分区索引等效）。
        session.execute(
            text(f"CREATE INDEX IF NOT EXISTS {name}_vehicle_ts_idx ON {name} (vehicle_id, ts, id)")
        )
        created.append(name)
    return {"engine": "monthly-partitions", "created": created, "existing": existing}


def maintain(session: Session, start: Month, end: Month) -> dict:
    result = ensure_partitions(session, start, end)
    session.commit()
    return result
