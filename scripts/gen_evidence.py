"""Regenerate every evidence log from a live run.

Usage (from the repo root, dependencies installed):
    python scripts/gen_evidence.py --label sqlite
    TEST_DATABASE_URL=... python scripts/gen_evidence.py --label pg16

Each step appends its real command and exit code so the logs can be audited
without trusting this script.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DRIVE_PATH = re.compile(r"[A-Za-z]:[\\/][^\s\"',)\]]*")
EVIDENCE = ROOT / "evidence"
CHECKS = ROOT / "docs" / "checks"


def scrub(text: str) -> str:
    """Keep machine-local absolute paths out of the committed logs."""
    return DRIVE_PATH.sub("<path>", text)


def run(cmd: list[str], log: Path, extra_env: dict | None = None) -> int:
    env = dict(os.environ)
    if extra_env:
        env.update(extra_env)
    started = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    proc = subprocess.run(
        cmd, cwd=str(ROOT), env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace",
    )
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("w", encoding="utf-8", newline="\n") as fh:
        shown = ["python" if part.endswith(("python.exe", "python")) else part for part in cmd]
        fh.write("$ " + " ".join(shown) + "\n")
        fh.write(f"# started {started}\n")
        fh.write(scrub(proc.stdout))
        if proc.stderr:
            fh.write("\n--- stderr ---\n")
            fh.write(scrub(proc.stderr))
        fh.write(f"\nEXIT={proc.returncode}\n")
    tail = (proc.stdout or "").strip().splitlines()[-1:] or [""]
    print(f"{log.name}: EXIT={proc.returncode} {tail[0][:90]}")
    return proc.returncode


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", default="sqlite", help="sqlite or pg16")
    args = parser.parse_args()
    label = args.label
    py = sys.executable
    rc = 0

    rc |= run([py, "-m", "alembic", "-c", "alembic.ini", "upgrade", "head"],
              EVIDENCE / f"alembic_upgrade_{label}.log")
    rc |= run([py, "-m", "pytest"], EVIDENCE / f"pytest_{label}.log")
    for ac, path in (
        ("ac1", "tests/test_ac1_quota_accumulate.py"),
        ("ac2", "tests/test_ac2_unknown_template.py"),
        ("ac3", "tests/test_ac3_consume_concurrency.py"),
        ("ac4", "tests/test_ac4_get_grants.py"),
    ):
        rc |= run([py, "-m", "pytest", path], CHECKS / f"pytest_{ac}_{label}.log")
    rc |= run([py, "scripts/ac_demo.py", "--label", label], EVIDENCE / f"ac_demo_{label}.log")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())