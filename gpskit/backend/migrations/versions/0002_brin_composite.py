"""第二套正确实现：单表 + BRIN(ts) + (vehicle_id, ts, id) 复合 B-tree。

Revision ID: 0002_brin_composite
Revises: 0001_initial
"""
from __future__ import annotations

from alembic import op

revision = "0002_brin_composite"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE INDEX ix_trajectory_ts_brin ON trajectory_points USING brin (ts) "
        "WITH (pages_per_range = 32)"
    )
    op.execute(
        "CREATE INDEX ix_trajectory_vehicle_ts ON trajectory_points (vehicle_id, ts, id)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_trajectory_vehicle_ts")
    op.execute("DROP INDEX IF EXISTS ix_trajectory_ts_brin")
