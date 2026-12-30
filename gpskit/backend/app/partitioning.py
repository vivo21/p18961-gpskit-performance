"""规避样本 1 的维护命令：单表 + 一个大 ts 索引；不做月分区，也不建 BRIN。"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy import text
from sqlalchemy.orm import Session

from .errors import AppError

BIG_INDEX = "ix_trajectory_big_ts"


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
        return f"trajectory_points_y{self.year}m{self.month:02d}"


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
    session.execute(text(f"CREATE INDEX IF NOT EXISTS {BIG_INDEX} ON trajectory_points (ts)"))
    return {
        "engine": "single-table-big-index",
        "created": [],
        "existing": [BIG_INDEX],
        "months_covered": [m.name() for m in month_range(start, end)],
    }


def maintain(session: Session, start: Month, end: Month) -> dict:
    result = ensure_partitions(session, start, end)
    session.commit()
    return result
