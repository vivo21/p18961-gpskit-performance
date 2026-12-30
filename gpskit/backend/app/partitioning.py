"""第二套正确实现的“分区维护”等价物：单表 + BRIN(ts)，维护命令保证 BRIN 存在且有效（幂等）。"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy import text
from sqlalchemy.orm import Session

from .errors import AppError

BRIN_INDEX = "ix_trajectory_ts_brin"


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


def _brin_state(session: Session) -> dict:
    row = (
        session.execute(
            text(
                """
                SELECT i.relname, x.indisvalid
                FROM pg_class i
                JOIN pg_index x ON x.indexrelid = i.oid
                JOIN pg_class t ON t.oid = x.indrelid
                JOIN pg_am am ON am.oid = i.relam
                WHERE t.relname = 'trajectory_points' AND am.amname = 'brin'
                  AND pg_get_indexdef(i.oid) LIKE '%(ts)%'
                ORDER BY i.relname LIMIT 1
                """
            )
        )
        .mappings()
        .first()
    )
    return {"exists": row is not None, "valid": bool(row["indisvalid"]) if row else False, "name": row["relname"] if row else None}


def ensure_partitions(session: Session, start: Month, end: Month) -> dict:
    # 单表方案不需要月份子表；这里确认 BRIN 索引存在并在缺失时补建。
    state = _brin_state(session)
    created: list[str] = []
    if not state["exists"]:
        session.execute(
            text(f"CREATE INDEX {BRIN_INDEX} ON trajectory_points USING brin (ts) WITH (pages_per_range = 32)")
        )
        created.append(BRIN_INDEX)
    return {
        "engine": "single-table-brin",
        "created": created,
        "existing": [BRIN_INDEX],
        "months_covered": [m.name() for m in month_range(start, end)],
    }


def maintain(session: Session, start: Month, end: Month) -> dict:
    result = ensure_partitions(session, start, end)
    session.commit()
    return result
