# Engineering guardrails. `just check` is the single gate: it fails on any violation.
# Needs: uv, just, node/npm, Docker (test Postgres + gitleaks). On Windows run from Git Bash or PowerShell
# with Git for Windows installed (recipes use bash).

set shell := ["bash", "-euo", "pipefail", "-c"]
set windows-shell := ["bash", "-euo", "pipefail", "-c"]

gitleaks_image := "zricethezav/gitleaks:v8.30.1"
test_db := "document-lab-test-db"
manage := "uv run python app/manage.py"
# Branch that PRs merge into; CI sets origin/<base>. Diff coverage measures lines changed since the merge-base.
diff_base := env("DIFF_BASE", "main")
# Bootstrap only: main predates app/ being tracked, so the guardrails PR itself would count the whole project as
# "changed". Until main contains this commit, diff coverage starts here. Self-expiring; delete after merge.
coverage_bootstrap := "36de1e3"
requirements_flags := "--frozen --no-dev --no-emit-project --no-hashes --no-header --no-annotate --quiet"

export DJANGO_SETTINGS_MODULE := "poc.settings.test"
# A throwaway key so `check --deploy` validates prod settings without real secrets.
export DJANGO_SECRET_KEY := sha256(uuid()) + sha256(uuid())
export DJANGO_ALLOWED_HOSTS := '["lab.example.com"]'

default: check

# Install the locked toolchain, static assets and git hooks.
setup:
    uv sync --locked
    cd app && npm ci --ignore-scripts
    uv run pre-commit install

# Start the disposable Postgres used by tests and migration linting (port 55439).
db:
    docker start {{ test_db }} >/dev/null 2>&1 || docker run -d --name {{ test_db }} \
        -e POSTGRES_USER=postgres -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=documents \
        -p 127.0.0.1:55439:5432 postgres:18 >/dev/null
    until docker exec {{ test_db }} pg_isready -U postgres -d documents >/dev/null 2>&1; do sleep 1; done

# Every guardrail, in order. Stops at the first failure.
check: lock requirements-check format lint js types architecture hygiene templates django tests diff-coverage security

lock:
    uv lock --check

# Regenerate app/requirements*.txt from uv.lock. recovery.py snapshots them into backups; never edit by hand.
requirements out="app":
    { echo "# Generated from uv.lock by 'just requirements'. Do not edit."; uv export {{ requirements_flags }}; } \
        > "{{ out }}/requirements.txt"
    { echo "# Optional Windows OCR extra. Generated from uv.lock by 'just requirements'. Do not edit."; \
        comm -13 <(uv export {{ requirements_flags }} | LC_ALL=C sort) \
                 <(uv export {{ requirements_flags }} --extra ocr | LC_ALL=C sort); } > "{{ out }}/requirements-ocr.txt"

# Fails if app/requirements*.txt have drifted from uv.lock.
requirements-check:
    tmp=$(mktemp -d) && trap 'rm -rf "$tmp"' EXIT && "{{ just_executable() }}" requirements "$tmp" \
        && diff -u app/requirements.txt "$tmp/requirements.txt" && diff -u app/requirements-ocr.txt "$tmp/requirements-ocr.txt" \
        || { echo "app/requirements*.txt are out of date with uv.lock: run 'just requirements'" >&2; exit 1; }

format:
    uv run ruff format --check

lint:
    uv run ruff check

# Lint and format-check the browser JavaScript (app/biome.json).
js:
    cd app && npx --no-install biome ci .

types:
    uv run mypy

architecture:
    PYTHONPATH=app uv run lint-imports .importlinter

hygiene:
    uv run deptry .
    uv run vulture
    uv run pre-commit run django-upgrade --all-files

templates:
    uv run djlint app/documents/templates --lint
    uv run djlint app/documents/templates --check

django:
    {{ manage }} check --fail-level WARNING
    {{ manage }} makemigrations --check --dry-run
    {{ manage }} check --deploy --fail-level WARNING --settings=poc.settings.prod
    {{ manage }} lintmigrations

tests:
    uv run pytest

# Lines changed since the branch point must be >=90% covered: the project-wide floor alone lets a new untested
# module in while the average stays above it. Reads the coverage.xml that `tests` writes.
diff-coverage: tests
    base=$(git merge-base HEAD "{{ diff_base }}"); \
    if git merge-base --is-ancestor "$base" {{ coverage_bootstrap }} 2>/dev/null; then base={{ coverage_bootstrap }}; fi; \
    uv run diff-cover coverage.xml --compare-branch="$base" --include-untracked --fail-under=90

security: audit npm-audit secrets

audit:
    uv export --frozen --all-groups --all-extras --no-emit-project --quiet --output-file .audit-requirements.txt
    status=0; uv run pip-audit --strict --require-hashes --disable-pip -r .audit-requirements.txt || status=$?; rm -f .audit-requirements.txt; exit $status

# Every npm package, runtime and dev, at any severity (matches pip-audit --strict over all groups).
npm-audit:
    cd app && npm audit --audit-level=low

# Scan every tracked or new (non-ignored) file; worktree-safe, no host gitleaks install needed.
secrets:
    git ls-files -z --cached --others --exclude-standard | tar --null --ignore-failed-read -T - -cf - \
        | docker run --rm -i --entrypoint sh {{ gitleaks_image }} -c \
            'mkdir /scan && tar -xf - -C /scan && gitleaks dir /scan --redact --no-banner'
