#!/usr/bin/env python3
"""Change-history metrics from git: hotspots, change coupling, change-set size.

Standard library only. Run from anywhere; pass --repo.
"""
import argparse, fnmatch, itertools, json, re, statistics, subprocess
from collections import Counter, defaultdict

DEFAULT_EXCLUDES = [
    "*.lock", "*lock.json", "*.min.js", "*.snap", "*.svg", "*.png", "*.jpg",
    "vendor/*", "node_modules/*", "dist/*", "build/*", "*/generated/*",
    "*.md", "CHANGELOG*",
]


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True,
                          text=True, check=True).stdout


def read_change_sets(repo, since, includes, excludes, group_regex):
    raw = git(repo, "log", "--no-merges", "--no-renames", "--numstat", "--date=short",
              f"--since={since}", "--pretty=format:\x1e%H\x1f%ad\x1f%s")
    sets = {}
    for block in raw.split("\x1e")[1:]:
        lines = block.strip("\n").split("\n")
        sha, date, subject = lines[0].split("\x1f", 2)
        files = set()
        for line in lines[1:]:
            parts = line.split("\t")
            if len(parts) != 3:
                continue
            path = parts[2]
            if includes and not path.startswith(tuple(includes)):
                continue
            if not any(fnmatch.fnmatch(path, p) for p in excludes):
                files.add(path)
        if not files:
            continue
        key = sha
        if group_regex:
            m = re.search(group_regex, subject)
            if m:
                key = m.group(1)
        if key in sets:
            sets[key]["files"] |= files
            sets[key]["date"] = min(sets[key]["date"], date)
        else:
            sets[key] = {"id": key, "date": date, "files": files}
    return list(sets.values())


def module_of(path, depth):
    parts = path.split("/")
    return "/".join(parts[:min(depth, len(parts) - 1)]) or "."


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=".")
    ap.add_argument("--since", default="12 months ago")
    ap.add_argument("--include", nargs="*", default=[],
                    help="only count paths starting with these prefixes, e.g. src/ app/")
    ap.add_argument("--exclude", nargs="*", default=DEFAULT_EXCLUDES)
    ap.add_argument("--max-files", type=int, default=40,
                    help="ignore change sets touching more files (bulk renames, formatting)")
    ap.add_argument("--group-regex", default=None,
                    help=r"regex with one group that ties commits into one change, e.g. '([A-Z]+-\d+)'")
    ap.add_argument("--module-depth", type=int, default=2,
                    help="leading directory segments that define a module")
    ap.add_argument("--complexity", help="output of complexity.py; else non-blank LOC is used")
    ap.add_argument("--min-revs", type=int, default=5)
    ap.add_argument("--min-shared", type=int, default=4)
    ap.add_argument("--min-degree", type=float, default=0.3)
    ap.add_argument("--top", type=int, default=25)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    all_sets = read_change_sets(a.repo, a.since, a.include, a.exclude, a.group_regex)
    sets = [s for s in all_sets if len(s["files"]) <= a.max_files]
    live = set(git(a.repo, "ls-files").splitlines())

    # Change frequency.
    revs = Counter(f for s in sets for f in s["files"])

    # Hotspots: frequency x complexity, for files that still exist.
    cx = json.load(open(a.complexity)) if a.complexity else {}

    def complexity(path):
        if path in cx:
            return cx[path]["total_ccn"] or cx[path]["nloc"]
        try:
            with open(f"{a.repo}/{path}", errors="ignore") as fh:
                return sum(1 for line in fh if line.strip())
        except OSError:
            return 0

    hotspots = []
    for f, r in revs.items():
        if f in live and (not cx or f in cx):
            c = complexity(f)
            hotspots.append({"file": f, "revisions": r, "complexity": c, "score": r * c})
    hotspots.sort(key=lambda h: (-h["score"], h["file"]))

    # Change coupling: degree = shared change sets / mean revisions of the pair.
    shared = Counter()
    for s in sets:
        for pair in itertools.combinations(sorted(s["files"]), 2):
            shared[pair] += 1
    coupling = []
    for (x, y), n in shared.items():
        if n < a.min_shared or revs[x] < a.min_revs or revs[y] < a.min_revs:
            continue
        if x not in live or y not in live:
            continue
        degree = n / ((revs[x] + revs[y]) / 2)
        if degree < a.min_degree:
            continue
        mx, my = module_of(x, a.module_depth), module_of(y, a.module_depth)
        coupling.append({"a": x, "b": y, "shared": n, "degree": round(degree, 3),
                         "cross_module": mx != my, "module_a": mx, "module_b": my})
    coupling.sort(key=lambda c: (not c["cross_module"], -c["degree"], -c["shared"], c["a"], c["b"]))

    # Change-set size trend, per month (uses all sets, including large ones).
    by_month = defaultdict(list)
    for s in all_sets:
        by_month[s["date"][:7]].append(s)
    trend = []
    for month in sorted(by_month):
        ss = by_month[month]
        trend.append({
            "month": month,
            "change_sets": len(ss),
            "median_files": statistics.median(len(s["files"]) for s in ss),
            "median_modules": statistics.median(
                len({module_of(f, a.module_depth) for f in s["files"]}) for s in ss),
        })

    result = {
        "since": a.since,
        "change_sets_total": len(all_sets),
        "change_sets_analyzed": len(sets),
        "cross_module_coupled_pairs": sum(c["cross_module"] for c in coupling),
        "coupled_pairs": len(coupling),
        "hotspots": hotspots[:a.top],
        "change_coupling": coupling[:a.top * 2],
        "change_set_size_by_month": trend,
    }
    json.dump(result, open(a.out, "w"), indent=2)
    print(f"change_sets={len(all_sets)} analyzed={len(sets)} "
          f"coupled_pairs={len(coupling)} cross_module={result['cross_module_coupled_pairs']}")


if __name__ == "__main__":
    main()
