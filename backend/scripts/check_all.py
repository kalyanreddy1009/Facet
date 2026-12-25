"""Run every check in this directory, and every module self-check.

    backend/.venv/bin/python scripts/check_all.py [--no-skips]

--no-skips makes a skipped suite fail the run. CI passes it: everything a suite
can need is installed there, so a skip means the setup broke.

There was no single command for this. Each suite ran on its own, which is
fine when you remember all of them — and is how three of them (feed dedup,
calendar sync, the agy roundtrip) sat broken for weeks after the multi-user
refactor moved the names they imported. Nothing was watching, because
watching meant remembering.

Discovery is by filename, so a new `test_*.py` is included the day it is
written. Each runs in its own process: they redirect FACET_* roots at import
time, and sharing an interpreter would mean the first one to import wins.
"""

import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent
PYTHON = sys.executable

# Modules with a `demo()`/`__main__` self-check, run as `python -m`.
SELF_CHECKS = [
    "services.auth",
    "services.identity",
    "services.paths",
    "services.health",
    "services.jobs",
    # Renders all seven resume templates and reads the text back out with the
    # same kind of extractor an ATS uses. Slower than the rest because it is
    # doing real work, and worth it: this is the check that caught tracked
    # capitals silently destroying section headings.
    "services.job_sources",
    "services.resume_templates",
    "control.store",
    "services.claims",
    "services.profile_schema",
    "services.skill_gaps",
]

# Needs a live, authenticated agy and writes into the real workspace.
# Excluded from the gate so check_all runs anywhere.
# test_resume_template is NOT here: it runs in the gate, and reports SKIP
# (exit 77) when WeasyPrint's native libs are missing rather than hiding it.
MANUAL = {"test_agy_roundtrip.py"}

#: Exit code meaning "ran, but some checks were skipped". Not a pass, not a
#: failure: the run reports SKIP with the reason, and the gate stays green.
SKIPPED_EXIT = 77


# `python -m services.auth` only resolves with the backend on the path, and
# relying on the caller's PYTHONPATH means this passes in one shell and fails
# in another.
#
# PYTHONIOENCODING: subprocess output on Windows can be non-ASCII (the
# resume check prints an em dash), and the console codepage would otherwise
# turn that into a crash in the child rather than a readable line.
ENV = {**os.environ, "PYTHONPATH": str(BACKEND), "PYTHONIOENCODING": "utf-8"}


def run(label: str, argv: list[str]) -> tuple[str, str, float]:
    start = time.perf_counter()
    result = subprocess.run(
        argv,
        cwd=BACKEND,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=ENV,
    )
    elapsed = time.perf_counter() - start
    if result.returncode == SKIPPED_EXIT:
        status = "SKIP"
    elif result.returncode == 0:
        status = "PASS"
    else:
        status = "FAIL"
    print(f"  {status}  {label:<24} {elapsed:5.1f}s")
    if status == "SKIP":
        lines = result.stdout.strip().splitlines()
        if lines:
            print(f"        {lines[-1]}")
    if status == "FAIL":
        tail = (result.stderr or result.stdout).strip().splitlines()[-6:]
        for line in tail:
            print(f"        {line}")
    return label, status, elapsed


def main() -> int:
    print("suites")
    results = [
        run(path.stem, [str(PYTHON), str(path)])
        for path in sorted(HERE.glob("test_*.py"))
        if path.name not in MANUAL
    ]

    print("self-checks")
    env_argv = [str(PYTHON), "-m"]
    results += [run(module, env_argv + [module]) for module in SELF_CHECKS]

    failed = [label for label, status, _ in results if status == "FAIL"]
    skipped = [label for label, status, _ in results if status == "SKIP"]
    passed = len(results) - len(failed) - len(skipped)
    total = sum(elapsed for _, _, elapsed in results)
    summary = f"\n{passed}/{len(results)} passed"
    if skipped:
        summary += f", {len(skipped)} skipped"
    print(f"{summary} in {total:.0f}s")
    if skipped:
        print("skipped: " + ", ".join(skipped))
    if failed:
        print("failed: " + ", ".join(failed))
    if skipped and "--no-skips" in sys.argv[1:]:
        return 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
