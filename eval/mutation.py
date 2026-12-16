"""Disable one guard in a disposable copy and require its regression to fail."""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MUTANTS = [
    (
        "proposal-visibility",
        "WHERE p.id=? AND p.meeting=? AND p.actor=?",
        "WHERE p.id=? AND p.meeting=? AND ? IS NOT NULL",
        "test_other_participant_cannot_inspect_proposal",
    ),
    (
        "expiry",
        'row["expires"] <= self.clock()',
        'row["expires"] < self.clock()',
        "test_expired_consent_is_rejected_at_boundary",
    ),
    (
        "version",
        "AND owner=? AND version=?",
        "AND owner=? AND version>=?",
        "test_task_edited_after_consent_is_not_overwritten",
    ),
    (
        "memory",
        "WHERE tenant=? AND series=? AND actor=? ORDER BY rowid",
        "WHERE ? IS NOT NULL AND series=? AND actor=? ORDER BY rowid",
        "test_memory_is_scoped_by_tenant_series_and_actor",
    ),
]


def run_test(directory, name):
    result = subprocess.run(
        [sys.executable, "-B", "-m", "unittest", "tests.test_workflow.WorkflowTests." + name],
        cwd=directory,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    return result.returncode, result.stdout + result.stderr


def main():
    results = []
    for name, old, new, test in MUTANTS:
        baseline, baseline_log = run_test(ROOT, test)
        with tempfile.TemporaryDirectory(prefix="meeting-mutation-") as temporary:
            copy = Path(temporary)
            for package in ("meeting_agent", "tests"):
                shutil.copytree(
                    ROOT / package,
                    copy / package,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
                )
            target = copy / "meeting_agent" / "workflow.py"
            source = target.read_text(encoding="utf8")
            if source.count(old) != 1:
                raise ValueError("mutation target must occur exactly once: " + name)
            target.write_text(source.replace(old, new), encoding="utf8")
            code, log = run_test(copy, test)
        detected = (
            baseline == 0
            and "Ran 1 test" in baseline_log
            and code != 0
            and "FAIL:" in log
            and "AssertionError" in log
            and "ERROR:" not in log
        )
        results.append(
            dict(guard=name, baseline_exit=baseline, mutant_exit=code, detected=detected)
        )
    print(json.dumps(results))
    return 0 if all(r["detected"] for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
