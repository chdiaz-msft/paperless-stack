#!/usr/bin/env python3
"""Per-file complexity via lizard (supports ~20 languages). Output: {path: {...}}

Local change vs. the guide: --exclude accepts fnmatch globs as well as path
prefixes, so nested test folders (app/documents/tests/) can be skipped.
"""
import argparse, fnmatch, json, os, subprocess
import lizard


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=".")
    ap.add_argument("--ext", nargs="+", required=True, help="e.g. .py .ts .tsx")
    ap.add_argument("--exclude", nargs="*", default=[], help="path prefixes or globs to skip, e.g. '*/tests/*'")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    files = subprocess.run(["git", "-C", a.repo, "ls-files"], capture_output=True,
                           text=True, check=True).stdout.splitlines()
    out = {}
    for f in files:
        if not f.endswith(tuple(a.ext)) or f.startswith(tuple(a.exclude)) \
                or any(fnmatch.fnmatch(f, p) for p in a.exclude):
            continue
        info = lizard.analyze_file(os.path.join(a.repo, f))
        fns = info.function_list
        out[f] = {
            "nloc": info.nloc,
            "total_ccn": sum(fn.cyclomatic_complexity for fn in fns),
            "max_ccn": max((fn.cyclomatic_complexity for fn in fns), default=0),
            "functions": len(fns),
        }
    json.dump(out, open(a.out, "w"), indent=2, sort_keys=True)
    print(f"analyzed {len(out)} files")


if __name__ == "__main__":
    main()
