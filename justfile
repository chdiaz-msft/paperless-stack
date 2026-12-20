# Engineering guardrails. `just check` is the single gate: it fails on any violation.
# Needs: uv, just, node/npm, Docker (test Postgres + gitleaks). On Windows run from Git Bash or PowerShell
# with Git for Windows installed (recipes use bash).

set shell := ["bash", "-euo", "pipefail", "-c"]
set windows-shell := ["bash", "-euo", "pipefail", "-c"]

gitleaks_image := "zricethezav/gitleaks:v8.30.1"
test_db := "document-lab-test-db"
manage := "uv run python app/manage.py"

export DJANGO_SETTINGS_MODULE := "poc.settings.test"
# A throwaway key so `check --deploy` validates prod settings without real secrets.
export DJANGO_SECRET_KEY := sha256(uuid()) + sha256(uuid())
export DJANGO_ALLOWED_HOSTS := '["lab.example.com"]'

default: check

# Install the locked toolchain, static assets and git hooks.
setup:
    uv sync --locked
    cd app && npm ci --omit=dev --ignore-scripts
    uv run pre-commit install

# Start the disposable Postgres used by tests and migration linting (port 55439).
db:
    docker start {{ test_db }} >/dev/null 2>&1 || docker run -d --name {{ test_db }} \
        -e POSTGRES_USER=postgres -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=documents \
        -p 127.0.0.1:55439:5432 postgres:18 >/dev/null
    until docker exec {{ test_db }} pg_isready -U postgres -d documents >/dev/null 2>&1; do sleep 1; done

# Every guardrail, in order. Stops at the first failure.
check: lock format lint types architecture futures hygiene templates django tests security

lock:
    uv lock --check

format:
    uv run ruff format --check

lint:
    uv run ruff check

types:
    uv run mypy

architecture:
    PYTHONPATH=app uv run lint-imports .importlinter

# Static coupling ratchet: no new import cycles, propagation cost may not rise > 1pp. See tools/futures/README.md.
futures:
    bash tools/futures/run.sh --static-only
    uv run python tools/futures/check_ratchet.py tools/futures/baseline-static-py.json reports/futures/static-py.json

# Full futures report incl. change history (hotspots, change coupling). Report only, never a gate.
futures-report:
    bash tools/futures/run.sh

# Accept the current static metrics as the new baseline (only after an improvement, or a reviewed regression).
futures-baseline:
    bash tools/futures/run.sh --static-only
    cp reports/futures/static-py.json tools/futures/baseline-static-py.json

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

security: audit secrets

audit:
    uv export --frozen --all-groups --all-extras --no-emit-project --quiet --output-file .audit-requirements.txt
    status=0; uv run pip-audit --strict --require-hashes --disable-pip -r .audit-requirements.txt || status=$?; rm -f .audit-requirements.txt; exit $status

# Scan every tracked or new (non-ignored) file; worktree-safe, no host gitleaks install needed.
secrets:
    git ls-files -z --cached --others --exclude-standard | tar --null --ignore-failed-read -T - -cf - \
        | docker run --rm -i --entrypoint sh {{ gitleaks_image }} -c \
            'mkdir /scan && tar -xf - -C /scan && gitleaks dir /scan --redact --no-banner'
