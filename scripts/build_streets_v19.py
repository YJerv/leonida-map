#!/usr/bin/env python3
"""v19 streets: topology from the GTAVIMap graph plus Codex, geometry from the paint.

The connected GTAVIMap road graph is the skeleton. Codex edges that follow the
same road within about 15 m donate their class and name; Codex edges that are
genuinely extra are inserted and noded in. Only then is each edge densified
and slid sideways onto the v18 road-surface mask, without moving the junctions
apart. Connectivity is fixed before that slide.
"""

import json
import math
import os
from collections import Counter, defaultdict

import cv2
import numpy as np
from scipy.spatial import cKDTree
from shapely.geometry import LineString

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "vector")
LEFT, TOP, SIZE = -15872.0, 13312.0, 24576.0
DX, DY, SCALE = -16380.0, 16380.0, 32.0
MPP = 0.375
XMIN, YMIN = -9600.0, -8600.0
CELL = 2.0
GW = int((3200 - XMIN) / CELL) + 2
GH = int((9600 - YMIN) / CELL) + 2
MASK_PATH = "/tmp/street-mask-v18.dat"

REGIONS = [
    ("vice", -2000, 1100, -1700, 900),
    ("keys", -8000, 2500, -8200, -5000),
    ("west", -8200, -4800, -2500, 4500),
    ("east", 0, 2200, -3600, -700),
    ("suburb", -4300, -1600, 0, 2800),
]


def game_to_lnglat(x, y):
    column = (127.0 + (x - LEFT) / SIZE) / 256.0
    row = (127.0 + (TOP - y) / SIZE) / 256.0
    lng = column * 360.0 - 180.0
    lat = math.degrees(math.atan(math.sinh(math.pi * (1.0 - 2.0 * row))))
    return (round(lng, 6), round(lat, 6))


def lnglat_to_game(lng, lat):
    column = (lng + 180.0) / 360.0
    row = (1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0
    return (LEFT + (column * 256.0 - 127.0) * SIZE, TOP - (row * 256.0 - 127.0) * SIZE)


def length_of(coords):
    return sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(coords, coords[1:]))


def heading(a, b):
    return math.atan2(b[0] - a[0], b[1] - a[1])


def ang_diff(a, b):
    d = abs(a - b) % (2 * math.pi)
    return min(d, 2 * math.pi - d)


def samples_of(coords, step):
    if len(coords) < 2:
        return list(coords)
    out = [coords[0]]
    for a, b in zip(coords, coords[1:]):
        dist = math.hypot(b[0] - a[0], b[1] - a[1])
        n = max(1, int(dist / step))
        for t in range(1, n + 1):
            out.append((a[0] + (b[0] - a[0]) * t / n, a[1] + (b[1] - a[1]) * t / n))
    return out


def densify(coords, step):
    return samples_of(coords, step)


def region_of(x, y):
    for name, x0, x1, y0, y1 in REGIONS:
        if x0 <= x <= x1 and y0 <= y <= y1:
            return name
    return "other"


def components_of(n_nodes, edges):
    parent = list(range(n_nodes))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    seen = set()
    for edge in edges:
        a, b = edge["a"], edge["b"]
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra
        seen.add(a)
        seen.add(b)
    if not seen:
        return 0, 0, 0
    comp = Counter(find(i) for i in seen)
    largest = max(comp.values())
    return len(seen), len(comp), largest / len(seen)


def find_bridges(adj):
    """Iterative Tarjan. adj[v] is a list of (neighbor, edge_id)."""
    n = len(adj)
    tin = [-1] * n
    low = [0] * n
    timer = 0
    bridges = set()
    for start in range(n):
        if tin[start] != -1 or not adj[start]:
            continue
        stack = [(start, -1, 0)]
        tin[start] = low[start] = timer
        timer += 1
        while stack:
            v, parent_edge, it = stack[-1]
            if it < len(adj[v]):
                to, eid = adj[v][it]
                stack[-1] = (v, parent_edge, it + 1)
                if eid == parent_edge:
                    continue
                if tin[to] == -1:
                    tin[to] = low[to] = timer
                    timer += 1
                    stack.append((to, eid, 0))
                else:
                    low[v] = min(low[v], tin[to])
            else:
                stack.pop()
                if parent_edge != -1 and stack:
                    parent = stack[-1][0]
                    low[parent] = min(low[parent], low[v])
                    if low[v] > tin[parent]:
                        bridges.add(parent_edge)
    return bridges


def seg_cross(a, b, c, d):
    r = (b[0] - a[0], b[1] - a[1])
    s = (d[0] - c[0], d[1] - c[1])
    den = r[0] * s[1] - r[1] * s[0]
    if abs(den) < 1e-6:
        return None
    qmp = (c[0] - a[0], c[1] - a[1])
    t = (qmp[0] * s[1] - qmp[1] * s[0]) / den
    u = (qmp[0] * r[1] - qmp[1] * r[0]) / den
    if 0.04 < t < 0.96 and 0.04 < u < 0.96:
        return (a[0] + t * r[0], a[1] + t * r[1]), t, u
    return None


def load_gtavi():
    graph = json.load(open("/tmp/road-graph-Dhj4WgOI.json"))
    raw = graph["regions"]["main"]["nodes"]
    nodes = [[float(n[0]), float(n[1]), float(n[2])] for n in raw]
    partner = {}
    for index, node in enumerate(raw):
        for encoded in node[3]:
            other = encoded // 2
            if other == index or not (0 <= other < len(raw)):
                continue
            key = (index, other) if index < other else (other, index)
            partner[key] = True
    shapes = json.load(open("/tmp/road-shapes-4ZnwQPg4.json"))["shapes"]
    node_tree = cKDTree(np.array([[n[0], n[1]] for n in nodes]))
    curve = {}
    for shape in shapes:
        d0, i0 = node_tree.query(shape["from"][:2])
        d1, i1 = node_tree.query(shape["to"][:2])
        if d0 > 2 or d1 > 2 or int(i0) == int(i1):
            continue
        a, b = int(i0), int(i1)
        via = [(float(p[0]), float(p[1])) for p in shape["via"]]
        if a > b:
            a, b = b, a
            via = list(reversed(via))
        curve[(a, b)] = via
    edges = []
    for a, b in partner:
        via = curve.get((a, b) if a < b else (b, a), [])
        if a > b:
            via = list(reversed(via))
        xy = [(nodes[a][0], nodes[a][1]), *via, (nodes[b][0], nodes[b][1])]
        cleaned = [xy[0]]
        for point in xy[1:]:
            if math.hypot(point[0] - cleaned[-1][0], point[1] - cleaned[-1][1]) > 0.4:
                cleaned.append(point)
        if len(cleaned) < 2:
            continue
        edges.append({
            "a": a, "b": b, "xy": cleaned,
            "z0": nodes[a][2], "z1": nodes[b][2],
            "layer": 0, "name": "", "codex_type": -1,
            "source": "gtavi", "gis": "", "width": 0.0,
            "plaza": False, "length": length_of(cleaned),
        })
    return nodes, edges


def split_crossings(nodes, edges):
    """Split edges that cross at the same level. Tag the higher road as a bridge."""
    segs = []
    for ei, edge in enumerate(edges):
        xy = edge["xy"]
        for si, (p, q) in enumerate(zip(xy, xy[1:])):
            segs.append((ei, si, p, q))
    cell = 90.0
    buckets = defaultdict(list)
    for si, (_ei, _k, p, q) in enumerate(segs):
        x0, x1 = sorted((p[0], q[0]))
        y0, y1 = sorted((p[1], q[1]))
        for gx in range(int(x0 // cell), int(x1 // cell) + 1):
            for gy in range(int(y0 // cell), int(y1 // cell) + 1):
                buckets[(gx, gy)].append(si)
    splits = defaultdict(list)  # edge -> (dist_along, point, node_id)
    bridges = 0
    seen = set()

    def along_at(xy, seg_i, t):
        dist = 0.0
        for k in range(seg_i):
            dist += math.hypot(xy[k + 1][0] - xy[k][0], xy[k + 1][1] - xy[k][1])
        p, q = xy[seg_i], xy[seg_i + 1]
        dist += t * math.hypot(q[0] - p[0], q[1] - p[1])
        return dist

    for group in buckets.values():
        if len(group) > 48:
            continue
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                sa, sb = group[i], group[j]
                if sa > sb:
                    sa, sb = sb, sa
                if (sa, sb) in seen:
                    continue
                seen.add((sa, sb))
                ea, ka, pa, qa = segs[sa]
                eb, kb, pb, qb = segs[sb]
                if ea == eb:
                    continue
                edge_a, edge_b = edges[ea], edges[eb]
                if edge_a["a"] in (edge_b["a"], edge_b["b"]) or edge_a["b"] in (edge_b["a"], edge_b["b"]):
                    continue
                hit = seg_cross(pa, qa, pb, qb)
                if hit is None:
                    continue
                point, t_a, t_b = hit
                za = (edge_a["z0"] + edge_a["z1"]) * 0.5
                zb = (edge_b["z0"] + edge_b["z1"]) * 0.5
                if abs(za - zb) >= 4.5:
                    higher = edge_a if za > zb else edge_b
                    higher["layer"] = max(higher["layer"], 1)
                    bridges += 1
                    continue
                node_id = len(nodes)
                nodes.append([point[0], point[1], (za + zb) * 0.5])
                splits[ea].append((along_at(edge_a["xy"], ka, t_a), point, node_id))
                splits[eb].append((along_at(edge_b["xy"], kb, t_b), point, node_id))
    print("level crossings to split", sum(len(v) for v in splits.values()) // 2, "overpasses", bridges, flush=True)
    if not splits:
        return edges
    rebuilt = []
    for ei, edge in enumerate(edges):
        cuts = splits.get(ei)
        if not cuts:
            rebuilt.append(edge)
            continue
        xy = edge["xy"]
        # distance of each cut along the polyline, and the segment index
        placed = sorted(cuts)
        uniq = []
        for dist, point, node_id in placed:
            if uniq and dist - uniq[-1][0] < 2.5:
                continue
            uniq.append((dist, point, node_id))
        pieces = _cut(xy, uniq, edge["a"], edge["b"], nodes)
        for a, b, part in pieces:
            if length_of(part) < 2:
                continue
            rebuilt.append({
                **edge,
                "a": a, "b": b, "xy": part, "length": length_of(part),
                "z0": nodes[a][2], "z1": nodes[b][2],
            })
    return rebuilt


def _cut(xy, cuts, start, end, nodes):
    """cuts are (dist_along, point, node_id or None). Returns (node_a, node_b, xy)."""
    total = length_of(xy)
    marks = [(0.0, start, (nodes[start][0], nodes[start][1]))]
    for dist, point, node_id in cuts:
        if dist <= 1 or dist >= total - 1:
            continue
        if node_id is None:
            node_id = len(nodes)
            nodes.append([point[0], point[1], 0.0])
        marks.append((dist, node_id, point))
    marks.append((total, end, (nodes[end][0], nodes[end][1])))
    pieces = []
    for (d0, n0, p0), (d1, n1, p1) in zip(marks, marks[1:]):
        part = [p0]
        walked = 0.0
        for a, b in zip(xy, xy[1:]):
            seg = math.hypot(b[0] - a[0], b[1] - a[1])
            nxt = walked + seg
            if nxt <= d0 + 0.01:
                walked = nxt
                continue
            if walked >= d1 - 0.01:
                break
            if d0 > walked + 0.01:
                t = (d0 - walked) / seg
                part = [(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)]
            if nxt < d1 - 0.01:
                part.append(b)
            walked = nxt
        part.append(p1)
        cleaned = [part[0]]
        for point in part[1:]:
            if math.hypot(point[0] - cleaned[-1][0], point[1] - cleaned[-1][1]) > 0.3:
                cleaned.append(point)
        if len(cleaned) >= 2 and n0 != n1:
            pieces.append((n0, n1, cleaned))
    return pieces


def load_codex():
    data = json.load(open("/tmp/gtacodex/roads.json"))
    quant = float(data["q"])
    raw = np.array(data["nodes"], float) / quant
    names = data.get("names") or []
    edges = []
    for edge in data["edges"]:
        a, b, _length, kind = edge[0], edge[1], edge[2], edge[3]
        shape = edge[4] if len(edge) > 4 else []
        name_i = edge[5] if len(edge) > 5 else -1
        seq = [(raw[a * 2 + 1] * SCALE + DX, -raw[a * 2] * SCALE + DY)]
        for k in range(0, len(shape), 2):
            seq.append((shape[k + 1] / quant * SCALE + DX, -shape[k] / quant * SCALE + DY))
        seq.append((raw[b * 2 + 1] * SCALE + DX, -raw[b * 2] * SCALE + DY))
        cleaned = [seq[0]]
        for point in seq[1:]:
            if math.hypot(point[0] - cleaned[-1][0], point[1] - cleaned[-1][1]) > 0.5:
                cleaned.append(point)
        if len(cleaned) < 2 or length_of(cleaned) < 8:
            continue
        name = names[name_i] if isinstance(name_i, int) and 0 <= name_i < len(names) else ""
        edges.append({"xy": cleaned, "type": int(kind), "name": name or ""})
    return edges


def edge_index(edges, step=8.0):
    pts, owners, heads = [], [], []
    for ei, edge in enumerate(edges):
        xy = edge["xy"]
        bear = heading(xy[0], xy[-1])
        for point in samples_of(xy, step):
            pts.append(point)
            owners.append(ei)
            heads.append(bear)
    return cKDTree(np.array(pts)), np.array(owners), np.array(heads)


def covered_runs(xy, tree, owners, heads, near=15.0, turn=math.radians(28)):
    """Return (matched edge ids, uncovered polylines longer than 40 m)."""
    pts = samples_of(xy, 8)
    bear = heading(xy[0], xy[-1])
    dist, idx = tree.query(np.array(pts))
    matched = set()
    flags = []
    for d, j in zip(dist, idx):
        j = int(j)
        ok = d <= near and ang_diff(bear, heads[j]) <= turn
        flags.append(ok)
        if ok:
            matched.add(int(owners[j]))
    runs = []
    current = []
    for point, ok in zip(pts, flags):
        if ok:
            if len(current) >= 2 and length_of(current) >= 40:
                runs.append(current)
            current = []
        else:
            current.append(point)
    if len(current) >= 2 and length_of(current) >= 40:
        runs.append(current)
    return matched, runs, (sum(flags) / len(flags) if flags else 0)


def nearest_hit(point, tree, owners, edges, tol):
    dist, idx = tree.query(point)
    if not np.isfinite(dist) or dist > tol:
        return None
    return int(owners[int(idx)]), float(dist), point


def locate_on_edge(edge, point):
    best = None
    walked = 0.0
    for a, b in zip(edge["xy"], edge["xy"][1:]):
        vx, vy = b[0] - a[0], b[1] - a[1]
        seg = math.hypot(vx, vy) or 1
        t = ((point[0] - a[0]) * vx + (point[1] - a[1]) * vy) / (seg * seg)
        t = min(1.0, max(0.0, t))
        q = (a[0] + t * vx, a[1] + t * vy)
        d = math.hypot(q[0] - point[0], q[1] - point[1])
        if best is None or d < best[0]:
            best = (d, walked + t * seg, q)
        walked += seg
    return best


def attach_point(point, nodes, edges, tree, owners, tol=15.0):
    """Return a node id on the existing network within tol, splitting an edge if needed."""
    node_tree = cKDTree(np.array([[n[0], n[1]] for n in nodes]))
    nd, ni = node_tree.query(point)
    if nd <= tol:
        return int(ni), edges, tree, owners, None
    dist, idx = tree.query(point)
    if not np.isfinite(dist) or dist > tol:
        return None, edges, tree, owners, None
    ei = int(owners[int(idx)])
    edge = edges[ei]
    found = locate_on_edge(edge, point)
    if found is None or found[0] > tol:
        return None, edges, tree, owners, None
    _d, along, q = found
    total = edge["length"] or length_of(edge["xy"])
    if along <= 4 or along >= total - 4:
        # fall back to the nearer endpoint
        end = edge["a"] if along <= total / 2 else edge["b"]
        if math.hypot(nodes[end][0] - point[0], nodes[end][1] - point[1]) <= tol + 4:
            return end, edges, tree, owners, None
        return None, edges, tree, owners, None
    pieces = _cut(edge["xy"], [(along, q, None)], edge["a"], edge["b"], nodes)
    if len(pieces) < 2:
        return None, edges, tree, owners, None
    new_edges = []
    for a, b, part in pieces:
        new_edges.append({**edge, "a": a, "b": b, "xy": part, "length": length_of(part),
                          "z0": nodes[a][2], "z1": nodes[b][2]})
    edges = edges[:ei] + edges[ei + 1:] + new_edges
    shared = pieces[0][1]
    return shared, edges, None, None, True


def mask_lookup(mask):
    def on(point, rad=0):
        c = int((point[0] - XMIN) / CELL)
        r = int((point[1] - YMIN) / CELL)
        if not (0 <= r < GH and 0 <= c < GW):
            return False
        if rad == 0:
            return bool(mask[r, c])
        r0, r1 = max(0, r - rad), min(GH, r + rad + 1)
        c0, c1 = max(0, c - rad), min(GW, c + rad + 1)
        return bool(mask[r0:r1, c0:c1].any())
    return on


def snap_edges(nodes, edges, on_mask):
    """Slide interior vertices sideways onto the mask. Endpoints stay on their nodes."""
    moved = 0
    tried = 0
    widths = []
    proposals = defaultdict(list)  # node -> offset vectors from its edges
    prepared = []
    for edge in edges:
        xy = densify(edge["xy"], 2.0)
        xy[0] = (nodes[edge["a"]][0], nodes[edge["a"]][1])
        xy[-1] = (nodes[edge["b"]][0], nodes[edge["b"]][1])
        targets = list(xy)
        width_samples = []
        if len(xy) >= 3:
            for i in range(1, len(xy) - 1):
                tried += 1
                prev, nxt = xy[i - 1], xy[min(i + 1, len(xy) - 1)]
                tang = (nxt[0] - prev[0], nxt[1] - prev[1])
                norm = math.hypot(*tang) or 1
                perp = (-tang[1] / norm, tang[0] / norm)
                hits = []
                for step in range(-15, 16):
                    q = (xy[i][0] + perp[0] * step, xy[i][1] + perp[1] * step)
                    if on_mask(q, 0):
                        hits.append(step)
                if not hits:
                    continue
                # Longest run of road surface along the perpendicular, preferring the run nearest the line.
                runs = []
                run = [hits[0]]
                for value in hits[1:]:
                    if value == run[-1] + 1:
                        run.append(value)
                    else:
                        runs.append(run)
                        run = [value]
                runs.append(run)
                runs.sort(key=lambda item: (-len(item), min(abs(v) for v in item)))
                chosen = runs[0]
                centre = sum(chosen) / len(chosen)
                if abs(centre) > 15:
                    continue
                targets[i] = (xy[i][0] + perp[0] * centre, xy[i][1] + perp[1] * centre)
                width_samples.append(float(len(chosen)))
                moved += 1
                if i == 1:
                    proposals[edge["a"]].append((targets[i][0] - xy[i][0], targets[i][1] - xy[i][1]))
                if i == len(xy) - 2:
                    proposals[edge["b"]].append((targets[i][0] - xy[i][0], targets[i][1] - xy[i][1]))
        edge["width"] = float(np.median(width_samples)) if width_samples else edge.get("width") or 0
        prepared.append((edge, xy, targets))
    # Move a junction only when every edge agrees on the shift.
    junction_moves = 0
    for node_id, offsets in proposals.items():
        if len(offsets) < 2:
            continue
        arr = np.array(offsets)
        median = np.median(arr, axis=0)
        if np.max(np.linalg.norm(arr - median, axis=1)) > 8:
            continue
        shift = float(np.hypot(median[0], median[1]))
        if shift < 0.4 or shift > 15:
            continue
        scale = 1 if shift <= 15 else 15 / shift
        nodes[node_id][0] += float(median[0]) * scale
        nodes[node_id][1] += float(median[1]) * scale
        junction_moves += 1
    for edge, xy, targets in prepared:
        xy[0] = (nodes[edge["a"]][0], nodes[edge["a"]][1])
        xy[-1] = (nodes[edge["b"]][0], nodes[edge["b"]][1])
        targets[0], targets[-1] = xy[0], xy[-1]
        pts = list(targets)
        for _ in range(8):
            nxt = [pts[0]]
            for i in range(1, len(pts) - 1):
                smooth = ((pts[i - 1][0] + pts[i + 1][0]) * 0.5, (pts[i - 1][1] + pts[i + 1][1]) * 0.5)
                nxt.append((0.62 * targets[i][0] + 0.38 * smooth[0], 0.62 * targets[i][1] + 0.38 * smooth[1]))
            nxt.append(pts[-1])
            pts = nxt
        pts[0] = (nodes[edge["a"]][0], nodes[edge["a"]][1])
        pts[-1] = (nodes[edge["b"]][0], nodes[edge["b"]][1])
        if len(pts) > 4:
            simple = list(LineString(pts).simplify(1.3).coords)
            simple[0], simple[-1] = pts[0], pts[-1]
            pts = simple
        edge["xy"] = pts
        edge["length"] = length_of(pts)
    print("snapped vertices", moved, "of", tried, "junctions moved", junction_moves, flush=True)


def paint_distance(edges, skel_trees, step=8.0):
    """Mean and 95th percentile distance to the paint centre, per region."""
    buckets = defaultdict(list)
    for edge in edges:
        if edge.get("cls") == "motorway":
            continue
        for point in samples_of(edge["xy"], step):
            name = region_of(*point)
            tree = skel_trees.get(name)
            if tree is None:
                continue
            dist, _ = tree.query(point)
            buckets[name].append(float(dist))
    out = {}
    for name, dists in buckets.items():
        arr = np.array(dists)
        near = arr[arr <= 30]
        out[name] = {
            "n": int(len(arr)),
            "with_paint_30m": round(float(np.mean(arr <= 30)), 3) if len(arr) else None,
            "mean_m": round(float(near.mean()), 2) if len(near) else None,
            "p95_m": round(float(np.percentile(near, 95)), 2) if len(near) else None,
        }
    return out


def skeleton_trees(mask):
    from skimage.morphology import skeletonize
    trees = {}
    for name, x0, x1, y0, y1 in REGIONS:
        c0 = max(0, int((x0 - XMIN) / CELL))
        c1 = min(GW, int((x1 - XMIN) / CELL))
        r0 = max(0, int((y0 - YMIN) / CELL))
        r1 = min(GH, int((y1 - YMIN) / CELL))
        sub = np.array(mask[r0:r1, c0:c1])
        if sub.sum() < 30:
            continue
        skel = skeletonize(sub.astype(bool))
        ys, xs = np.where(skel)
        if len(xs) < 10:
            continue
        world = np.column_stack((XMIN + (c0 + xs) * CELL, YMIN + (r0 + ys) * CELL))
        trees[name] = cKDTree(world)
        print("skeleton", name, len(xs), flush=True)
    return trees


def score_mask(edges, mask, on_mask):
    scores = {}
    pts = []
    regs = []
    for edge in edges:
        if edge.get("cls") == "motorway":
            continue
        for point in samples_of(edge["xy"], 6):
            pts.append(point)
            regs.append(region_of(*point))
    if not pts:
        return scores
    tree = cKDTree(np.array(pts))
    for name, x0, x1, y0, y1 in REGIONS:
        c0 = max(0, int((x0 - XMIN) / CELL))
        c1 = min(GW, int((x1 - XMIN) / CELL))
        r0 = max(0, int((y0 - YMIN) / CELL))
        r1 = min(GH, int((y1 - YMIN) / CELL))
        sub = np.array(mask[r0:r1, c0:c1])
        ys, xs = np.where(sub[::3, ::3])
        if len(xs) < 30:
            scores[name] = {"precision_5m": None, "recall_5m": None}
            continue
        world = np.column_stack((XMIN + (c0 + xs * 3) * CELL, YMIN + (r0 + ys * 3) * CELL))
        dist, _ = tree.query(world)
        recall = float(np.mean(dist <= 5))
        region_pts = [p for p, reg in zip(pts, regs) if reg == name]
        hit = sum(1 for point in region_pts[::2] if on_mask(point, 2))
        precision = hit / max(1, len(region_pts[::2]))
        scores[name] = {"precision_5m": round(precision, 3), "recall_5m": round(recall, 3)}
    return scores


def load_gis():
    data = json.load(open("/tmp/leonida_gis/layers/roads.geojson"))
    pts, kinds = [], []
    for feature in data["features"]:
        kind = feature["properties"].get("highway") or ""
        coords = feature["geometry"]["coordinates"]
        for point in samples_of(coords, 12):
            pts.append(point)
            kinds.append(kind)
    return (cKDTree(np.array(pts)), kinds) if pts else (None, None)


def load_traced():
    data = json.load(open(os.environ.get("TRACED", "/tmp/roads-v18.json")))
    lines = []
    for feature in data["features"]:
        coords = [lnglat_to_game(*p) for p in feature["geometry"]["coordinates"]]
        if len(coords) >= 2 and length_of(coords) >= 40:
            lines.append(coords)
    return lines


def merge_close_nodes(nodes, edges, tol=1.5):
    """One node id for endpoints that landed on the same junction."""
    used = sorted({edge["a"] for edge in edges} | {edge["b"] for edge in edges})
    if len(used) < 2:
        return edges
    pts = np.array([[nodes[i][0], nodes[i][1]] for i in used])
    tree = cKDTree(pts)
    parent = {i: i for i in used}

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for a, b in tree.query_pairs(tol):
        ia, ib = used[a], used[b]
        ra, rb = find(ia), find(ib)
        if ra != rb:
            parent[rb] = ra
    for edge in edges:
        edge["a"] = find(edge["a"])
        edge["b"] = find(edge["b"])
        edge["xy"][0] = (nodes[edge["a"]][0], nodes[edge["a"]][1])
        edge["xy"][-1] = (nodes[edge["b"]][0], nodes[edge["b"]][1])
    return [edge for edge in edges if edge["a"] != edge["b"] and edge["length"] >= 2]


def classify(nodes, edges, motors, gis_tree, gis_kinds):
    degree = Counter()
    for edge in edges:
        degree[edge["a"]] += 1
        degree[edge["b"]] += 1
    for edge in edges:
        d0, d1 = degree[edge["a"]], degree[edge["b"]]
        through = min(d0, d1) >= 2 and edge["length"] >= 80
        pts = samples_of(edge["xy"], 12)
        motor_d = None
        if motors is not None and pts:
            md, _ = motors.query(np.array(pts))
            motor_d = float(np.median(md))
        gis = ""
        if gis_tree is not None and pts:
            dist, idx = gis_tree.query(np.array(pts))
            near = [gis_kinds[int(i)] for d, i in zip(dist, idx) if d <= 12]
            if near:
                gis = Counter(near).most_common(1)[0][0]
        edge["gis"] = gis
        width = edge.get("width") or 0
        if motor_d is not None and motor_d < 18 and (edge["codex_type"] == 1 or gis in ("motorway", "trunk")):
            edge["cls"] = "motorway"
        elif edge["codex_type"] == 1 and (motor_d is None or motor_d >= 25):
            edge["cls"] = "primary"
        elif gis in ("motorway", "trunk", "primary"):
            edge["cls"] = "primary"
        elif gis == "secondary" or (width >= 9.5 and through):
            edge["cls"] = "secondary"
        elif width >= 1.5 and width < 4.2 and (edge["length"] < 55 or d0 == 1 or d1 == 1):
            edge["cls"] = "service"
        elif through and width >= 7.5:
            edge["cls"] = "secondary"
        elif edge["source"] == "gtavi" and edge["length"] >= 280 and through:
            edge["cls"] = "secondary"
        else:
            edge["cls"] = "residential"
        edge["d0"], edge["d1"] = d0, d1


def main():
    print("loading graph", flush=True)
    nodes, edges = load_gtavi()
    n, comps, frac = components_of(len(nodes), edges)
    print(f"gtavi edges {len(edges)} nodes {n} components {comps} largest {frac:.4f} km {sum(e['length'] for e in edges)/1000:.1f}", flush=True)
    edges = split_crossings(nodes, edges)
    edges = merge_close_nodes(nodes, edges, 1.5)
    n, comps, frac = components_of(len(nodes), edges)
    print(f"after crossings edges {len(edges)} nodes {n} components {comps} largest {frac:.4f}", flush=True)

    traced = load_traced()
    print("traced candidates", len(traced), flush=True)
    codex = load_codex()
    tree, owners, heads = edge_index(edges, 8)
    added = 0
    named = 0
    for edge in codex:
        matched, runs, frac_hit = covered_runs(edge["xy"], tree, owners, heads)
        if matched and frac_hit >= 0.45:
            for ei in matched:
                if edge["name"] and not edges[ei]["name"]:
                    edges[ei]["name"] = edge["name"]
                    named += 1
                if edge["type"] == 1:
                    edges[ei]["codex_type"] = 1
                elif edges[ei]["codex_type"] < 0:
                    edges[ei]["codex_type"] = edge["type"]
            if frac_hit >= 0.55:
                continue
        for run in runs:
            # Rebuild the index only every few inserts; a stale index still
            # finds the pre-existing roads, which is what conflation needs.
            node_id_a, edges, tree2, owners2, _ = attach_point(run[0], nodes, edges, tree, owners, 15)
            if tree2 is None:
                tree, owners, heads = edge_index(edges, 10)
            else:
                tree, owners = tree2, owners2
            node_id_b, edges, tree2, owners2, _ = attach_point(run[-1], nodes, edges, tree, owners, 15)
            if tree2 is None:
                tree, owners, heads = edge_index(edges, 10)
            else:
                tree, owners = tree2, owners2
            if node_id_a is None or node_id_b is None or node_id_a == node_id_b:
                continue
            xy = [(nodes[node_id_a][0], nodes[node_id_a][1]), *run[1:-1], (nodes[node_id_b][0], nodes[node_id_b][1])]
            edges.append({
                "a": node_id_a, "b": node_id_b, "xy": xy,
                "z0": nodes[node_id_a][2], "z1": nodes[node_id_b][2],
                "layer": 0, "name": edge["name"], "codex_type": edge["type"],
                "source": "codex", "gis": "", "width": 0.0, "plaza": False,
                "length": length_of(xy),
            })
            added += 1
            if added % 200 == 0:
                tree, owners, heads = edge_index(edges, 10)
                print("  codex added", added, flush=True)
    print("codex names copied", named, "edges added", added, flush=True)
    edges = merge_close_nodes(nodes, edges, 1.5)
    n, comps, frac = components_of(len(nodes), edges)
    print(f"BASE before snap: nodes {n} components {comps} largest {frac:.4f}", flush=True)
    base_stats = {"nodes": n, "components": comps, "largest_fraction": round(frac, 4)}

    mask = np.memmap(MASK_PATH, dtype=np.uint8, mode="r", shape=(GH, GW))
    on_mask = mask_lookup(mask)
    print("skeletons", flush=True)
    skel = skeleton_trees(mask)
    before = paint_distance(edges, skel)
    print("distance before", json.dumps(before), flush=True)
    snap_edges(nodes, edges, on_mask)
    after = paint_distance(edges, skel)
    print("distance after", json.dumps(after), flush=True)

    # Plaza crossings: off the mask, and not a bridge. Others stay and are flagged.
    on_frac = []
    for edge in edges:
        if edge.get("codex_type") == 1 and edge["layer"]:
            on_frac.append(1)
            continue
        pts = samples_of(edge["xy"], 8)
        on_frac.append(sum(1 for p in pts if on_mask(p, 1)) / max(1, len(pts)))
    mpts = []
    for feature in json.load(open(os.path.join(OUT, "motorways.json")))["features"]:
        xy = [lnglat_to_game(*p) for p in feature["geometry"]["coordinates"]]
        if len(xy) >= 2:
            mpts.extend(samples_of(xy, 12))
    motor_tree = cKDTree(np.array(mpts)) if mpts else None

    def near_motorway(edge):
        if motor_tree is None:
            return False
        pts = samples_of(edge["xy"], 16)
        if not pts:
            return False
        dist, _ = motor_tree.query(np.array(pts))
        return float(np.median(dist)) < 22

    def plaza_cross(edge, frac_on):
        # A short edge in downtown Vice City that never meets the carriageway
        # is the usual plaza or yard diagonal. Longer misses stay; the mask
        # does not cover every rural road.
        if not (0.12 > frac_on and 30 < edge["length"] < 220 and edge["layer"] == 0):
            return False
        if near_motorway(edge):
            return False
        mid = edge["xy"][len(edge["xy"]) // 2]
        return -1600 <= mid[0] <= 900 and -1400 <= mid[1] <= 700

    candidates = [i for i, frac_on in enumerate(on_frac) if plaza_cross(edges[i], frac_on)]
    print("plaza candidates", len(candidates), flush=True)
    dropped = 0
    flagged = 0
    guard = 0
    while True:
        adj = [[] for _ in range(len(nodes))]
        for ei, edge in enumerate(edges):
            adj[edge["a"]].append((edge["b"], ei))
            adj[edge["b"]].append((edge["a"], ei))
        bridge_ids = find_bridges(adj)
        removing = [i for i in candidates if i not in bridge_ids]
        if not removing or guard > 6:
            for i in candidates:
                if i < len(edges):
                    edges[i]["plaza"] = True
                    flagged += 1
            break
        removing_set = set(removing)
        edges = [edge for i, edge in enumerate(edges) if i not in removing_set]
        dropped += len(removing)
        # candidates were indices; rebuild from the flag on the next pass via on_frac recompute is heavy.
        # Remaining candidates are the bridges, already flagged above only when removing is empty.
        candidates = []
        for i, edge in enumerate(edges):
            if edge.get("plaza"):
                continue
            pts = samples_of(edge["xy"], 10)
            frac_on = sum(1 for p in pts if on_mask(p, 1)) / max(1, len(pts))
            if plaza_cross(edge, frac_on):
                candidates.append(i)
        guard += 1
        print("  dropped", dropped, "still", len(candidates), flush=True)
    print("plaza dropped", dropped, "flagged", flagged, flush=True)

    # Traced streets the two graphs both missed.
    tree, owners, heads = edge_index(edges, 8)
    traced_added = 0
    for ti, coords in enumerate(traced):
        if ti and ti % 1000 == 0:
            print("  traced scanned", ti, "added", traced_added, flush=True)
        _matched, runs, frac_hit = covered_runs(coords, tree, owners, heads, near=18, turn=math.radians(35))
        if frac_hit >= 0.4:
            continue
        for run in runs:
            if length_of(run) < 40:
                continue
            # Skip a line that already has a road beside it. Only then do we cut the graph.
            probe = samples_of(run, 12)
            pd, _ = tree.query(np.array(probe))
            if float(np.median(pd)) < 18:
                continue
            d0, _ = tree.query(run[0])
            d1, _ = tree.query(run[-1])
            if d0 > 18 and d1 > 18:
                continue
            node_a, edges, tree2, owners2, _ = attach_point(run[0], nodes, edges, tree, owners, 18)
            if tree2 is None:
                tree, owners, heads = edge_index(edges, 10)
            node_b, edges, tree2, owners2, _ = attach_point(run[-1], nodes, edges, tree, owners, 18)
            if tree2 is None:
                tree, owners, heads = edge_index(edges, 10)
            # Both ends on the network, or one end on it and the other a cul-de-sac.
            if node_a is None and node_b is None:
                continue
            if node_a is None or node_b is None:
                free = run[0] if node_a is None else run[-1]
                inward = run[1] if node_a is None else run[-2]
                vx, vy = free[0] - inward[0], free[1] - inward[1]
                norm = math.hypot(vx, vy) or 1
                ahead = (free[0] + vx / norm * 14, free[1] + vy / norm * 14)
                if on_mask(ahead, 1):
                    continue
            if node_a is None:
                node_a = len(nodes)
                nodes.append([run[0][0], run[0][1], 0.0])
            if node_b is None:
                node_b = len(nodes)
                nodes.append([run[-1][0], run[-1][1], 0.0])
            if node_a == node_b:
                continue
            xy = [(nodes[node_a][0], nodes[node_a][1]), *run[1:-1], (nodes[node_b][0], nodes[node_b][1])]
            edges.append({
                "a": node_a, "b": node_b, "xy": xy, "z0": 0, "z1": 0, "layer": 0,
                "name": "", "codex_type": -1, "source": "traced", "gis": "",
                "width": 0.0, "plaza": False, "length": length_of(xy),
            })
            traced_added += 1
            if traced_added % 100 == 0:
                tree, owners, heads = edge_index(edges, 10)
    print("traced added", traced_added, flush=True)

    motors = motor_tree
    gis_tree, gis_kinds = load_gis()
    classify(nodes, edges, motors, gis_tree, gis_kinds)

    n, comps, frac = components_of(len(nodes), edges)
    print(f"FINAL nodes {n} components {comps} largest {frac:.4f}", flush=True)

    features = []
    for edge in edges:
        if edge["cls"] == "motorway":
            continue
        props = {
            "kind": edge["cls"],
            "source": edge["source"],
            "w": round(max(3.2, min(edge["width"] or 6, 18)) / MPP, 1),
            "layer": edge["layer"],
        }
        if edge.get("name"):
            props["name"] = edge["name"]
        if edge.get("plaza"):
            props["plaza"] = 1
        features.append({
            "type": "Feature",
            "properties": props,
            "geometry": {"type": "LineString", "coordinates": [list(game_to_lnglat(*p)) for p in edge["xy"]]},
        })
    with open(os.path.join(OUT, "roads.json"), "w") as handle:
        json.dump({"type": "FeatureCollection", "features": features}, handle, separators=(",", ":"))

    # Routable graph. Node ids are the topology, so connectivity cannot drift.
    used = {}
    out_nodes = []

    def nid(node_id):
        if node_id not in used:
            used[node_id] = len(out_nodes)
            out_nodes.append(list(game_to_lnglat(nodes[node_id][0], nodes[node_id][1])))
        return used[node_id]

    code = {"motorway": 1, "primary": 2, "secondary": 3, "residential": 4, "service": 5}
    name_list, name_at = [], {}
    graph_edges = []
    for edge in edges:
        if edge.get("name") and edge["name"] not in name_at:
            name_at[edge["name"]] = len(name_list)
            name_list.append(edge["name"])
        graph_edges.append([
            nid(edge["a"]), nid(edge["b"]), round(edge["length"], 1),
            code[edge["cls"]], name_at.get(edge["name"], -1), int(edge["layer"]),
            edge["source"][0],
        ])
    with open(os.path.join(ROOT, "data", "roads-graph.json"), "w") as handle:
        json.dump({
            "names": name_list, "nodes": out_nodes, "edges": graph_edges,
            "class": {"1": "motorway", "2": "primary", "3": "secondary", "4": "residential", "5": "service"},
        }, handle, separators=(",", ":"))

    km = Counter()
    cnt = Counter()
    src = Counter()
    for edge in edges:
        if edge["cls"] == "motorway":
            km["motorway"] += edge["length"] / 1000
            continue
        km[edge["cls"]] += edge["length"] / 1000
        cnt[edge["cls"]] += 1
        src[edge["source"]] += edge["length"] / 1000
    scores = score_mask(edges, mask, on_mask)
    report = {
        "base_before_snap": base_stats,
        "final_nodes": n,
        "final_components": comps,
        "final_largest_fraction": round(frac, 4),
        "distance_before": before,
        "distance_after": after,
        "scores": scores,
        "class_km": {k: round(v, 1) for k, v in km.items()},
        "class_count": dict(cnt),
        "source_km": {k: round(v, 1) for k, v in src.items()},
        "plaza_dropped": dropped,
        "plaza_flagged": flagged,
        "traced_added": traced_added,
        "codex_added": added,
        "mask": "v18 mosaic mask: pale carriageway outside downtown; downtown pale paint within 12 m of a building, outside openings wider than about 34 m. Snap moves a vertex at most 15 m, perpendicular to the edge, onto that mask.",
    }
    with open("/tmp/streets-v19-report.json", "w") as handle:
        json.dump(report, handle, indent=2)
    print(json.dumps({k: report[k] for k in (
        "base_before_snap", "final_nodes", "final_components", "final_largest_fraction",
        "class_km", "scores", "plaza_dropped", "plaza_flagged", "traced_added",
    )}, indent=2))
    print("wrote", len(features), flush=True)


if __name__ == "__main__":
    main()
