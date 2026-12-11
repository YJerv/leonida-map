#!/usr/bin/env python3
"""Display layers for v20. The routable graph is not drawn.

Far and mid zoom get one centreline per main or secondary road, with parallel
same-class edges within 25 m collapsed. Name labels are kept only where the
graph edge lies within 8 m of a v15 drawn carriageway.
"""

import json
import math
import os
from collections import defaultdict

import numpy as np
from scipy.spatial import cKDTree

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEFT, TOP, SIZE = -15872.0, 13312.0, 24576.0
CLASS = {1: "motorway", 2: "primary", 3: "secondary", 4: "residential", 5: "service"}


def lnglat_to_game(lng, lat):
    column = (lng + 180.0) / 360.0
    row = (1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0
    return (LEFT + (column * 256.0 - 127.0) * SIZE, TOP - (row * 256.0 - 127.0) * SIZE)


def game_to_lnglat(x, y):
    column = (127.0 + (x - LEFT) / SIZE) / 256.0
    row = (127.0 + (TOP - y) / SIZE) / 256.0
    lng = column * 360.0 - 180.0
    lat = math.degrees(math.atan(math.sinh(math.pi * (1.0 - 2.0 * row))))
    return [round(lng, 6), round(lat, 6)]


def samples(a, b, step):
    dist = math.hypot(b[0] - a[0], b[1] - a[1])
    n = max(1, int(dist / step))
    return [(a[0] + (b[0] - a[0]) * t / n, a[1] + (b[1] - a[1]) * t / n) for t in range(n + 1)]


def heading(a, b):
    return math.atan2(b[0] - a[0], b[1] - a[1])


def ang(a, b):
    d = abs(a - b) % (2 * math.pi)
    return min(d, 2 * math.pi - d)


def load_drawn():
    pts = []
    for path, kinds in (
        (os.path.join(ROOT, "data", "vector", "roads.json"), {"primary", "secondary", "minor", "track"}),
        (os.path.join(ROOT, "data", "vector", "motorways.json"), {"motorway"}),
    ):
        data = json.load(open(path))
        for feature in data["features"]:
            if feature["properties"].get("kind") not in kinds:
                continue
            coords = feature["geometry"]["coordinates"]
            game = [lnglat_to_game(*p) for p in coords]
            for a, b in zip(game, game[1:]):
                pts.extend(samples(a, b, 8))
    return cKDTree(np.array(pts)) if pts else None


def main():
    graph = json.load(open(os.path.join(ROOT, "data", "roads-graph.json")))
    nodes = graph["nodes"]
    names = graph["names"]
    game = [lnglat_to_game(lng, lat) for lng, lat in nodes]
    drawn = load_drawn()
    edges = []
    for index, edge in enumerate(graph["edges"]):
        a, b, length, kind, name_i, layer, source = edge
        if a == b:
            continue
        pa, pb = game[a], game[b]
        dist = math.hypot(pb[0] - pa[0], pb[1] - pa[1])
        if dist < 8:
            continue
        edges.append({
            "i": index, "a": a, "b": b, "kind": int(kind),
            "name": names[name_i] if isinstance(name_i, int) and 0 <= name_i < len(names) else "",
            "layer": int(layer), "length": dist,
            "bear": heading(pa, pb), "pa": pa, "pb": pb,
        })

    # Labels: a name is drawn only when the graph segment sits on a v15 carriageway.
    label_ok = []
    named = [e for e in edges if e["name"]]
    if drawn is not None and named:
        batch = []
        owner = []
        for ei, edge in enumerate(named):
            pts = samples(edge["pa"], edge["pb"], 6)
            for point in pts:
                batch.append(point)
                owner.append(ei)
        dist, _ = drawn.query(np.array(batch))
        near = defaultdict(lambda: [0, 0])
        for ei, d in zip(owner, dist):
            near[ei][1] += 1
            if d <= 8:
                near[ei][0] += 1
        for ei, edge in enumerate(named):
            hit, total = near[ei]
            if total and hit / total >= 0.6:
                label_ok.append(edge)
    print("labels kept", len(label_ok), "of", len(named), flush=True)

    # Chain same-name edges that share a node so the label has room to sit.
    by_node = defaultdict(list)
    for ei, edge in enumerate(label_ok):
        by_node[edge["a"]].append(ei)
        by_node[edge["b"]].append(ei)
    used = set()
    features = []
    for start, edge in enumerate(label_ok):
        if start in used:
            continue
        # Walk both directions while the chain is a single continuation of the same name.
        def walk(ei, prev):
            pts = []
            while True:
                used.add(ei)
                cur = label_ok[ei]
                nxt_node = cur["b"] if cur["a"] == prev else cur["a"]
                pts.append(game[prev])
                cands = [
                    j for j in by_node[nxt_node]
                    if j not in used and label_ok[j]["name"] == cur["name"] and label_ok[j]["kind"] == cur["kind"]
                ]
                if len(cands) != 1:
                    pts.append(game[nxt_node])
                    break
                prev, ei = nxt_node, cands[0]
            return pts

        # Start at an endpoint of this edge and walk the whole chain once.
        a_deg = sum(1 for j in by_node[edge["a"]] if label_ok[j]["name"] == edge["name"])
        origin = edge["a"] if a_deg <= 1 else edge["b"]
        if origin == edge["b"] and a_deg > 1:
            # Both ends continue; still emit from this edge so it is not dropped.
            origin = edge["a"]
        line = walk(start, origin)
        if len(line) < 2:
            continue
        features.append({
            "type": "Feature",
            "properties": {"name": edge["name"], "kind": CLASS.get(edge["kind"], "residential")},
            "geometry": {"type": "LineString", "coordinates": [game_to_lnglat(*p) for p in line]},
        })
    names_path = os.path.join(ROOT, "data", "vector", "road-names.json")
    with open(names_path, "w") as handle:
        json.dump({"type": "FeatureCollection", "features": features}, handle, separators=(",", ":"))
    print("name features", len(features), "bytes", os.path.getsize(names_path), flush=True)

    # Far/mid display: collapse parallel same-class edges within 25 m.
    show = [e for e in edges if e["kind"] in (2, 3)]
    parent = list(range(len(show)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i, j):
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[rj] = ri

    pts, owners = [], []
    for ei, edge in enumerate(show):
        for point in samples(edge["pa"], edge["pb"], 18):
            pts.append(point)
            owners.append(ei)
    if pts:
        tree = cKDTree(np.array(pts))
        neighbours = tree.query_pairs(25)
        for ia, ib in neighbours:
            ea, eb = owners[ia], owners[ib]
            if ea == eb or show[ea]["kind"] != show[eb]["kind"]:
                continue
            if ang(show[ea]["bear"], show[eb]["bear"]) > math.radians(28):
                continue
            union(ea, eb)
    groups = defaultdict(list)
    for ei in range(len(show)):
        groups[find(ei)].append(ei)
    kept = []
    dropped = 0
    for members in groups.values():
        members.sort(key=lambda ei: -show[ei]["length"])
        best = show[members[0]]
        kept.append(best)
        dropped += len(members) - 1
    hierarchy = []
    for edge in kept:
        hierarchy.append({
            "type": "Feature",
            "properties": {"kind": CLASS[edge["kind"]]},
            "geometry": {
                "type": "LineString",
                "coordinates": [game_to_lnglat(*edge["pa"]), game_to_lnglat(*edge["pb"])],
            },
        })
    hier_path = os.path.join(ROOT, "data", "vector", "roads-hierarchy.json")
    with open(hier_path, "w") as handle:
        json.dump({"type": "FeatureCollection", "features": hierarchy}, handle, separators=(",", ":"))
    from collections import Counter
    print("hierarchy", len(hierarchy), Counter(f["properties"]["kind"] for f in hierarchy),
          "collapsed", dropped, "bytes", os.path.getsize(hier_path), flush=True)


if __name__ == "__main__":
    main()
