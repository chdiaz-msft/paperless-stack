"""Vulture whitelist: names that are used implicitly (framework signatures, reflection).

Regenerate candidates with `uv run vulture --make-whitelist`; keep a reason per entry.
"""

# Run.save/Run.delete mirror Django's Model signatures; the immutable model ignores them.
force_insert
keep_parents
