# Futures metrics

Deterministic measures of how expensive change is, and a CI ratchet so it does not get worse.
Adapted from the "static coupling and change-history metrics" guide (Python/TypeScript edition).

| Command | What it does | Gate? |
| --- | --- | --- |
| `just futures` | Static graph + metrics, then `check_ratchet.py` against the committed baseline | Yes, part of `just check` |
| `just futures-report` | Everything above plus change history (`reports/futures/history.json`) | No. Weekly in `.github/workflows/futures.yml` |
| `just futures-baseline` | Overwrite `baseline-static-py.json` with the current numbers | Run by hand |

Outputs go to `reports/futures/` (git-ignored). The only committed output is `baseline-static-py.json`.

## Metrics

Static (`static-py.json`):

- **cycles / package_cycles**: strongly connected import groups (size > 1) at module and package level. Every module in one must be understood and changed together.
- **propagation_cost**: share of (module, module) pairs where the first reaches the second through imports, self included (MacCormack, Rusnak & Baldwin). Roughly, how much of the system a random change can ripple into. Lower is better.
- **packages[]**: Ca (packages that depend on this one), Ce (packages it depends on), instability = Ce / (Ca + Ce).

Complexity (`complexity.json`): lizard per file: NLOC, summed and max cyclomatic complexity, function count.

History (`history.json`, report only):

- **hotspots**: live files ranked by revisions x total CCN. The top of the list is where tidying pays back fastest.
- **change_coupling**: file pairs that keep changing together (`degree` = shared change sets / mean revisions). `cross_module: true` pairs are coupling the directory structure does not show.
- **change_set_size_by_month**: median files and modules touched per change. A rising `median_modules` means futures are shrinking.

## Choices for this repo

- **Source roots**: `app/` on `PYTHONPATH`; packages `documents` and `poc`. There is no TypeScript, so the guide's dependency-cruiser path (`graph_depcruise.py`) is not used. The hand-written JS (`review.js`, `intake.js`, `browser.cjs`, `paperless-ai/*.cjs`) is counted for complexity only.
- **Graph excludes**: `*.tests*` and `*.migrations*`. Tests import nearly everything. Counting tests and migrations took the graph from 29 to 53 modules and made `documents.models` look depended on by 7 packages instead of 6.
- **`--package-depth 2`**: `documents.views`, `documents.processing` and so on. These are the same names as the layers in `.importlinter`.
- **Complexity excludes**: `*/tests/*`, `*/migrations/*`, `*.test.cjs`, `test_foundry.py`, `vulture_whitelist.py`.
- **History**: `--include app/ phase1/ deploy/ paperless-ai/`, `--module-depth 3` (`app/documents`, `deploy/azure`, `phase1`). PDFs, fixtures, JSON, text and Markdown are excluded. The window is the 12 months before HEAD's commit date, not before "now", so the same commit always gives the same report. Change sets are per commit, which under-counts coupling unless PRs are squash-merged; squash-merging is recommended here.
- **Ratchet tolerance**: propagation cost may rise by at most 0.01 (1 percentage point). With 29 modules that is about 8 newly reachable module pairs. We checked this on the current graph. Of all single imports that `.importlinter` allows inside `documents`, only 3 cross the threshold, each by about 1.1–1.2pp (`management -> views`, `processing -> access`). The imports that cross it by a wide margin are real smells outside import-linter's contracts. For example, `poc.settings -> documents.views` gives +4.8pp and `documents.models -> documents.apps` gives +3.1pp.

## How this relates to the other guardrails

- `.importlinter` (`just architecture`) states the intended layering. The ratchet catches coupling growth that no contract names: `poc` settings and urls, `documents.apps` and `checks`, and same-layer sibling imports.
- Ruff `C901`, with its debt list in `GUARDRAILS_TODO.md`, gates complexity per function. `complexity.json` adds per-file totals for the hotspot ranking and is not a gate.

## Updating the baseline

When `just futures` prints "Coupling improved", run `just futures-baseline` and commit the new `tools/futures/baseline-static-py.json` in the same PR, so the gain is locked in. If a regression is deliberate, update the baseline in that PR too and explain why in the description.

## Known limitations

- Renames are not followed: a renamed file starts a fresh history.
- The static graph sees only literal imports. Django's string references are invisible to it: `INSTALLED_APPS`, `include("...")`, `"app.Model"` foreign keys, `ROOT_URLCONF` and management-command discovery. So are `importlib` and `__import__`.
- History is close to empty for now: about 10 commits, a third of them bulk imports with more than 40 files, and no file with the 5 revisions that `--min-revs` requires. Hotspots currently just track complexity, and change coupling is empty. Expect useful signal after a few months of normal PRs.

## Local changes to the guide's scripts

The scripts are the guide's Appendix A, with these changes:

- `graph_python.py`: adds `--exclude` (module-name globs). The guide graphs tests and migrations, which inflates Ca and propagation cost.
- `complexity.py`: `--exclude` also accepts globs. The guide's prefix match (`--exclude tests/`) does not skip nested test folders such as `app/documents/tests/`; it left 19 test files in the output.
- `graph_depcruise.py`: not used (no TypeScript).
