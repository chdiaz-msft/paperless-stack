"""PostToolUse hook: auto-fix and format any edited Python file under app/ with ruff.

Exit 2 feeds remaining (unfixable) violations back to Claude so it fixes them next.
"""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    event = json.load(sys.stdin)
    raw = (event.get("tool_input") or {}).get("file_path")
    if not raw or not raw.endswith((".py", ".pyi")):
        return 0
    path = Path(raw).resolve()
    if not path.is_file() or not path.is_relative_to(ROOT / "app"):
        return 0
    ruff = ["uv", "run", "--no-sync", "ruff"]
    for step in (["check", "--fix"], ["format"]):
        subprocess.run([*ruff, *step, "--force-exclude", str(path)], cwd=ROOT, capture_output=True, check=False)
    remaining = subprocess.run(
        [*ruff, "check", "--force-exclude", "--output-format", "concise", str(path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if remaining.returncode:
        sys.stderr.write(f"ruff still reports violations in {path.name}; fix them (never widen ignores):\n")
        sys.stderr.write(remaining.stdout[-4000:])
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
