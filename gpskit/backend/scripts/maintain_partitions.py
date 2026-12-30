"""月份分区维护命令（幂等）。

    python scripts/maintain_partitions.py --start 2025-01 --end 2027-12
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy.orm import Session  # noqa: E402

from app.db import get_engine_v2  # noqa: E402
from app.partitioning import maintain, parse_month  # noqa: E402
from app.errors import AppError  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="ensure monthly partitions")
    parser.add_argument("--start", default="2025-01")
    parser.add_argument("--end", default="2027-12")
    args = parser.parse_args()
    try:
        with Session(get_engine_v2()) as session:
            result = maintain(session, parse_month(args.start), parse_month(args.end))
            session.commit()
    except AppError as exc:
        print(json.dumps({"error": {"code": exc.code, "message": exc.message}}, ensure_ascii=False))
        raise SystemExit(1)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
