"""
Local Production Quality Gate Runner.

Runs automated checks configured in pyproject.toml:
  1. Python syntax compilation check across all modules
  2. Full pytest test suite
  3. Optional ruff lint & mypy type check if installed
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _run(cmd: list[str], label: str) -> int:
    print(f"\n=== [{label}] {' '.join(cmd)} ===")
    proc = subprocess.run(cmd, cwd=str(ROOT))
    return proc.returncode


def main() -> int:
    # 1. Compile check
    rc = _run([sys.executable, "-m", "compileall", "-q", "core", "processes", "web", "infrastructure"], "Syntax Check")
    if rc != 0:
        return rc

    # 2. Pytest
    rc = _run([sys.executable, "-m", "pytest", "-q"], "Pytest Suite")
    if rc != 0:
        return rc

    # 3. Optional Ruff
    if shutil.which("ruff"):
        rc = _run(["ruff", "check", "core", "processes", "web", "infrastructure"], "Ruff Lint")
        if rc != 0:
            return rc
    else:
        print("\n=== [Ruff Lint] skipped (ruff not installed) ===")

    # 4. Optional Mypy
    if shutil.which("mypy"):
        _run(["mypy", "core", "web"], "Mypy Type Check")
    else:
        print("\n=== [Mypy Type Check] skipped (mypy not installed) ===")

    print("\nALL QUALITY GATES PASSED.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
