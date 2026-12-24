# Guardrails TODO

Every suppression, allowlist and scope exclusion in the guardrails is listed here. Rules:

- Never weaken a guardrail to make a check pass: no lowered thresholds, removed rules or widened ignores.
- A new `# noqa` / `# type: ignore` must name the specific code, carry a reason, and (if it is debt) be added below.
- When you fix an item, delete its suppression **and** its line here in the same change.

`just check` is the gate (see `justfile`). Coverage floor: **74.5%** project-wide (ratchet up only; see
`pyproject.toml`) and **90%** of lines changed since the merge-base (`diff-coverage`; never lower).

## Debt: fix and remove

### Complexity (ruff C901 / PLR09xx, line-scoped `# noqa ... -- pre-existing`)

Split these into smaller functions; drop the noqa when each is under the default limits
(complexity 10, 12 branches, 50 statements, 6 returns, 5 args).

| Location | Codes |
| --- | --- |
| `app/documents/extraction.py` `_verified_continuation` | C901, PLR0911, PLR0912 |
| `app/documents/extraction.py` `analyze` | C901, PLR0912, PLR0915 |
| `app/documents/extraction.py` `extract` | C901, PLR0912, PLR0915 |
| `app/documents/processing.py` `_vendor` | PLR0911 |
| `app/documents/processing.py` `prepare_headers` | C901 |
| `app/documents/processing.py` `_provenance` | PLR0913, PLR0917 |
| `app/documents/processing.py` `prepare_lines` | C901, PLR0912, PLR0915 |
| `app/documents/processing.py` `process_one` | C901 |
| `app/documents/regions.py` `locate` | C901 |
| `app/documents/sync.py` `_project` | C901, PLR0912, PLR0915 |
| `app/documents/views.py` `edit` | C901, PLR0912, PLR0915 |
| `app/documents/views.py` `review` | C901, PLR0911, PLR0912 |
| `app/documents/management/commands/backfill_lab.py` `import_records` | C901, PLR0912, PLR0915 |
| `app/documents/management/commands/rehearse.py` `handle` | C901, PLR0912 |
| `app/documents/management/commands/sync_lab.py` `handle` | C901 |
| `app/recovery.py` `main` | C901, PLR0912, PLR0915 |

### Operator CLIs (per-file ignores in `pyproject.toml`)

- `app/recovery.py`, `app/setup_repository.py`: `S603`, `S607`, `T201`. They shell out to `docker`/`psql` by
  bare name and report with `print`. Resolve executables with `shutil.which` (absolute paths) and write
  through `sys.stdout`/logging, then delete the entries.
- `app/documents/management/commands/lab_accounts.py`: `S603`, `S607` (`whoami`/`icacls` on Windows).
  Same fix.

### N+1 allowlist (`ZEAL_ALLOWLIST` in `app/poc/settings/test.py`)

- `documents.Source` / `get()`: `views.intake` calls `Source.objects.get_or_create` once per uploaded file.
  Batch the sha256 lookups (one `filter(sha256__in=...)`, then create the misses) and remove the entry.
  `test_intake.test_preservation_failure_does_not_queue_or_lose_siblings` patches `get_or_create`
  and must move with it.

### Migration linter (`MIGRATION_LINTER_OPTIONS["ignore_name"]` in `app/poc/settings/base.py`)

Applied before the linter existed; they cannot be rewritten without diverging from deployed databases.
Never add new names: new migrations must pass with warnings as errors.

- `0002_document_extraction_issues_document_group_position`: NOT NULL column added
- `0003_po_link_provenance`: NOT NULL column added
- `0004_structured_rows`: NOT NULL columns; `CREATE INDEX` without `CONCURRENTLY`
- `0005_search_indexes`: `CREATE`/`DROP INDEX` without `CONCURRENTLY`

Once every deployed database is past 0006, consider squashing to retire these names.

### Scope: code not yet under the guardrails

The guardrails cover `app/` (the Django project). Not yet covered: `phase1/` (fixture builders and probes),
`deploy/` (Azure scripts) and `test_foundry.py`. Running ruff on them today reports ~220 violations.
Bring them in one directory at a time: widen ruff `include`, mypy `files`, the pre-commit `files: ^app/` and
deptry `extend_exclude`, fixing violations as you go.

### Other

- `app/documents/management/commands/suggest_synthetic.py`: validate the model's JSON response with a
  Pydantic v2 model (external boundary) instead of hand-written checks.
- `app/requirements*.txt` are now generated from `uv.lock` (`just requirements`; `just requirements-check` fails
  on drift). They exist only because `recovery.py` lists them in its backup manifest: switch the manifest to
  `pyproject.toml` + `uv.lock`, then delete them and both recipes.
- `justfile` `coverage_bootstrap`: diff coverage starts at the guardrails commit, not the merge-base, because
  `main` predates `app/` being tracked. It stops applying once `main` contains that commit; delete the variable
  and its `if` line in `diff-coverage` after the guardrails PR merges.
- The Edge end-to-end test (`test_browser.py`, `browser.cjs`) is opt-in (`LAB_BROWSER=1`) and does not run in
  CI, so `review.js` behaviour is only covered by Biome's static checks. Run it in CI on headless Chromium.
- Coverage: Linux CI does not run the Windows-only ACL branch in `lab_accounts` (~0.12pp), so the shared
  floor is 74.5% against 74.75% measured on Windows. Raise it as coverage improves.

## Permanent: justified, not debt

| Where | What | Why |
| --- | --- | --- |
| `pyproject.toml` per-file | `TID251` in `**/repositories.py` | Repository modules are the one place raw SQL is allowed |
| `pyproject.toml` per-file | `S101`, `S105`, `S106`, `PLR2004` in tests | pytest asserts, fake credentials, literal expectations |
| `pyproject.toml` per-file | `E501`, `RUF012` in migrations | Generated code |
| `pyproject.toml` mypy | `untyped_calls_exclude = ["factory", "pymupdf"]` | Third-party constructors without annotations |
| `pyproject.toml` mypy | `winrt.*` `ignore_missing_imports` | Optional Windows-only extra |
| `pyproject.toml` deptry | tests excluded; `DEP002` ignores `psycopg` | Tests use dev deps; psycopg is the Django DB driver (no import) |
| `app/poc/settings/{dev,prod,test}.py` | `F403` | Settings modules extend `base` by star import |
| `app/poc/settings/test.py` | `S105` | Fixed secret key for the test suite only |
| `app/documents/orientation.py` | `PLC0415` (x4) | Optional Windows-only OCR import |
| `app/documents/tests/test_orientation.py`, `test_regions.py` | `F401`, `PLC0415` | `ocr_available()` probes the optional Windows-only OCR import |
| `app/documents/apps.py` | `F401`, `PLC0415` | Importing `checks` in `ready()` registers system checks |
| `app/documents/checks.py` | `ANN401` (x2) | Django's check-function signature (`**kwargs: Any`) |
| `app/documents/paperless.py` | `ANN401` | Untrusted JSON; every caller validates its shape |
| `app/documents/processing.py` | `BLE001` | Worker boundary: any failure must mark the source Failed |
| `app/recovery.py` | `S608` (x2) | Only constant table identifiers are interpolated |
| `app/documents/tests/test_recovery.py` | `TID251` | Test double executes the SQL recovery sends to psql |
| `app/documents/tests/test_browser.py` | `S603`, `S607` | Opt-in (`LAB_BROWSER=1`) e2e test runs the local node driver |
| `app/documents/management/commands/lab_accounts.py` | `type: ignore[arg-type]` | django-stubs assume int pks; `Source` pks are UUIDs |
| `app/documents/search.py`, `views.py` | `type: ignore[attr-defined]` (x4) | Attributes set for templates / `Prefetch(to_attr=)` |
| `app/documents/templates/review.html` | `djlint:off H020` | Empty `<pre>` is filled by `review.js` |
| `vulture_whitelist.py` | `force_insert`, `keep_parents` | Django `Model.save`/`delete` signature parameters |

## Phase 2 (after `just check` is green and required)

- mutmut on `extraction.py` and `processing.py`, using the surviving mutants to target tests.
- ast-grep or Semgrep rules for project conventions (e.g. no raw SQL outside repositories, no `print`).
