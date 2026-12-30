"""统一判分入口：32 项 = 51? 不——固定 7 组 32 例（分区 6、轨迹 5、最新位置 4、降采样 5、日汇总 6、导出 3、回归 3）。

用法（仓库根目录，已按 README 准备 PostgreSQL 与 Python 3.13 环境）：
    python verifier/run_verifier.py

环境变量：
    GPSKIT_ADMIN_DSN  PostgreSQL 管理员连接串（默认 postgresql://postgres@127.0.0.1:5433/postgres）
    PGPASSWORD        或使用 pgpass；不要把口令写进仓库
    GPSKIT_SCALE_DSN  可选：复用已经灌好 3100 万行的规模库（跳过本次 seed）
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

VERIFIER_DIR = Path(__file__).resolve().parent
REPO_ROOT = VERIFIER_DIR.parent
EXPECTED_TESTS = 32


def main() -> int:
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONPATH"] = str(VERIFIER_DIR) + os.pathsep + env.get("PYTHONPATH", "")
    with tempfile.TemporaryDirectory(prefix="gpskit-verifier-") as tmp:
        xml_path = Path(tmp) / "junit.xml"
        cmd = [
            sys.executable,
            "-m",
            "pytest",
            str(VERIFIER_DIR),
            "-q",
            "-p",
            "no:cacheprovider",
            "--rootdir",
            str(VERIFIER_DIR),
            f"--junitxml={xml_path}",
        ]
        started = time.monotonic()
        code = subprocess.call(cmd, cwd=str(REPO_ROOT), env=env)
        elapsed = time.monotonic() - started
        total = failures = errors = skipped = 0
        if xml_path.exists():
            root = ET.parse(xml_path).getroot()
            suites = root.findall("testsuite") or ([root] if root.tag == "testsuite" else [])
            for suite in suites:
                total += int(suite.get("tests", 0))
                failures += int(suite.get("failures", 0))
                errors += int(suite.get("errors", 0))
                skipped += int(suite.get("skipped", 0))
        passed = total - failures - errors - skipped
        print(
            f"RESULT: {passed} passed, {failures + errors} failed, {skipped} skipped, "
            f"total={total}, elapsed={elapsed:.1f}s, exit={code}"
        )
        if total != EXPECTED_TESTS:
            print(f"RESULT CHECK FAILED: expected {EXPECTED_TESTS} tests, collected {total}")
            return 3
        if code != 0 or failures or errors or skipped:
            return 1
        print("RESULT: ALL 32 VERIFIER CASES PASSED")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
