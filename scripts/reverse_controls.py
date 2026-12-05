"""Mutation controls: break one rule at a time, prove the suite turns red.

Each control rewrites a single line of app/service.py, runs the targeted test
file, expects a non-zero exit, then restores the file byte for byte. A control
that stays green means the guard it targets is not actually tested.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVICE = ROOT / "app" / "service.py"
REGISTRY = ROOT / "app" / "registry.py"
SCHEMAS = ROOT / "app" / "schemas.py"

CONTROLS = [
    {
        "name": "accept without the 20-send ceiling",
        "file": SERVICE,
        "old": "                else_=MAX_QUOTA_PER_TEMPLATE,",
        "new": "                else_=SubscriptionGrant.quota + 1,  # CONTROL",
        "expect": "tests/test_ac1_quota_accumulate.py",
        "log": "reverse-control-1-ceiling.log",
    },
    {
        "name": "consume without the quota > 0 predicate",
        "file": SERVICE,
        "old": "            SubscriptionGrant.quota > 0,\n",
        "new": "            SubscriptionGrant.quota >= 0,  # CONTROL\n",
        "expect": "tests/test_ac3_consume_concurrency.py",
        "log": "reverse-control-2-consume-guard.log",
    },
    {
        "name": "template registry not validated",
        "file": SCHEMAS,
        "old": "        if not is_registered(value):\n",
        "new": "        if False:  # CONTROL\n",
        "expect": "tests/test_ac2_unknown_template.py",
        "log": "reverse-control-3-registry.log",
    },
    {
        "name": "always_rejected never persisted",
        "file": SERVICE,
        "old": "                mark_always_rejected(session, grant, True)\n",
        "new": "                pass  # CONTROL\n",
        "expect": "tests/test_ac4_get_grants.py",
        "log": "reverse-control-4-always-rejected.log",
    },
    {
        "name": "idempotency check removed",
        "file": SERVICE,
        "old": "    if not request_id:\n        return False\n",
        "new": "    if False:  # CONTROL\n        return False\n",
        "expect": "tests/test_ac1_quota_accumulate.py",
        "log": "reverse-control-5-idempotency.log",
    },
]


DRIVE_PATH = re.compile(r"[A-Za-z]:[\\/][^\s\"',)\]]*")


def scrub(text: str) -> str:
    """Keep machine-local absolute paths out of the committed logs."""
    text = text.replace(str(ROOT), "<repo>")
    text = DRIVE_PATH.sub("<repo>", text)
    return text


def run_tests(target: str) -> tuple[int, str]:
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", target],
        cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    return proc.returncode, scrub((proc.stdout or "") + (proc.stderr or ""))


def main() -> int:
    out_dir = ROOT / "docs" / "checks"
    out_dir.mkdir(parents=True, exist_ok=True)
    summary: list[str] = []
    failures = 0
    for index, control in enumerate(CONTROLS, start=1):
        path: Path = control["file"]
        original = path.read_text(encoding="utf-8")
        if control["old"] not in original:
            print(f"CONTROL {index} SKIPPED - anchor not found")
            summary.append(f"{index}|{control['name']}|anchor-missing|skipped|{control['log']}")
            failures += 1
            continue
        mutated = original.replace(control["old"], control["new"], 1)
        path.write_text(mutated, encoding="utf-8", newline="\n")
        try:
            code, output = run_tests(control["expect"])
        finally:
            path.write_text(original, encoding="utf-8", newline="\n")
        verdict = "RED" if code != 0 else "STILL-GREEN"
        if code == 0:
            failures += 1
        (out_dir / control["log"]).write_text(
            f"# control {index}: {control['name']}\n"
            f"# mutated file: {path.relative_to(ROOT).as_posix()}\n"
            f"# targeted test: {control['expect']}\n"
            f"# expected: non-zero exit\n" + output + f"\nEXIT={code}\n" + f"# verdict: {verdict}\n",
            encoding="utf-8", newline="\n",
        )
        print(f"control {index} {verdict}: {control['name']} -> {control['log']}")
        summary.append(f"{index}|{control['name']}|{verdict}|EXIT={code}|{control['log']}")

    code, output = run_tests("tests")
    (out_dir / "reverse-control-restore.log").write_text(
        "# full suite after restoring every mutation\n" + output + f"\nEXIT={code}\n",
        encoding="utf-8", newline="\n",
    )
    if code != 0:
        failures += 1
    (out_dir / "reverse-controls.log").write_text(
        "# control | mutation | verdict | exit | log\n"
        + "\n".join(summary)
        + f"\n# restored suite EXIT={code}\n",
        encoding="utf-8",
        newline="\n",
    )
    print(f"restored suite EXIT={code}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())