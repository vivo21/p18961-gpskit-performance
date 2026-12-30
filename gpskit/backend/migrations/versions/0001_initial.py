"""初始表结构：车辆、司机、轨迹点（单表）、最新位置、日汇总。

Revision ID: 0001_initial
Revises:
"""
from __future__ import annotations

from alembic import op

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE vehicles (
            id integer PRIMARY KEY,
            plate_no varchar(32) NOT NULL UNIQUE,
            driver_name varchar(64) NOT NULL,
            driver_phone varchar(32),
            fleet varchar(16) NOT NULL,
            model varchar(64),
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE TABLE drivers (
            id integer PRIMARY KEY,
            name varchar(64) NOT NULL,
            license_no varchar(32) NOT NULL,
            phone varchar(32),
            vehicle_id integer REFERENCES vehicles(id)
        )
        """
    )
    op.execute("CREATE SEQUENCE trajectory_points_id_seq")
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
    op.execute(
        """
        CREATE TABLE vehicle_latest_positions (
            vehicle_id integer PRIMARY KEY REFERENCES vehicles(id),
            ts timestamptz NOT NULL,
            lat double precision NOT NULL,
            lon double precision NOT NULL,
            speed_kmh double precision NOT NULL,
            updated_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE TABLE daily_vehicle_stats (
            vehicle_id integer NOT NULL REFERENCES vehicles(id),
            stat_date date NOT NULL,
            distance_km double precision NOT NULL DEFAULT 0,
            stop_seconds integer NOT NULL DEFAULT 0,
            overspeed_count integer NOT NULL DEFAULT 0,
            point_count integer NOT NULL DEFAULT 0,
            max_speed_kmh double precision,
            updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (vehicle_id, stat_date)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS daily_vehicle_stats")
    op.execute("DROP TABLE IF EXISTS vehicle_latest_positions")
    op.execute("DROP TABLE IF EXISTS trajectory_points")
    op.execute("DROP SEQUENCE IF EXISTS trajectory_points_id_seq")
    op.execute("DROP TABLE IF EXISTS drivers")
    op.execute("DROP TABLE IF EXISTS vehicles")
