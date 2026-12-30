"""把轨迹表改造成按月 RANGE 原生分区并建立 (vehicle_id, ts, id) 复合索引。

Revision ID: 0002_partition_trajectory
Revises: 0001_initial
"""
from __future__ import annotations

from datetime import datetime, timezone

from alembic import op

revision = "0002_partition_trajectory"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def _month_bounds(year: int, month: int) -> tuple[datetime, datetime]:
    lower = datetime(year, month, 1, tzinfo=timezone.utc)
    if month == 12:
        upper = datetime(year + 1, 1, 1, tzinfo=timezone.utc)
    else:
        upper = datetime(year, month + 1, 1, tzinfo=timezone.utc)
    return lower, upper


def upgrade() -> None:
    op.execute("DROP TABLE trajectory_points")
    op.execute("CREATE SEQUENCE IF NOT EXISTS trajectory_points_id_seq")
    op.execute(
        """
        CREATE TABLE trajectory_points (
            id bigint NOT NULL DEFAULT nextval('trajectory_points_id_seq'),
            vehicle_id integer NOT NULL REFERENCES vehicles(id),
            ts timestamptz NOT NULL,
            lat double precision NOT NULL,
            lon double precision NOT NULL,
            speed_kmh double precision NOT NULL,
            heading double precision,
            mileage_km double precision,
            CONSTRAINT trajectory_points_pkey PRIMARY KEY (id, ts)
        ) PARTITION BY RANGE (ts)
        """
    )
    for year in range(2025, 2028):
        for month in range(1, 13):
            lower, upper = _month_bounds(year, month)
            name = f"tp_{year}_{month:02d}"
            op.execute(
                f"CREATE TABLE {name} "
                f"PARTITION OF trajectory_points FOR VALUES FROM ('{lower.isoformat()}') "
                f"TO ('{upper.isoformat()}')"
            )
            # 每个叶子分区各自建 (vehicle_id, ts, id) 复合索引；父表不建分区索引。
            op.execute(
                f"CREATE INDEX {name}_vehicle_ts_idx ON {name} (vehicle_id, ts, id)"
            )


def downgrade() -> None:
    op.execute("DROP TABLE trajectory_points")
    op.execute("CREATE SEQUENCE IF NOT EXISTS trajectory_points_id_seq")
    op.execute(
        """
        CREATE TABLE trajectory_points (
            id bigint NOT NULL DEFAULT nextval('trajectory_points_id_seq'),
            vehicle_id integer NOT NULL REFERENCES vehicles(id),
            ts timestamptz NOT NULL,
            lat double precision NOT NULL,
            lon double precision NOT NULL,
            speed_kmh double precision NOT NULL,
            heading double precision,
            mileage_km double precision,
            CONSTRAINT trajectory_points_pkey PRIMARY KEY (id)
        )
        """
    )
    op.execute("CREATE INDEX ix_trajectory_points_vehicle_id ON trajectory_points (vehicle_id)")
