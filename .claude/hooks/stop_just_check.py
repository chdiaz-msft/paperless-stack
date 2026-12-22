"""Stop hook: Claude may only finish once `just check` passes (Done = `just check` passes locally)."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    try:
        result = subprocess.run(
            ["just", "check"], cwd=ROOT, capture_output=True, text=True, check=False, timeout=1200
        )
    except FileNotFoundError:
        sys.stderr.write("`just` is not installed; run `uv tool install rust-just`, then `just setup`.\n")
        return 2
    except subprocess.TimeoutExpired:
        sys.stderr.write("`just check` timed out after 20 minutes.\n")
        return 2
    if result.returncode == 0:
        return 0
    output = (result.stdout + result.stderr).strip()
    sys.stderr.write(
        "`just check` failed, so the task is not done. Fix the cause; never weaken a guardrail "
        "(no lowered thresholds, removed rules or widened ignores). Last output:\n"
    )
    sys.stderr.write(output[-6000:] + "\n")
    return 2


if __name__ == "__main__":
    sys.exit(main())
