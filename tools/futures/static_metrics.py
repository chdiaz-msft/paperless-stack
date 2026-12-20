#!/usr/bin/env python3
"""Static structure metrics from a normalized module graph.

Input:  graph JSON  {"nodes": ["a.b", ...], "edges": [{"from": "a.b", "to": "a.c"}, ...]}
Output: JSON with cycles, propagation cost, and package-level Martin metrics.
"""
import argparse, json
from collections import defaultdict
import networkx as nx


def package_of(node, depth, sep, nodes_are_files):
    parts = node.split(sep)
    if nodes_are_files:  # a package is a directory, never the file itself
        parts = parts[:-1] or ["."]
    return sep.join(parts[:depth])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("graph")
    ap.add_argument("--package-depth", type=int, default=2,
                    help="how many leading name segments define a package")
    ap.add_argument("--sep", default=".", help="module name separator ('.' or '/')")
    ap.add_argument("--nodes-are-files", action="store_true",
                    help="set when nodes are file paths (JS/TS, Java classes as paths)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    g = json.load(open(a.graph))
    G = nx.DiGraph()
    G.add_nodes_from(g["nodes"])
    G.add_edges_from((e["from"], e["to"]) for e in g["edges"]
                     if e["from"] != e["to"] and e["from"] in G and e["to"] in G)
    n = G.number_of_nodes()

    # 1. Cycles: strongly connected components with more than one node.
    sccs = sorted((sorted(c) for c in nx.strongly_connected_components(G) if len(c) > 1),
                  key=lambda c: (-len(c), c))

    # 2. Propagation cost (MacCormack et al.): density of the visibility matrix,
    #    i.e. transitive closure including each node's path to itself.
    #    Computed on the SCC condensation so it scales to large graphs.
    C = nx.condensation(G)
    size = {c: len(C.nodes[c]["members"]) for c in C}
    reach_nodes = 0
    memo = {}
    for c in reversed(list(nx.topological_sort(C))):
        desc = set()
        for s in C.successors(c):
            desc.add(s)
            desc |= memo[s]
        memo[c] = desc
        reach_nodes += size[c] * (size[c] + sum(size[d] for d in desc))
    propagation_cost = reach_nodes / (n * n) if n else 0.0

    # 3. Package-level coupling (Martin): Ca, Ce, instability.
    pk = lambda m: package_of(m, a.package_depth, a.sep, a.nodes_are_files)
    ca, ce = defaultdict(set), defaultdict(set)
    for u, v in G.edges:
        pu, pv = pk(u), pk(v)
        if pu != pv:
            ce[pu].add(pv)
            ca[pv].add(pu)
    packages = sorted({pk(m) for m in G.nodes})
    pkg_metrics = []
    for p in packages:
        Ca, Ce = len(ca[p]), len(ce[p])
        pkg_metrics.append({"package": p, "ca": Ca, "ce": Ce,
                            "instability": round(Ce / (Ca + Ce), 3) if Ca + Ce else 0.0})

    # Package-level cycles are usually the ones that matter most architecturally.
    P = nx.DiGraph()
    P.add_nodes_from(packages)
    P.add_edges_from((p, q) for p in ce for q in ce[p])
    pkg_sccs = sorted((sorted(c) for c in nx.strongly_connected_components(P) if len(c) > 1),
                      key=lambda c: (-len(c), c))

    result = {
        "module_count": n,
        "edge_count": G.number_of_edges(),
        "cycle_count": len(sccs),
        "modules_in_cycles": sum(len(c) for c in sccs),
        "largest_cycle": len(sccs[0]) if sccs else 0,
        "cycles": sccs,
        "package_cycle_count": len(pkg_sccs),
        "package_cycles": pkg_sccs,
        "propagation_cost": round(propagation_cost, 4),
        "packages": pkg_metrics,
    }
    json.dump(result, open(a.out, "w"), indent=2, sort_keys=True)
    print(f"modules={n} cycles={len(sccs)} package_cycles={len(pkg_sccs)} "
          f"propagation_cost={propagation_cost:.2%}")


if __name__ == "__main__":
    main()
