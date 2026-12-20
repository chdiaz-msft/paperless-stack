#!/usr/bin/env python3
"""Build the normalized module graph for a Python package using grimp.

Local change vs. the guide: --exclude drops modules by fnmatch pattern (tests and
migrations import everything, which inflates Ca and propagation cost).
"""
import argparse, fnmatch, json
import grimp

ap = argparse.ArgumentParser()
ap.add_argument("package", nargs="+", help="top-level importable package name(s)")
ap.add_argument("--exclude", nargs="*", default=[],
                help="module-name globs to drop, e.g. '*.tests' '*.tests.*'")
ap.add_argument("--out", required=True)
a = ap.parse_args()
g = grimp.build_graph(*a.package)
keep = lambda m: not any(fnmatch.fnmatchcase(m, p) for p in a.exclude)
nodes = sorted(m for m in g.modules if keep(m))
edges = [{"from": m, "to": t} for m in nodes
         for t in sorted(g.find_modules_directly_imported_by(m)) if keep(t)]
with open(a.out, "w", newline="\n") as fh:
    json.dump({"nodes": nodes, "edges": edges}, fh, indent=2)
print(f"{len(nodes)} modules, {len(edges)} edges")
