#!/usr/bin/env bash
# Futures metrics: static coupling (gated by check_ratchet.py) and change history (report only).
# Usage: bash tools/futures/run.sh [--static-only]     Outputs go to reports/futures/ (git-ignored).
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
mkdir -p reports/futures
F=tools/futures
R=reports/futures
PY=${PY:-uv run --locked python}

# --- Python static: production modules of the Django project in app/ ---
# Tests and migrations import everything; counting them would inflate Ca and propagation cost.
PYTHONPATH=app $PY $F/graph_python.py documents poc \
  --exclude '*.tests' '*.tests.*' '*.migrations' '*.migrations.*' --out $R/graph-py.json
$PY $F/static_metrics.py $R/graph-py.json --sep . --package-depth 2 --out $R/static-py.json

# --- per-file complexity (Python + hand-written JS) ---
$PY $F/complexity.py --repo . --ext .py .js .cjs \
  --exclude '*/tests/*' '*/migrations/*' '*.test.cjs' test_foundry.py vulture_whitelist.py \
  --out $R/complexity.json

# --- history (skipped with --static-only) ---
if [[ "${1:-}" != "--static-only" ]]; then
  # Window anchored to HEAD's commit date, so the same commit gives the same report.
  since=$($PY -c "import datetime as d,sys; t=d.date.fromisoformat(sys.argv[1][:10]); print(t.replace(year=t.year-1))" \
    "$(git log -1 --format=%cI)")
  $PY $F/git_history.py --repo . --since "$since" \
    --include app/ phase1/ deploy/ paperless-ai/ --module-depth 3 \
    --exclude "*.lock" "*lock.json" "*.min.js" "*.snap" "*.svg" "*.png" "*.md" \
              "*/migrations/*" "*/__generated__/*" "*.d.ts" "*_pb2.py" "*.pyi" \
              "*.pdf" "*/fixtures/*" "*.txt" "*.json" \
    --complexity $R/complexity.json --out $R/history.json
fi
