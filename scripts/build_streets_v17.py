#!/usr/bin/env python3
"""v17 streets: paint centrelines, Codex where it agrees, one connected network.

The street mask is pale road paint that is actually street-width. Wide paved
areas (plazas, yards, the gold depot) are removed, including their rims, so
they are not traced into loops or diagonals. Codex lines are kept only where
they lie on that mask, and they are snapped onto the paint centreline.
"""

import json
import math
import os
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor

import cv2
import numpy as np
from scipy.spatial import cKDTree
from shapely.geometry import LineString

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "vector")
CACHE = "/tmp/gtavi-tiles"
LEFT, TOP, SIZE = -15872.0, 13312.0, 24576.0
DX, DY, SCALE = -16380.0, 16380.0, 32.0
MPP = 0.375
X0, X1 = 8143 * 4, 8176 * 4 + 3
Y0, Y1 = 8137 * 4, 8183 * 4 + 3
XMIN, YMIN = -9600.0, -8600.0
CELL = 2.0
GW = int((3200 - XMIN) / CELL) + 2
GH = int((9600 - YMIN) / CELL) + 2
MASK_PATH = "/tmp/street-mask-v17.dat"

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


def px_to_game(tx, ty, px, py):
    col = (tx * 256.0 + px) / 65536.0
    row = (ty * 256.0 + py) / 65536.0
    return (LEFT + (col - 127.0) * SIZE, TOP - (row - 127.0) * SIZE)


def length_of(coords):
    return sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(coords, coords[1:]))


def bearing(a, b):
    return math.atan2(b[0] - a[0], b[1] - a[1])


def ang(a, b):
    d = abs(a - b) % (2 * math.pi)
    return min(d, 2 * math.pi - d)


def samples(coords, step):
    out = [coords[0]]
    for a, b in zip(coords, coords[1:]):
        dist = math.hypot(b[0] - a[0], b[1] - a[1])
        n = max(1, int(dist / step))
        for t in range(1, n + 1):
            out.append((a[0] + (b[0] - a[0]) * t / n, a[1] + (b[1] - a[1]) * t / n))
    return out


def street_band(image):
    """Pale paint whose local width is a street, not a plaza or yard."""
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    hue = hsv[:, :, 0].astype(np.int16)
    sat = hsv[:, :, 1].astype(np.int16)
    val = hsv[:, :, 2].astype(np.int16)
    water = (hue > 85) & (hue < 115) & (sat > 80) & (val > 70)
    green = (hue > 45) & (hue < 95) & (sat > 40) & ~water
    gold = (hue >= 16) & (hue <= 32) & (sat >= 26) & (sat <= 80) & (val >= 185)
    road = ((sat < 42) & (val > 176) & ~water & ~green & ~gold).astype(np.uint8)
    road = cv2.morphologyEx(road, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
    dist = cv2.distanceTransform(road, cv2.DIST_L2, 5)
    # Full width about 1.6 m to 22 m. Wider cores are plazas, yards and aprons.
    lo = max(1, int(round(1.6 / MPP / 2)))
    hi = int(round(22 / MPP / 2))
    band = ((dist >= lo) & (dist <= hi)).astype(np.uint8)
    wide = (dist > hi + 2).astype(np.uint8)
    if int(wide.sum()):
        wide = cv2.dilate(wide, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11)))
        band[wide > 0] = 0
    # The tile edge is not a real kerb. Keep road pixels there so the
    # centreline runs to the boundary and meets the next tile.
    band[:8, :][road[:8, :] > 0] = 1
    band[-8:, :][road[-8:, :] > 0] = 1
    band[:, :8][road[:, :8] > 0] = 1
    band[:, -8:][road[:, -8:] > 0] = 1
    return band, dist


def trace_tile(task):
    tx, ty = task
    path = os.path.join(CACHE, f"16_{tx}_{ty}.jpg")
    image = cv2.imread(path) if os.path.exists(path) else None
    if image is None:
        return []
    band, dist = street_band(image)
    if int(band.sum()) < 50:
        return []
    mask = np.memmap(MASK_PATH, dtype=np.uint8, mode="r+", shape=(GH, GW))
    ys, xs = np.where(band[::2, ::2])
    if len(xs):
        gx, gy = px_to_game(tx, ty, xs * 2, ys * 2)
        gx = np.asarray(gx)
        gy = np.asarray(gy)
        cc = ((gx - XMIN) / CELL).astype(np.int32)
        rr = ((gy - YMIN) / CELL).astype(np.int32)
        ok = (rr >= 0) & (rr < GH) & (cc >= 0) & (cc < GW)
        mask[rr[ok], cc[ok]] = 1
        mask.flush()
    from skimage.morphology import skeletonize
    import sknw
    try:
        graph = sknw.build_sknw(skeletonize(band.astype(bool)).astype(np.uint8), multi=False)
    except Exception:
        return []
    changed = True
    min_px = 12.0 / MPP
    while changed:
        changed = False
        for u, v, data in list(graph.edges(data=True)):
            if graph.has_edge(u, v) and data.get("weight", 0) < min_px and (graph.degree(u) == 1 or graph.degree(v) == 1):
                graph.remove_edge(u, v)
                changed = True
        graph.remove_nodes_from([n for n in list(graph.nodes) if graph.degree(n) == 0])
    lines = []
    core = 10
    for _u, _v, data in graph.edges(data=True):
        pts = data["pts"]
        if len(pts) < 2:
            continue
        inside = ((pts[:, 1] > core) & (pts[:, 1] < 256 - core) & (pts[:, 0] > core) & (pts[:, 0] < 256 - core)).any()
        if not inside:
            continue
        coords = []
        step = max(1, len(pts) // 30)
        picked = list(pts[::step]) + [pts[-1]]
        widths = []
        for row, col in picked:
            r, c = int(row), int(col)
            coords.append(px_to_game(tx, ty, float(c), float(r)))
            if 0 <= r < dist.shape[0] and 0 <= c < dist.shape[1]:
                widths.append(float(dist[r, c]) * MPP * 2)
        if len(coords) >= 2 and length_of(coords) >= 12:
            lines.append((coords, float(np.median(widths)) if widths else 5.0))
    return lines


def load_codex():
    data = json.load(open(os.environ.get("CODEX", "/tmp/gtacodex/roads.json")))
    q = float(data["q"])
    raw = np.array(data["nodes"], float) / q
    names = data.get("names") or []
    edges = []
    for edge in data["edges"]:
        a, b, _length, kind = edge[0], edge[1], edge[2], edge[3]
        shape = edge[4] if len(edge) > 4 else []
        name_i = edge[5] if len(edge) > 5 else -1
        seq = [(raw[a * 2 + 1] * SCALE + DX, -raw[a * 2] * SCALE + DY)]
        for k in range(0, len(shape), 2):
            seq.append((shape[k + 1] / q * SCALE + DX, -shape[k] / q * SCALE + DY))
        seq.append((raw[b * 2 + 1] * SCALE + DX, -raw[b * 2] * SCALE + DY))
        cleaned = [seq[0]]
        for pt in seq[1:]:
            if math.hypot(pt[0] - cleaned[-1][0], pt[1] - cleaned[-1][1]) > 0.5:
                cleaned.append(pt)
        if len(cleaned) < 2:
            continue
        name = names[name_i] if isinstance(name_i, int) and 0 <= name_i < len(names) else ""
        edges.append({"xy": cleaned, "type": int(kind), "name": name or ""})
    return edges


def motor_tree():
    pts = []
    for feature in json.load(open(os.path.join(OUT, "motorways.json")))["features"]:
        xy = [lnglat_to_game(*p) for p in feature["geometry"]["coordinates"]]
        pts.extend(samples(xy, 12) if len(xy) >= 2 else [])
    return cKDTree(np.array(pts)) if pts else None


def point_index(lines):
    pts, owner = [], []
    for i, coords in enumerate(lines):
        for p in samples(coords, 4):
            pts.append(p)
            owner.append(i)
    return (cKDTree(np.array(pts)), np.array(owner)) if pts else (None, None)


def on_mask(p, mask, rad=0):
    c = int((p[0] - XMIN) / CELL)
    r = int((p[1] - YMIN) / CELL)
    if not (0 <= r < GH and 0 <= c < GW):
        return False
    if rad == 0:
        return bool(mask[r, c])
    r0, r1 = max(0, r - rad), min(GH, r + rad + 1)
    c0, c1 = max(0, c - rad), min(GW, c + rad + 1)
    return bool(mask[r0:r1, c0:c1].any())


def paint_fraction(a, b, mask):
    dist = math.hypot(b[0] - a[0], b[1] - a[1])
    n = max(1, int(dist / 2))
    hit = 0
    for t in range(n + 1):
        p = (a[0] + (b[0] - a[0]) * t / n, a[1] + (b[1] - a[1]) * t / n)
        hit += on_mask(p, mask, 1)
    return hit / (n + 1)


def region_of(x, y):
    for name, x0, x1, y0, y1 in REGIONS:
        if x0 <= x <= x1 and y0 <= y <= y1:
            return name
    return "other"


def main():
    mask = np.memmap(MASK_PATH, dtype=np.uint8, mode="w+", shape=(GH, GW))
    mask[:] = 0
    mask.flush()
    tasks = [(tx, ty) for ty in range(Y0, Y1 + 1) for tx in range(X0, X1 + 1)]
    only = os.environ.get("TILES")
    if only:
        tasks = [tuple(int(v) for v in pair.split(",")) for pair in only.split(";")]
    print("tiles", len(tasks), flush=True)
    traced = []
    done = 0
    with ProcessPoolExecutor(max_workers=8) as pool:
        for lines in pool.map(trace_tile, tasks, chunksize=12):
            traced.extend(lines)
            done += 1
            if done % 2500 == 0:
                print("  ", done, "lines", len(traced), flush=True)
    print("traced pieces", len(traced), flush=True)
    mask.flush()
    mask = np.memmap(MASK_PATH, dtype=np.uint8, mode="r", shape=(GH, GW))

    # Drop a shorter piece that lies on top of a longer one (tile overlap).
    traced.sort(key=lambda item: -length_of(item[0]))
    kept_lines, kept_w = [], []
    tree = None
    owners = None
    acc = []
    for coords, width in traced:
        pts = samples(coords, 6)
        if tree is not None and pts:
            dist, idx = tree.query(np.array(pts))
            if np.mean(dist <= 3.5) > 0.7:
                continue
        kept_lines.append(coords)
        kept_w.append(width)
        acc.extend(samples(coords, 8))
        if tree is None or len(kept_lines) % 400 == 0:
            tree = cKDTree(np.array(acc))
    print("after dedup", len(kept_lines), flush=True)

    codex = load_codex()
    cpts, cown = [], []
    for i, edge in enumerate(codex):
        for p in samples(edge["xy"], 6):
            cpts.append(p)
            cown.append(i)
    ctree = cKDTree(np.array(cpts))
    motors = motor_tree()

    # Attribute skeleton edges from the nearest Codex road, and snap is already
    # the paint centreline. Drop nothing that is on the mask.
    edges = []
    for coords, width in zip(kept_lines, kept_w):
        pts = samples(coords, 8)
        dist, idx = ctree.query(np.array(pts))
        near = dist <= 8
        source, name, ctype = "traced", "", -1
        if np.mean(near) >= 0.45:
            votes = Counter(int(cown[i]) for i, ok in enumerate(near) if ok)
            ci = votes.most_common(1)[0][0]
            source, name, ctype = "codex", codex[ci]["name"], codex[ci]["type"]
        # A freeway carriageway is drawn by the v15 motorway layer.
        if motors is not None and ctype == 1:
            md, _ = motors.query(np.array(pts))
            if np.median(md) < 22:
                continue
        edges.append({
            "xy": coords, "w": width, "source": source, "name": name,
            "codex_type": ctype, "length": length_of(coords),
        })
    print("skeleton edges", len(edges), flush=True)

    # Codex highways that are not the painted motorway stay as main roads,
    # unless they only cross a plaza (no street paint nearby).
    sk_pts = []
    for edge in edges:
        sk_pts.extend(samples(edge["xy"], 8))
    sk_tree = cKDTree(np.array(sk_pts)) if sk_pts else None
    for edge in codex:
        if edge["type"] != 1:
            continue
        pts = samples(edge["xy"], 10)
        if motors is not None:
            md, _ = motors.query(np.array(pts))
            if np.median(md) < 28:
                continue
        if sk_tree is not None:
            sd, _ = sk_tree.query(np.array(pts))
            if np.mean(sd <= 10) > 0.5:
                continue  # already represented by the snapped centreline
        on_road = np.mean([on_mask(p, mask, 2) for p in pts[::2]]) if pts else 0
        if on_road < 0.25:
            continue
        edges.append({
            "xy": edge["xy"], "w": 10.0, "source": "codex", "name": edge["name"],
            "codex_type": 1, "length": length_of(edge["xy"]),
        })
    print("with extra highways", len(edges), flush=True)

    # Endpoint graph. Merge ends within 6 m, then bridge paint gaps up to 20 m.
    def cluster_and_bridge(edges, reach, rounds):
        for _ in range(rounds):
            ends = []
            for i, edge in enumerate(edges):
                ends.append((edge["xy"][0], i, 0))
                ends.append((edge["xy"][-1], i, 1))
            if len(ends) < 2:
                return
            arr = np.array([e[0] for e in ends])
            tree = cKDTree(arr)
            parent = list(range(len(ends)))

            def find(a):
                while parent[a] != a:
                    parent[a] = parent[parent[a]]
                    a = parent[a]
                return a

            for a, b in tree.query_pairs(6.0):
                ra, rb = find(a), find(b)
                if ra != rb:
                    parent[rb] = ra
            groups = defaultdict(list)
            for i in range(len(ends)):
                groups[find(i)].append(i)
            # Move every end in a cluster onto the mean, so tile seams meet.
            for members in groups.values():
                if len(members) < 2:
                    continue
                mean = np.mean(arr[members], axis=0)
                for i in members:
                    _p, li, which = ends[i]
                    if which == 0:
                        edges[li]["xy"][0] = (float(mean[0]), float(mean[1]))
                    else:
                        edges[li]["xy"][-1] = (float(mean[0]), float(mean[1]))
            # Bridge remaining singletons that the paint joins.
            singles = [ends[members[0]] for members in groups.values() if len(members) == 1]
            if len(singles) < 2:
                continue
            st = cKDTree(np.array([s[0] for s in singles]))
            used = set()
            bridges = 0
            for i, (p, li, which) in enumerate(singles):
                if i in used:
                    continue
                dist, js = st.query(p, k=min(8, len(singles)))
                for d, j in zip(np.atleast_1d(dist), np.atleast_1d(js)):
                    j = int(j)
                    if j == i or j in used or d < 1 or d > reach:
                        continue
                    q, lj, wj = singles[j]
                    if lj == li:
                        continue
                    inward = bearing(edges[li]["xy"][1] if which == 0 else edges[li]["xy"][-2], p) if len(edges[li]["xy"]) > 1 else 0
                    toward = bearing(p, q)
                    aligned = ang(inward, toward) < math.radians(40)
                    if d <= 8 or (aligned and paint_fraction(p, q, mask) >= 0.5) or paint_fraction(p, q, mask) >= 0.7:
                        edges[li]["xy"].insert(0, q) if which == 0 else edges[li]["xy"].append(q)
                        used.add(i)
                        used.add(j)
                        bridges += 1
                        break
            print("  bridges", bridges, "reach", reach, flush=True)
            if bridges == 0:
                break

    cluster_and_bridge(edges, 36, 5)

    # Drop isolated scraps under 30 m. Keep a short piece that shares an end
    # with a longer road (a real stub).
    def components(edges):
        parent = list(range(len(edges)))

        def find(a):
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        ends = []
        for i, edge in enumerate(edges):
            ends.append((edge["xy"][0], i))
            ends.append((edge["xy"][-1], i))
        if not ends:
            return {}
        tree = cKDTree(np.array([e[0] for e in ends]))
        for a, b in tree.query_pairs(4.0):
            ia, ib = ends[a][1], ends[b][1]
            ra, rb = find(ia), find(ib)
            if ra != rb:
                parent[rb] = ra
        groups = defaultdict(list)
        for i in range(len(edges)):
            groups[find(i)].append(i)
        return groups

    groups = components(edges)
    drop = set()
    for members in groups.values():
        total = sum(edges[i]["length"] for i in members)
        if total < 30 and len(members) <= 2:
            drop.update(members)
    edges = [e for i, e in enumerate(edges) if i not in drop]
    print("after scrap drop", len(edges), flush=True)

    # Classify from paint width and whether the road carries through.
    deg_pts = []
    for edge in edges:
        deg_pts.append(edge["xy"][0])
        deg_pts.append(edge["xy"][-1])
    deg = Counter()
    if deg_pts:
        dt = cKDTree(np.array(deg_pts))
        parent = list(range(len(deg_pts)))

        def find(a):
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        for a, b in dt.query_pairs(4):
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[rb] = ra
        for i in range(len(deg_pts)):
            deg[find(i)] += 1
        end_deg = []
        for i in range(0, len(deg_pts), 2):
            end_deg.append((deg[find(i)], deg[find(i + 1)]))
    else:
        end_deg = []
    for edge, (d0, d1) in zip(edges, end_deg):
        width = edge["w"]
        if edge["codex_type"] == 1:
            edge["cls"] = "primary"
        elif width >= 9.5 and edge["length"] >= 120 and min(d0, d1) >= 2:
            edge["cls"] = "secondary"
        elif width < 4.2 and (edge["length"] < 55 or d0 == 1 or d1 == 1):
            edge["cls"] = "service"
        elif width >= 7.5 and edge["length"] >= 80:
            edge["cls"] = "secondary"
        else:
            edge["cls"] = "residential"
        edge["d0"], edge["d1"] = d0, d1

    # Smooth between the pinned ends.
    for edge in edges:
        coords = edge["xy"]
        if len(coords) < 3:
            continue
        pts = list(coords)
        nxt = [pts[0]]
        for a, b in zip(pts, pts[1:]):
            nxt.append((0.75 * a[0] + 0.25 * b[0], 0.75 * a[1] + 0.25 * b[1]))
            nxt.append((0.25 * a[0] + 0.75 * b[0], 0.25 * a[1] + 0.75 * b[1]))
        nxt.append(pts[-1])
        line = LineString(nxt)
        simple = list(line.simplify(1.4).coords) if line.length > 3 else [pts[0], pts[-1]]
        simple[0], simple[-1] = coords[0], coords[-1]
        edge["xy"] = simple
        edge["length"] = length_of(simple)

    features = []
    for edge in edges:
        props = {
            "kind": edge["cls"],
            "source": edge["source"],
            "w": round(max(3.2, min(edge["w"], 18)) / MPP, 1),
        }
        if edge.get("name"):
            props["name"] = edge["name"]
        features.append({
            "type": "Feature",
            "properties": props,
            "geometry": {"type": "LineString", "coordinates": [game_to_lnglat(*p) for p in edge["xy"]]},
        })
    with open(os.path.join(OUT, "roads.json"), "w") as handle:
        json.dump({"type": "FeatureCollection", "features": features}, handle, separators=(",", ":"))

    # Routable graph from the same edges, plus v15 motorway centrelines.
    nodes, ids, graph_edges, name_list, name_at = [], {}, [], [], {}

    def nid(pt):
        key = (round(pt[0], 1), round(pt[1], 1))
        if key not in ids:
            ids[key] = len(nodes)
            nodes.append(list(game_to_lnglat(*pt)))
        return ids[key]

    code = {"primary": 2, "secondary": 3, "residential": 4, "service": 5}
    for edge in edges:
        if edge.get("name") and edge["name"] not in name_at:
            name_at[edge["name"]] = len(name_list)
            name_list.append(edge["name"])
        graph_edges.append([
            nid(edge["xy"][0]), nid(edge["xy"][-1]), round(edge["length"], 1),
            code[edge["cls"]], name_at.get(edge["name"], -1), 0, edge["source"][0],
        ])
    for feature in json.load(open(os.path.join(OUT, "motorways.json")))["features"]:
        xy = [lnglat_to_game(*p) for p in feature["geometry"]["coordinates"]]
        if len(xy) < 2:
            continue
        graph_edges.append([nid(xy[0]), nid(xy[-1]), round(length_of(xy), 1), 1, -1, 0, "m"])
    with open(os.path.join(ROOT, "data", "roads-graph.json"), "w") as handle:
        json.dump({"names": name_list, "nodes": nodes, "edges": graph_edges,
                   "class": {"1": "motorway", "2": "primary", "3": "secondary", "4": "residential", "5": "service"}},
                  handle, separators=(",", ":"))

    # Components on street nodes only.
    parent = list(range(len(nodes)))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    street_n = 0
    seen_node = set()
    for e in graph_edges:
        if e[6] == "m":
            continue
        find_a, find_b = find(e[0]), find(e[1])
        if find_a != find_b:
            parent[find_b] = find_a
        seen_node.add(e[0])
        seen_node.add(e[1])
    street_n = len(seen_node)
    comp = Counter(find(i) for i in seen_node)
    sizes = sorted(comp.values(), reverse=True)
    largest = sizes[0] if sizes else 0
    # Class lengths.
    km = Counter()
    cnt = Counter()
    src = Counter()
    reg = defaultdict(Counter)
    for edge in edges:
        km[edge["cls"]] += edge["length"] / 1000
        cnt[edge["cls"]] += 1
        src[edge["source"]] += edge["length"] / 1000
        mid = edge["xy"][len(edge["xy"]) // 2]
        reg[region_of(*mid)][edge["source"]] += edge["length"] / 1000
        reg[region_of(*mid)][edge["cls"]] += edge["length"] / 1000
    report = {
        "mask": "HSV pale paint (S<42, V>176), excluding water, vegetation and motorway gold. Kept only where the local full width is about 1.6–22 m, and not beside a wider paved core, so plazas and yards are not traced.",
        "nodes": street_n,
        "components": len(comp),
        "largest_fraction": round(largest / street_n, 4) if street_n else 0,
        "largest": largest,
        "class_count": dict(cnt),
        "class_km": {k: round(v, 1) for k, v in km.items()},
        "source_km": {k: round(v, 1) for k, v in src.items()},
        "region_km": {k: {a: round(b, 1) for a, b in v.items()} for k, v in reg.items()},
    }
    print(json.dumps({k: report[k] for k in ("nodes", "components", "largest_fraction", "class_km", "source_km")}, indent=2))
    with open("/tmp/streets-v17-report.json", "w") as handle:
        json.dump(report, handle, indent=2)
    print("wrote", len(features), flush=True)


if __name__ == "__main__":
    main()
