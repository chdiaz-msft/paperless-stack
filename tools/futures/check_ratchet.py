#!/usr/bin/env python3
"""Fail CI if static coupling got worse than the committed baseline.

Usage: check_ratchet.py BASELINE.json CURRENT.json [--pc-tolerance 0.01]
Rules: no new module cycle, no new package cycle, no cycle grows,
propagation cost may not rise by more than the tolerance (absolute).
"""
import argparse, json, sys

ap = argparse.ArgumentParser()
ap.add_argument("baseline")
ap.add_argument("current")
ap.add_argument("--pc-tolerance", type=float, default=0.01)
a = ap.parse_args()
base, cur = json.load(open(a.baseline)), json.load(open(a.current))
errors = []


def covered(cycle, old_cycles):
    """A current cycle is OK if all its members sat inside one baseline cycle."""
    return any(set(cycle) <= set(old) for old in old_cycles)


for key in ("cycles", "package_cycles"):
    for c in cur[key]:
        if not covered(c, base[key]):
            errors.append(f"new or grown {key[:-1].replace('_', ' ')} among: {', '.join(c)}")
if cur["propagation_cost"] > base["propagation_cost"] + a.pc_tolerance:
    errors.append(f"propagation cost rose {base['propagation_cost']:.2%} -> "
                  f"{cur['propagation_cost']:.2%}")

for e in errors:
    print("FAIL:", e)
improved = (cur["cycle_count"] < base["cycle_count"]
            or cur["propagation_cost"] < base["propagation_cost"] - a.pc_tolerance)
if not errors and improved:
    print("Coupling improved. Update the baseline in this PR to lock in the gain.")
sys.exit(1 if errors else 0)
