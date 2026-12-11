#!/usr/bin/env python3
"""Build the v16 street graph.

GTA Codex is the road wherever it has one. Gaps are filled from the zoom-16
street paint, then the State of Leonida GIS, then the GTAVIMap graph.
Filler ends snap onto the Codex network. v15 motorways are left as drawn.
"""

import json
import math
import os
import urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed

import cv2
import numpy as np
from scipy.spatial import cKDTree
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import substring, unary_union
from shapely.strtree import STRtree

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "vector")
CACHE = "/tmp/gtavi-tiles"
CODEX_PATH = os.environ.get("CODEX", "/tmp/gtacodex/roads.json")
GIS_PATH = os.environ.get("GIS", "/tmp/leonida_gis/layers/roads.geojson")

LEFT, TOP, SIZE = -15872.0, 13312.0, 24576.0
DX, DY, SCALE = -16380.0, 16380.0, 32.0
MPP = 0.375  # game metres per zoom-16 pixel
X0, X1 = 8143 * 4, 8176 * 4 + 3
Y0, Y1 = 8137 * 4, 8183 * 4 + 3

# Game-metre boxes for the validation regions.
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
    x = LEFT + (column * 256.0 - 127.0) * SIZE
    y = TOP - (row * 256.0 - 127.0) * SIZE
    return (x, y)


def px_to_game(tx, ty, px, py):
    col = (tx * 256 + px) / 65536.0
    row = (ty * 256 + py) / 65536.0
    return (LEFT + (col - 127.0) * SIZE, TOP - (row - 127.0) * SIZE)


def length_of(coords):
    return sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(coords, coords[1:]))


def bearing(a, b):
    return math.atan2(b[0] - a[0], b[1] - a[1])


def angle_delta(a, b):
    d = abs(a - b) % (2 * math.pi)
    return min(d, 2 * math.pi - d)


def chaikin(coords):
    if len(coords) < 3:
        return coords
    pts = list(coords)
    for _ in range(2):
        nxt = [pts[0]]
        for a, b in zip(pts, pts[1:]):
            nxt.append((0.75 * a[0] + 0.25 * b[0], 0.75 * a[1] + 0.25 * b[1]))
            nxt.append((0.25 * a[0] + 0.75 * b[0], 0.25 * a[1] + 0.75 * b[1]))
        nxt.append(pts[-1])
        pts = nxt
    line = LineString(pts)
    if line.length < 3:
        return [coords[0], coords[-1]]
    simple = list(line.simplify(1.3).coords)
    simple[0] = coords[0]
    simple[-1] = coords[-1]
    return simple


def trace_tile(task):
    tx, ty = task
    path = os.path.join(CACHE, f"16_{tx}_{ty}.jpg")
    if not os.path.exists(path):
        url = f"https://map-tiles.b-cdn.net/assets/gtavi/day/16/{tx}_{ty}.jpg"
        try:
            urllib.request.urlretrieve(url, path)
        except Exception:
            return [], []
    image = cv2.imread(path)
    if image is None:
        return [], []
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    hue = hsv[:, :, 0].astype(np.int16)
    sat = hsv[:, :, 1].astype(np.int16)
    val = hsv[:, :, 2].astype(np.int16)
    water = (hue > 85) & (hue < 115) & (sat > 80) & (val > 70)
    green = (hue > 45) & (hue < 95) & (sat > 30) & ~water
    gold = (hue >= 16) & (hue <= 30) & (sat >= 28) & (sat <= 70) & (val >= 190)
    road = (sat < 38) & (val > 184) & ~water & ~green & ~gold
    mask = road.astype(np.uint8)
    if int(mask.sum()) < 80:
        return [], []
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
    dist = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
    # Half-width over about 16 game metres is a plaza or yard, not a carriageway.
    wide = (dist > (16.0 / MPP)).astype(np.uint8)
    plazas = []
    if int(wide.sum()) > 400:
        closed = cv2.morphologyEx(wide, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
        contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for contour in contours:
            if cv2.contourArea(contour) < 700:
                continue
            approx = cv2.approxPolyDP(contour, 2.5, True).reshape(-1, 2)
            if len(approx) < 3:
                continue
            ring = [px_to_game(tx, ty, float(px), float(py)) for px, py in approx]
            plazas.append(ring)
    narrow = mask.copy()
    narrow[dist > (16.0 / MPP)] = 0
    if int(narrow.sum()) < 40:
        return [], plazas
    from skimage.morphology import skeletonize
    import sknw
    skel = skeletonize(narrow.astype(bool)).astype(np.uint8)
    graph = sknw.build_sknw(skel, multi=False)
    lines = []
    min_px = 8.0 / MPP
    for u, v, data in graph.edges(data=True):
        if data.get("weight", 0) < min_px and (graph.degree(u) == 1 or graph.degree(v) == 1):
            continue
        pts = data["pts"]
        coords = []
        step = max(1, len(pts) // 40)
        for row, col in pts[::step]:
            coords.append(px_to_game(tx, ty, float(col), float(row)))
        end = pts[-1]
        last = px_to_game(tx, ty, float(end[1]), float(end[0]))
        if not coords or coords[-1] != last:
            coords.append(last)
        if len(coords) >= 2 and length_of(coords) >= 12:
            # Local half-width in game metres, along the skeleton.
            half = []
            for row, col in pts[:: max(1, len(pts) // 8)]:
                r, c = int(row), int(col)
                if 0 <= r < dist.shape[0] and 0 <= c < dist.shape[1]:
                    half.append(float(dist[r, c]) * MPP)
            width = (np.median(half) * 2) if half else 5.0
            lines.append((coords, float(width)))
    return lines, plazas


def load_codex():
    data = json.load(open(CODEX_PATH))
    q = float(data["q"])
    nodes_raw = np.array(data["nodes"], float) / q
    names = data.get("names") or []
    node_xy = {}
    for i in range(len(nodes_raw) // 2):
        lat, lng = nodes_raw[i * 2], nodes_raw[i * 2 + 1]
        node_xy[i] = (lng * SCALE + DX, -lat * SCALE + DY)
    edges = []
    for edge in data["edges"]:
        a, b, length, kind = edge[0], edge[1], edge[2], edge[3]
        shape = edge[4] if len(edge) > 4 else []
        name_i = edge[5] if len(edge) > 5 else -1
        seq = [node_xy[a]]
        for k in range(0, len(shape), 2):
            lat, lng = shape[k] / q, shape[k + 1] / q
            seq.append((lng * SCALE + DX, -lat * SCALE + DY))
        seq.append(node_xy[b])
        cleaned = [seq[0]]
        for pt in seq[1:]:
            if math.hypot(pt[0] - cleaned[-1][0], pt[1] - cleaned[-1][1]) > 0.4:
                cleaned.append(pt)
        if len(cleaned) < 2 or length_of(cleaned) < 2:
            continue
        name = names[name_i] if isinstance(name_i, int) and 0 <= name_i < len(names) else ""
        edges.append({
            "a": a, "b": b, "xy": cleaned, "codex_type": int(kind),
            "name": name or "", "length": length_of(cleaned), "source": "codex",
            "oneway": 0, "bridge": 0,
        })
    return node_xy, edges, names


def line_samples(coords, step):
    out = []
    for a, b in zip(coords, coords[1:]):
        dist = math.hypot(b[0] - a[0], b[1] - a[1])
        n = max(1, int(dist / step))
        for t in range(n + 1):
            out.append((a[0] + (b[0] - a[0]) * t / n, a[1] + (b[1] - a[1]) * t / n))
    return out


def covered_fraction(coords, tree, limit):
    pts = line_samples(coords, 12)
    if not pts:
        return 1
    dist, _ = tree.query(np.array(pts))
    return float(np.mean(dist <= limit))


def gis_lines():
    data = json.load(open(GIS_PATH))
    out = []
    for feature in data["features"]:
        coords = [tuple(p) for p in feature["geometry"]["coordinates"]]
        if len(coords) < 2:
            continue
        props = feature["properties"] or {}
        out.append({
            "xy": coords,
            "cls": props.get("highway") or "residential",
            "oneway": 1 if props.get("oneway") == "yes" else 0,
            "bridge": 1 if str(props.get("bridge")) in ("yes", "1", "true") else 0,
            "layer": props.get("layer") or 0,
        })
    return out


def graph_lines():
    path = os.environ.get("GTAVI_ROADS", "/tmp/gtavi-roads-v15.json")
    data = json.load(open(path))
    out = []
    for feature in data["features"]:
        kind = feature["properties"].get("kind")
        if kind in ("motorway", "rail"):
            continue
        coords = [lnglat_to_game(x, y) for x, y in feature["geometry"]["coordinates"]]
        if len(coords) < 2 or length_of(coords) < 20:
            continue
        mapped = {"primary": "primary", "secondary": "secondary", "minor": "residential", "track": "service"}.get(kind, "residential")
        out.append({"xy": coords, "cls": mapped})
    return out


def motorway_lines():
    data = json.load(open(os.path.join(OUT, "motorways.json")))
    out = []
    for feature in data["features"]:
        coords = [lnglat_to_game(x, y) for x, y in feature["geometry"]["coordinates"]]
        if len(coords) >= 2:
            out.append(coords)
    return out


def point_tree(lines):
    pts = []
    for coords in lines:
        pts.extend(line_samples(coords, 8))
    if not pts:
        return None
    return cKDTree(np.array(pts))


def classify_codex(edges, motor_tree, gis):
    gis_pts, gis_cls, gis_oneway, gis_bridge = [], [], [], []
    for item in gis:
        for pt in line_samples(item["xy"], 10):
            gis_pts.append(pt)
            gis_cls.append(item["cls"])
            gis_oneway.append(item["oneway"])
            gis_bridge.append(item["bridge"])
    gis_tree = cKDTree(np.array(gis_pts)) if gis_pts else None
    class_of = {
        "motorway": "primary", "trunk": "primary", "primary": "primary",
        "secondary": "secondary", "residential": "residential",
        "service": "service", "unclassified": "residential", "tertiary": "secondary",
    }
    for edge in edges:
        samples = line_samples(edge["xy"], 15)
        if edge["codex_type"] == 1 and motor_tree is not None and samples:
            dist, _ = motor_tree.query(np.array(samples))
            edge["motor_dist"] = float(np.median(dist))
            edge["cls"] = "motorway" if edge["motor_dist"] < 24 else "primary"
        else:
            edge["motor_dist"] = None
            edge["cls"] = "residential"
        if gis_tree is not None and samples and edge["cls"] != "motorway":
            dist, idx = gis_tree.query(np.array(samples))
            near = dist <= 8
            if np.mean(near) >= 0.45:
                votes = Counter(class_of.get(gis_cls[i], "residential") for i, ok in enumerate(near) if ok)
                edge["cls"] = votes.most_common(1)[0][0]
                if any(gis_oneway[i] and dist[i] <= 8 for i in range(len(dist))):
                    edge["oneway"] = 1
                if any(gis_bridge[i] and dist[i] <= 8 for i in range(len(dist))):
                    edge["bridge"] = 1
        edge["width_m"] = {"motorway": 12, "primary": 10, "secondary": 7.2, "residential": 5.0, "service": 3.2}[edge["cls"]]


def promote_through_routes(edges):
    """A long straight run of ordinary streets is a secondary road."""
    adj = defaultdict(list)
    for i, edge in enumerate(edges):
        if edge["source"] != "codex" or edge["cls"] in ("motorway", "primary", "secondary"):
            continue
        adj[edge["a"]].append(i)
        adj[edge["b"]].append(i)
    seen = set()

    def walk(start_edge, start_node):
        chain = []
        prev, cur, ei = None, start_node, start_edge
        heading = None
        while ei is not None and ei not in seen:
            edge = edges[ei]
            h = bearing(edge["xy"][0], edge["xy"][-1])
            if heading is not None and angle_delta(heading, h) > math.radians(22) and angle_delta(heading + math.pi, h) > math.radians(22):
                break
            chain.append(ei)
            seen.add(ei)
            heading = h
            nxt_node = edge["b"] if edge["a"] == cur else edge["a"]
            nxt = [j for j in adj[nxt_node] if j not in seen]
            if len(adj[nxt_node]) != 2 or len(nxt) != 1:
                break
            prev, cur, ei = cur, nxt_node, nxt[0]
        return chain

    for start in list(adj):
        for ei in list(adj[start]):
            if ei in seen:
                continue
            chain = walk(ei, start)
            total = sum(edges[j]["length"] for j in chain)
            dead = sum(1 for j in chain if edges[j]["length"] < 45)
            if total >= 480 and dead < len(chain) / 2:
                for j in chain:
                    if edges[j]["cls"] == "residential":
                        edges[j]["cls"] = "secondary"
            elif total < 70 and len(chain) == 1:
                edges[chain[0]]["cls"] = "service"


def add_fillers(base_edges, candidates, tree, limit=12):
    kept = []
    pts = []
    for coords in (e["xy"] for e in base_edges):
        pts.extend(line_samples(coords, 10))
    if tree is not None:
        pass
    growing = cKDTree(np.array(pts)) if pts else None
    for item in sorted(candidates, key=lambda it: -length_of(it["xy"])):
        coords = item["xy"]
        if growing is not None and covered_fraction(coords, growing, limit) >= 0.55:
            continue
        kept.append(item)
        extra = line_samples(coords, 10)
        if extra:
            all_pts = (growing.data if growing is not None else np.empty((0, 2)))
            growing = cKDTree(np.vstack([all_pts, np.array(extra)]) if len(all_pts) else np.array(extra))
    return kept


def assemble(node_xy, edges, fillers):
    """Snap filler endpoints onto the network and split edges where they join."""
    next_id = (max(node_xy) + 1) if node_xy else 0
    edge_geoms = [LineString(e["xy"]) for e in edges]
    edge_index = STRtree(edge_geoms) if edge_geoms else None

    def nearest_node(pt, nodes):
        if not nodes:
            return None, 1e9
        arr = np.array(list(nodes.values()))
        ids = list(nodes.keys())
        tree = cKDTree(arr)
        dist, i = tree.query(pt)
        return ids[int(i)], float(dist)

    # Rebuild the node tree as the set grows. 12 m snap, then a collinear 20 m bridge.
    node_items = dict(node_xy)

    def snap(pt, heading, reach):
        nonlocal edge_index, edge_geoms
        best_id, best_d = nearest_node(pt, node_items)
        if best_id is not None and best_d <= reach:
            return best_id
        if edge_index is None:
            return None
        point = Point(pt)
        hits = edge_index.query(point.buffer(reach))
        best = None
        for hit in hits:
            geom = edge_geoms[int(hit)]
            dist = geom.distance(point)
            if dist > reach:
                continue
            proj = geom.interpolate(geom.project(point))
            target = (proj.x, proj.y)
            if reach > 12:
                direction = bearing(pt, target)
                if angle_delta(heading, direction) > math.radians(28):
                    continue
            if best is None or dist < best[0]:
                best = (dist, int(hit), target)
        if best is None:
            return None
        return split_at(best[1], best[2])

    def split_at(index, target):
        nonlocal next_id, edge_index, edge_geoms
        edge = edges[index]
        line = edge_geoms[index]
        dist_along = line.project(Point(target))
        if dist_along <= 4:
            return edge["a"]
        if line.length - dist_along <= 4:
            return edge["b"]
        left = list(substring(line, 0, dist_along).coords)
        right = list(substring(line, dist_along, line.length).coords)
        node = next_id
        next_id += 1
        node_items[node] = target
        edge["xy"] = left
        edge["b"] = node
        edge["length"] = length_of(left)
        born = dict(edge)
        born["a"] = node
        born["xy"] = right
        born["length"] = length_of(right)
        edges.append(born)
        edge_geoms[index] = LineString(left)
        edge_geoms.append(LineString(right))
        edge_index = STRtree(edge_geoms)
        return node

    added = 0
    for filler in fillers:
        coords = filler["xy"]
        h0 = bearing(coords[min(2, len(coords) - 1)], coords[0])
        h1 = bearing(coords[max(0, len(coords) - 3)], coords[-1])
        a = snap(coords[0], h0, 12) 
        b = snap(coords[-1], h1, 12)
        if a is None:
            a = snap(coords[0], h0, 20)
        if b is None:
            b = snap(coords[-1], h1, 20)
        if a is None:
            a = next_id
            next_id += 1
            node_items[a] = coords[0]
        else:
            coords[0] = node_items[a]
        if b is None:
            b = next_id
            next_id += 1
            node_items[b] = coords[-1]
        else:
            coords[-1] = node_items[b]
        if a == b or length_of(coords) < 8:
            continue
        edges.append({
            "a": a, "b": b, "xy": coords, "codex_type": -1, "name": "",
            "length": length_of(coords), "source": filler["source"], "oneway": filler.get("oneway", 0),
            "bridge": filler.get("bridge", 0), "cls": filler["cls"],
            "width_m": filler.get("width_m", 5.0), "motor_dist": None,
        })
        added += 1
    return node_items, added


def region_of(x, y):
    for name, x0, x1, y0, y1 in REGIONS:
        if x0 <= x <= x1 and y0 <= y <= y1:
            return name
    return "other"


def main():
    print("loading codex", flush=True)
    node_xy, edges, names = load_codex()
    print(" codex edges", len(edges), "km", round(sum(e["length"] for e in edges) / 1000, 1), flush=True)
    motors = motorway_lines()
    motor_tree = point_tree(motors)
    gis = gis_lines()
    classify_codex(edges, motor_tree, gis)
    promote_through_routes(edges)

    print("tracing tiles", flush=True)
    tasks = [(tx, ty) for ty in range(Y0, Y1 + 1) for tx in range(X0, X1 + 1)]
    traced, plazas = [], []
    done = 0
    with ProcessPoolExecutor(max_workers=8) as pool:
        for lines, rings in pool.map(trace_tile, tasks, chunksize=16):
            traced.extend(lines)
            plazas.extend(rings)
            done += 1
            if done % 2000 == 0:
                print("  tiles", done, "lines", len(traced), flush=True)
    print(" traced", len(traced), "plazas", len(plazas), flush=True)

    codex_tree = point_tree([e["xy"] for e in edges])
    fillers = []
    for coords, width in traced:
        if codex_tree is not None and covered_fraction(coords, codex_tree, 11) >= 0.5:
            continue
        fillers.append({
            "xy": chaikin(coords), "source": "traced", "cls": "residential",
            "width_m": float(np.clip(width, 3.0, 14.0)), "oneway": 0, "bridge": 0,
        })
    print(" traced fillers", len(fillers), flush=True)
    # Short traced spurs become service; longer ones stay residential until the through-route pass.
    for item in fillers:
        if length_of(item["xy"]) < 45:
            item["cls"] = "service"

    base_xy = [e["xy"] for e in edges] + [f["xy"] for f in fillers]
    cover = point_tree(base_xy)
    gis_fill = []
    for item in gis:
        if cover is not None and covered_fraction(item["xy"], cover, 12) >= 0.5:
            continue
        mapped = {"motorway": "primary", "trunk": "primary", "primary": "primary",
                  "secondary": "secondary", "residential": "residential"}.get(item["cls"], "service")
        gis_fill.append({"xy": item["xy"], "source": "gis", "cls": mapped, "width_m": 6.0,
                         "oneway": item["oneway"], "bridge": item["bridge"]})
    print(" gis fillers", len(gis_fill), flush=True)
    fillers.extend(gis_fill)
    cover = point_tree([e["xy"] for e in edges] + [f["xy"] for f in fillers])
    graph_fill = []
    for item in graph_lines():
        if cover is not None and covered_fraction(item["xy"], cover, 12) >= 0.5:
            continue
        graph_fill.append({"xy": chaikin(item["xy"]), "source": "graph", "cls": item["cls"],
                           "width_m": {"primary": 9, "secondary": 7, "residential": 5, "service": 3.4}.get(item["cls"], 5),
                           "oneway": 0, "bridge": 0})
    print(" graph fillers", len(graph_fill), flush=True)
    fillers.extend(graph_fill)

    print("snapping", flush=True)
    node_xy, added = assemble(node_xy, edges, fillers)
    print(" snapped in", added, "edges now", len(edges), flush=True)

    # Smooth filler and codex geometry without moving the junctions.
    for edge in edges:
        if len(edge["xy"]) >= 3:
            edge["xy"] = chaikin(edge["xy"])
            edge["length"] = length_of(edge["xy"])

    streets = [e for e in edges if e["cls"] != "motorway" and e["length"] >= 8]
    features = []
    for edge in streets:
        props = {
            "kind": edge["cls"],
            "source": edge["source"],
            "w": round(edge.get("width_m", 5) / MPP, 1),
            "oneway": edge.get("oneway", 0),
            "bridge": edge.get("bridge", 0),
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
    print("wrote roads", len(features), flush=True)

    plaza_features = []
    for ring in plazas:
        if len(ring) < 3:
            continue
        poly = Polygon(ring)
        if not poly.is_valid:
            poly = poly.buffer(0)
        if poly.is_empty or poly.geom_type != "Polygon" or poly.area < 80:
            continue
        shell = [game_to_lnglat(*p) for p in list(poly.simplify(2.0).exterior.coords)]
        if len(shell) >= 4:
            plaza_features.append({
                "type": "Feature", "properties": {"kind": "plaza"},
                "geometry": {"type": "Polygon", "coordinates": [shell]},
            })
    with open(os.path.join(OUT, "roads-surface.json"), "w") as handle:
        json.dump({"type": "FeatureCollection", "features": plaza_features}, handle, separators=(",", ":"))
    with open(os.path.join(OUT, "roads-gap.json"), "w") as handle:
        json.dump({"type": "FeatureCollection", "features": []}, handle)
    print("plazas", len(plaza_features), flush=True)

    # Routable graph: streets plus the v15 motorway centrelines.
    ids = {}
    nodes_out = []
    def nid(i, xy):
        if i not in ids:
            ids[i] = len(nodes_out)
            nodes_out.append([round(game_to_lnglat(*xy)[0], 6), round(game_to_lnglat(*xy)[1], 6)])
        return ids[i]
    # node_xy may not contain every edge endpoint if a filler created one; it should.
    graph_edges = []
    name_list = []
    name_id = {}
    cls_code = {"motorway": 1, "primary": 2, "secondary": 3, "residential": 4, "service": 5}
    for edge in streets:
        if edge.get("name") and edge["name"] not in name_id:
            name_id[edge["name"]] = len(name_list)
            name_list.append(edge["name"])
        a = nid(edge["a"], node_xy.get(edge["a"], edge["xy"][0]))
        b = nid(edge["b"], node_xy.get(edge["b"], edge["xy"][-1]))
        flags = (edge.get("oneway", 0) and 1) + (edge.get("bridge", 0) and 2)
        graph_edges.append([a, b, round(edge["length"], 1), cls_code[edge["cls"]], name_id.get(edge["name"], -1), int(flags), edge["source"][0]])
    for coords in motors:
        a_xy, b_xy = coords[0], coords[-1]
        ia, ib = "m" + str(len(nodes_out)), "m" + str(len(nodes_out) + 1)
        node_xy[ia] = a_xy
        node_xy[ib] = b_xy
        graph_edges.append([nid(ia, a_xy), nid(ib, b_xy), round(length_of(coords), 1), 1, -1, 0, "m"])
    with open(os.path.join(ROOT, "data", "roads-graph.json"), "w") as handle:
        json.dump({"names": name_list, "nodes": nodes_out, "edges": graph_edges,
                   "class": {"1": "motorway", "2": "primary", "3": "secondary", "4": "residential", "5": "service"}},
                  handle, separators=(",", ":"))
    print("graph nodes", len(nodes_out), "edges", len(graph_edges), flush=True)

    # Metrics.
    by_cls = Counter()
    km_cls = Counter()
    by_src = Counter()
    km_src = Counter()
    km_region = defaultdict(lambda: Counter())
    for edge in streets:
        by_cls[edge["cls"]] += 1
        km_cls[edge["cls"]] += edge["length"] / 1000
        by_src[edge["source"]] += 1
        km_src[edge["source"]] += edge["length"] / 1000
        mid = edge["xy"][len(edge["xy"]) // 2]
        km_region[region_of(*mid)][edge["source"]] += edge["length"] / 1000
    # Codex highway vs v15 motorway.
    far_codex = []
    far_motor = []
    if motor_tree is not None:
        for edge in edges:
            if edge["codex_type"] != 1:
                continue
            if edge.get("motor_dist") and edge["motor_dist"] > 40 and edge["length"] > 80:
                mid = edge["xy"][len(edge["xy"]) // 2]
                far_codex.append((round(edge["motor_dist"]), round(edge["length"]), [round(v, 1) for v in mid], game_to_lnglat(*mid)))
    codex_hw = point_tree([e["xy"] for e in edges if e["codex_type"] == 1])
    if codex_hw is not None:
        for coords in motors:
            pts = line_samples(coords, 25)
            if not pts:
                continue
            dist, _ = codex_hw.query(np.array(pts))
            if np.median(dist) > 30 and length_of(coords) > 80:
                mid = coords[len(coords) // 2]
                far_motor.append((round(float(np.median(dist))), round(length_of(coords)), game_to_lnglat(*mid)))
    # Dead ends and near misses.
    deg = Counter()
    for edge in streets:
        deg[edge["a"]] += 1
        deg[edge["b"]] += 1
    street_pts = []
    for edge in streets:
        street_pts.extend(line_samples(edge["xy"], 8))
    street_tree = cKDTree(np.array(street_pts)) if street_pts else None
    dead = {"cul-de-sac": 0, "edge-of-network": 0, "near-miss": 0}
    near_miss_at = []
    for edge in streets:
        for end, node in ((edge["xy"][0], edge["a"]), (edge["xy"][-1], edge["b"])):
            if deg[node] != 1:
                continue
            if street_tree is None:
                continue
            dist, _ = street_tree.query(end, k=8)
            # The nearest samples are this edge itself; look past 6 m.
            others = [d for d in np.atleast_1d(dist) if d > 6]
            nearest = min(others) if others else 999
            if nearest < 18:
                dead["near-miss"] += 1
                if len(near_miss_at) < 12:
                    near_miss_at.append(game_to_lnglat(*end))
            elif edge["length"] < 80:
                dead["cul-de-sac"] += 1
            else:
                dead["edge-of-network"] += 1
    report = {
        "class_count": dict(by_cls),
        "class_km": {k: round(v, 1) for k, v in km_cls.items()},
        "source_count": dict(by_src),
        "source_km": {k: round(v, 1) for k, v in km_src.items()},
        "region_source_km": {k: {sk: round(sv, 1) for sk, sv in v.items()} for k, v in km_region.items()},
        "codex_highway_off_motorway": far_codex[:25],
        "motorway_off_codex_highway": far_motor[:25],
        "dead_ends": dead,
        "near_miss_examples": near_miss_at,
        "plazas": len(plaza_features),
        "names": len(name_list),
    }
    with open("/tmp/streets-v16-report.json", "w") as handle:
        json.dump(report, handle, indent=2)
    print(json.dumps(report, indent=2)[:4000])


if __name__ == "__main__":
    main()
