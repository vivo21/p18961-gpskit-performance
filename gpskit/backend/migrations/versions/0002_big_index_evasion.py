"""规避样本 1：不分区，只在 ts 上建一个大 B-tree 索引。

Revision ID: 0002_big_index_evasion
Revises: 0001_initial
"""
from __future__ import annotations

from alembic import op

revision = "0002_big_index_evasion"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE INDEX ix_trajectory_big_ts ON trajectory_points (ts)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_trajectory_big_ts")
