#!/usr/bin/env python3
"""v18 streets: trace overlapping mosaics, then node the graph at 2–3 m.

Tile-by-tile skeletons stopped about a tile-edge short of every boundary, so
the network fell into thousands of pieces. Each mosaic here is 8 by 8 z16
tiles and overlaps its neighbours by 2 tiles. The mask and the skeleton are
built on the whole mosaic; only the inner core is kept, so a street that
crosses a tile edge is one line.

Downtown streets are the pale carriageway tucked against a real building.
Openings wider than about 35 m (plazas, yards, the gold interchange) are
removed, including their rims, in every region. Codex attributes are copied
where a Codex edge lies on that mask. Codex geometry that only crosses a
plaza is not drawn.
"""

import json
import math
import os
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor

import cv2
import numpy as np
from scipy.spatial import cKDTree
from shapely.geometry import LineString, box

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
MASK_PATH = "/tmp/street-mask-v18.dat"
WIN, STEP, MARGIN = 8, 6, 1

REGIONS = [
    ("vice", -2000, 1100, -1700, 900),
    ("keys", -8000, 2500, -8200, -5000),
    ("west", -8200, -4800, -2500, 4500),
    ("east", 0, 2200, -3600, -700),
    ("suburb", -4300, -1600, 0, 2800),
]

MASK_NOTE = (
    "Streets are traced on 8×8 z16 mosaics with a 2-tile overlap, keeping only "
    "the inner core. In dense blocks (a real building within about 75 m) a street "
    "is pale paint (S<44, V>172), about 1.4–16 m wide, within 12 m of a building "
    "(a crossroads stays, open plaza paint does not), and "
    "outside any paved opening wider than about 34 m. Elsewhere "
    "the street is the v17 pale carriageway (S<42, V>176, about 1.6–22 m wide). "
    "Water, vegetation, sand and motorway gold are excluded, and the wide-opening "
    "mask is applied in every region so plaza rims are not traced."
)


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


def samples(coords, step):
    out = [coords[0]]
    for a, b in zip(coords, coords[1:]):
        dist = math.hypot(b[0] - a[0], b[1] - a[1])
        n = max(1, int(dist / step))
        for t in range(1, n + 1):
            out.append((a[0] + (b[0] - a[0]) * t / n, a[1] + (b[1] - a[1]) * t / n))
    return out


def origins(a0, a1):
    found = []
    origin = a0
    while True:
        found.append(origin)
        if origin + WIN - 1 >= a1:
            break
        origin += STEP
    return found


def keep_span(origin, a0, a1):
    mosaic_end = min(origin + WIN, a1 + 1)
    keep0 = a0 if origin <= a0 else origin + MARGIN
    keep1 = (a1 + 1) if mosaic_end >= a1 + 1 else origin + WIN - MARGIN
    return keep0, keep1


def street_mask(image):
    """Return the street band and a per-pixel full width in metres."""
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    hue = hsv[:, :, 0].astype(np.int16)
    sat = hsv[:, :, 1].astype(np.int16)
    val = hsv[:, :, 2].astype(np.int16)
    water = (hue > 85) & (hue < 115) & (sat > 80) & (val > 70)
    green = (hue > 45) & (hue < 95) & (sat > 40) & ~water
    gold = (hue >= 16) & (hue <= 32) & (sat >= 26) & (sat <= 80) & (val >= 185)
    sand = (hue >= 14) & (hue <= 42) & (sat > 18) & (val > 140) & ~gold
    rail = (hue < 36) & (sat > 32) & (sat < 110) & (val > 175) & ~gold & ~water & ~sand
    barrier = water | green | sand
    building = (
        (hue > 95) & (hue < 130) & (sat > 32) & (sat < 90) & (val > 110) & (val < 186)
        & ~water & ~green & ~gold
    ).astype(np.uint8)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
    building = cv2.morphologyEx(cv2.morphologyEx(building, cv2.MORPH_CLOSE, kernel), cv2.MORPH_OPEN, kernel)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(building, 8)
    keep = np.zeros_like(building)
    for index in range(1, count):
        _x, _y, width, height, area = stats[index]
        if area < 80:
            continue
        short = max(8, min(width, height))
        if max(width, height) > 6 * short and area < max(width, height) * 12:
            continue
        keep[labels == index] = 1
    building = keep
    open_ground = ((building == 0) & ~barrier).astype(np.uint8)
    open_dist = cv2.distanceTransform(open_ground, cv2.DIST_L2, 5)
    building_dist = cv2.distanceTransform((building == 0).astype(np.uint8), cv2.DIST_L2, 5)
    wide = (open_dist > 34.0 / (MPP * 2)).astype(np.uint8)
    radius = int(round(20.0 / MPP))
    wide_near = cv2.dilate(wide, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (radius * 2 + 1, radius * 2 + 1)))
    pale = ((sat < 44) & (val > 172) & ~barrier & ~gold & ~rail).astype(np.uint8)
    pale = cv2.morphologyEx(pale, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
    pale_dist = cv2.distanceTransform(pale, cv2.DIST_L2, 5)
    pale_band = (pale_dist >= 1.4 / (MPP * 2)) & (pale_dist <= 16.0 / (MPP * 2))
    # A crossroads centre is about 12–16 m from the nearest building. Plaza paint
    # in the open is much further (around 30 m or more). Keep the junction, drop the plaza.
    urban_street = (pale_band & (building_dist <= (12.0 / MPP)) & (wide_near == 0) & ~gold).astype(np.uint8)
    # Seal gaps of a few metres where the paint flickers at a junction.
    urban_street = cv2.morphologyEx(
        urban_street, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))
    )
    density = cv2.blur(building.astype(np.float32), (201, 201))
    urban = density > 0.04
    rural = ((sat < 42) & (val > 176) & ~barrier & ~gold & ~rail).astype(np.uint8)
    rural = cv2.morphologyEx(rural, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
    rural_dist = cv2.distanceTransform(rural, cv2.DIST_L2, 5)
    rural_wide = (rural_dist > 22.0 / (MPP * 2)).astype(np.uint8)
    rural_radius = int(round(14.0 / MPP))
    rural_wide = cv2.dilate(
        rural_wide, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (rural_radius * 2 + 1, rural_radius * 2 + 1))
    )
    rural_band = (
        (rural_dist >= 1.6 / (MPP * 2)) & (rural_dist <= 22.0 / (MPP * 2)) & (rural_wide == 0) & (wide_near == 0)
    ).astype(np.uint8)
    mask = np.where(urban, urban_street, rural_band).astype(np.uint8)
    width = np.where(urban, pale_dist, rural_dist).astype(np.float32) * (MPP * 2)
    return mask, width


def lines_of(geom):
    if geom.is_empty:
        return []
    kind = geom.geom_type
    if kind == "LineString":
        coords = [(float(x), float(y)) for x, y in geom.coords]
        return [coords] if len(coords) >= 2 else []
    if kind == "MultiLineString":
        out = []
        for part in geom.geoms:
            out.extend(lines_of(part))
        return out
    if kind == "GeometryCollection":
        out = []
        for part in geom.geoms:
            out.extend(lines_of(part))
        return out
    return []


def trace_mosaic(task):
    tx0, ty0 = task
    tiles_x = min(WIN, X1 - tx0 + 1)
    tiles_y = min(WIN, Y1 - ty0 + 1)
    image = np.zeros((tiles_y * 256, tiles_x * 256, 3), np.uint8)
    present = False
    for dy in range(tiles_y):
        for dx in range(tiles_x):
            path = os.path.join(CACHE, f"16_{tx0 + dx}_{ty0 + dy}.jpg")
            tile = cv2.imread(path) if os.path.exists(path) else None
            if tile is None:
                continue
            present = True
            image[dy * 256:(dy + 1) * 256, dx * 256:(dx + 1) * 256] = tile
    if not present:
        return []
    mask, width = street_mask(image)
    if int(mask.sum()) < 80:
        return []
    kx0, kx1 = keep_span(tx0, X0, X1)
    ky0, ky1 = keep_span(ty0, Y0, Y1)
    px0 = (kx0 - tx0) * 256
    px1 = (kx1 - tx0) * 256
    py0 = (ky0 - ty0) * 256
    py1 = (ky1 - ty0) * 256
    core = np.zeros_like(mask)
    core[py0:py1, px0:px1] = mask[py0:py1, px0:px1]
    # Record the kept band for the recall check. Writes are idempotent (only set 1).
    store = np.memmap(MASK_PATH, dtype=np.uint8, mode="r+", shape=(GH, GW))
    ys, xs = np.where(core[::4, ::4])
    if len(xs):
        gx, gy = px_to_game(tx0, ty0, xs * 4, ys * 4)
        cc = ((np.asarray(gx) - XMIN) / CELL).astype(np.int32)
        rr = ((np.asarray(gy) - YMIN) / CELL).astype(np.int32)
        ok = (rr >= 0) & (rr < GH) & (cc >= 0) & (cc < GW)
        store[rr[ok], cc[ok]] = 1
        store.flush()
    del store
    # Skeletonise the whole mosaic. Clipping to the core happens afterwards, so the
    # centreline is not pulled short by the ownership cut (that was the tile-seam bug).
    from skimage.morphology import skeletonize
    import sknw
    try:
        graph = sknw.build_sknw(skeletonize(mask.astype(bool)).astype(np.uint8), multi=False)
    except Exception:
        return []
    changed = True
    min_px = 8.0 / MPP
    while changed:
        changed = False
        for u, v, data in list(graph.edges(data=True)):
            if graph.has_edge(u, v) and data.get("weight", 0) < min_px and (graph.degree(u) == 1 or graph.degree(v) == 1):
                graph.remove_edge(u, v)
                changed = True
        graph.remove_nodes_from([node for node in list(graph.nodes) if graph.degree(node) == 0])
    x_min, y_max = px_to_game(tx0, ty0, px0, py0)
    x_max, y_min = px_to_game(tx0, ty0, px1, py1)
    owned = box(min(x_min, x_max), min(y_min, y_max), max(x_min, x_max), max(y_min, y_max))
    lines = []
    for _u, _v, data in graph.edges(data=True):
        pts = data["pts"]
        if len(pts) < 2:
            continue
        coords = []
        widths = []
        step = max(1, len(pts) // 40)
        picked = list(pts[::step]) + [pts[-1]]
        for row, col in picked:
            r, c = int(row), int(col)
            coords.append(px_to_game(tx0, ty0, float(c), float(r)))
            if 0 <= r < width.shape[0] and 0 <= c < width.shape[1]:
                widths.append(float(width[r, c]))
        if len(coords) < 2:
            continue
        for part in lines_of(LineString(coords).intersection(owned)):
            if length_of(part) < 8:
                continue
            lines.append((part, float(np.median(widths)) if widths else 6.0))
    return lines


def load_codex():
    data = json.load(open(os.environ.get("CODEX", "/tmp/gtacodex/roads.json")))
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
        if len(cleaned) < 2:
            continue
        name = names[name_i] if isinstance(name_i, int) and 0 <= name_i < len(names) else ""
        edges.append({"xy": cleaned, "type": int(kind), "name": name or ""})
    return edges


def motor_tree():
    pts = []
    for feature in json.load(open(os.path.join(OUT, "motorways.json")))["features"]:
        xy = [lnglat_to_game(*point) for point in feature["geometry"]["coordinates"]]
        if len(xy) >= 2:
            pts.extend(samples(xy, 12))
    return cKDTree(np.array(pts)) if pts else None


def on_mask(point, mask, rad=1):
    c = int((point[0] - XMIN) / CELL)
    r = int((point[1] - YMIN) / CELL)
    if not (0 <= r < GH and 0 <= c < GW):
        return False
    r0, r1 = max(0, r - rad), min(GH, r + rad + 1)
    c0, c1 = max(0, c - rad), min(GW, c + rad + 1)
    return bool(mask[r0:r1, c0:c1].any())


def region_of(x, y):
    for name, x0, x1, y0, y1 in REGIONS:
        if x0 <= x <= x1 and y0 <= y <= y1:
            return name
    return "other"


def merge_endpoints(lines, tol=2.6):
    """Move endpoints that meet onto one coordinate, without chaining a street into one blob."""
    ends = []
    for index, coords in enumerate(lines):
        ends.append((coords[0], index, 0))
        ends.append((coords[-1], index, 1))
    if len(ends) < 2:
        return 0
    arr = np.array([item[0] for item in ends], float)
    tree = cKDTree(arr)
    pairs = list(tree.query_pairs(tol))
    pairs.sort(key=lambda pair: float(np.linalg.norm(arr[pair[0]] - arr[pair[1]])))
    cluster_of = list(range(len(ends)))
    members = {i: [i] for i in range(len(ends))}

    def find(i):
        while cluster_of[i] != i:
            cluster_of[i] = cluster_of[cluster_of[i]]
            i = cluster_of[i]
        return i

    merged = 0
    for a, b in pairs:
        ca, cb = find(a), find(b)
        if ca == cb:
            continue
        group = members[ca] + members[cb]
        pts = arr[group]
        mean = pts.mean(axis=0)
        if np.max(np.linalg.norm(pts - mean, axis=1)) > 2.2:
            continue
        point = (round(float(mean[0]), 2), round(float(mean[1]), 2))
        for i in group:
            _point, line_i, which = ends[i]
            if which == 0:
                lines[line_i][0] = point
            else:
                lines[line_i][-1] = point
            arr[i] = point
        for i in members[cb]:
            cluster_of[i] = ca
        members[ca] = group
        del members[cb]
        merged += 1
    return merged


def split_at_junctions(lines, tol=2.4):
    """Split a line where another line's end meets its interior."""
    if not lines:
        return lines
    samples_xy = []
    sample_line = []
    sample_t = []
    for index, coords in enumerate(lines):
        dist_along = 0.0
        samples_xy.append(coords[0])
        sample_line.append(index)
        sample_t.append(0.0)
        for a, b in zip(coords, coords[1:]):
            dist = math.hypot(b[0] - a[0], b[1] - a[1])
            n = max(1, int(dist / 2.0))
            for step in range(1, n + 1):
                samples_xy.append((a[0] + (b[0] - a[0]) * step / n, a[1] + (b[1] - a[1]) * step / n))
                sample_line.append(index)
                sample_t.append(dist_along + dist * step / n)
            dist_along += dist
    tree = cKDTree(np.array(samples_xy))
    cuts = defaultdict(set)
    for index, coords in enumerate(lines):
        total = length_of(coords)
        for end in (coords[0], coords[-1]):
            dist, idxs = tree.query(end, k=8, distance_upper_bound=tol)
            for d, j in zip(np.atleast_1d(dist), np.atleast_1d(idxs)):
                j = int(j)
                if not np.isfinite(d) or sample_line[j] == index:
                    continue
                along = sample_t[j]
                other = length_of(lines[sample_line[j]])
                if 3.0 < along < other - 3.0:
                    cuts[sample_line[j]].add(round(along, 2))
    if not cuts:
        return lines
    rebuilt = []
    for index, coords in enumerate(lines):
        if index not in cuts:
            rebuilt.append(coords)
            continue
        targets = sorted(cuts[index])
        cursor = 0.0
        piece = [coords[0]]
        for a, b in zip(coords, coords[1:]):
            dist = math.hypot(b[0] - a[0], b[1] - a[1])
            while targets and cursor + dist >= targets[0] - 0.01:
                along = targets.pop(0)
                if along <= cursor + 0.05:
                    continue
                t = (along - cursor) / dist if dist else 0
                point = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
                piece.append(point)
                if length_of(piece) >= 4:
                    rebuilt.append(piece)
                piece = [point]
            piece.append(b)
            cursor += dist
        if length_of(piece) >= 4:
            rebuilt.append(piece)
    return rebuilt


def main():
    # Ownership of every tile is exactly one core. A gap here would drop streets.
    owned = {}
    for origin in origins(X0, X1):
        a, b = keep_span(origin, X0, X1)
        for tx in range(a, b):
            if tx in owned:
                raise SystemExit(f"x overlap {tx}")
            owned[tx] = origin
    if set(owned) != set(range(X0, X1 + 1)):
        raise SystemExit("x tiles not covered")
    mask = np.memmap(MASK_PATH, dtype=np.uint8, mode="w+", shape=(GH, GW))
    mask[:] = 0
    mask.flush()
    del mask
    tasks = [(tx, ty) for ty in origins(Y0, Y1) for tx in origins(X0, X1)]
    only = os.environ.get("MOSAICS")
    if only:
        tasks = [tuple(int(v) for v in pair.split(",")) for pair in only.split(";")]
    print("mosaics", len(tasks), flush=True)
    traced = []
    done = 0
    with ProcessPoolExecutor(max_workers=6) as pool:
        for lines in pool.map(trace_mosaic, tasks, chunksize=2):
            traced.extend(lines)
            done += 1
            if done % 40 == 0:
                print("  ", done, "lines", len(traced), flush=True)
    print("traced", len(traced), flush=True)
    lines = [coords for coords, _width in traced]
    widths = [width for _coords, width in traced]
    joined = merge_endpoints(lines, 2.6)
    print("endpoint merges", joined, flush=True)
    lines = split_at_junctions(lines, 2.4)
    # The split drops the width array alignment; recover a width per new piece
    # from the nearest original piece.
    if len(lines) != len(widths):
        mids = np.array([coords[len(coords) // 2] for coords, _width in traced], float)
        tree = cKDTree(mids) if len(mids) else None
        new_w = []
        for coords in lines:
            if tree is None:
                new_w.append(6.0)
                continue
            _d, idx = tree.query(coords[len(coords) // 2])
            new_w.append(widths[int(idx)] if int(idx) < len(widths) else 6.0)
        widths = new_w
    joined += merge_endpoints(lines, 2.6)
    print("after split", len(lines), "merges", joined, flush=True)

    mask = np.memmap(MASK_PATH, dtype=np.uint8, mode="r", shape=(GH, GW))
    codex = load_codex()
    codex_pts, codex_own = [], []
    for index, edge in enumerate(codex):
        for point in samples(edge["xy"], 6):
            codex_pts.append(point)
            codex_own.append(index)
    codex_tree = cKDTree(np.array(codex_pts))
    motors = motor_tree()

    edges = []
    for coords, width in zip(lines, widths):
        pts = samples(coords, 8)
        dist, idx = codex_tree.query(np.array(pts))
        near = dist <= 8
        source, name, ctype = "traced", "", -1
        if np.mean(near) >= 0.45:
            votes = Counter(int(codex_own[i]) for i, ok in enumerate(near) if ok)
            chosen = votes.most_common(1)[0][0]
            source, name, ctype = "codex", codex[chosen]["name"], codex[chosen]["type"]
        if motors is not None and ctype == 1:
            motor_d, _ = motors.query(np.array(pts))
            if np.median(motor_d) < 22:
                continue
        edges.append({
            "xy": coords, "w": width, "source": source, "name": name,
            "codex_type": ctype, "length": length_of(coords),
        })
    print("attributed", len(edges), flush=True)

    # Codex highways that sit off the painted motorway stay main roads when the
    # street mask agrees. A type-1 line across a plaza does not.
    covered = []
    for edge in edges:
        covered.extend(samples(edge["xy"], 8))
    covered_tree = cKDTree(np.array(covered)) if covered else None
    off_motorway = []
    for edge in codex:
        if edge["type"] != 1:
            continue
        pts = samples(edge["xy"], 12)
        if motors is not None:
            motor_d, _ = motors.query(np.array(pts))
            if np.median(motor_d) < 28:
                continue
        if covered_tree is not None:
            near_d, _ = covered_tree.query(np.array(pts))
            if np.mean(near_d <= 10) > 0.5:
                mid = pts[len(pts) // 2]
                off_motorway.append({
                    "lnglat": game_to_lnglat(*mid),
                    "km": round(length_of(edge["xy"]) / 1000, 2),
                    "name": edge["name"],
                    "already_traced": True,
                })
                continue
        if np.mean([on_mask(point, mask, 1) for point in pts[::2]]) < 0.35:
            mid = pts[len(pts) // 2]
            off_motorway.append({
                "lnglat": game_to_lnglat(*mid),
                "km": round(length_of(edge["xy"]) / 1000, 2),
                "name": edge["name"],
                "already_traced": False,
                "dropped": "no street paint",
            })
            continue
        edges.append({
            "xy": edge["xy"], "w": 10.0, "source": "codex", "name": edge["name"],
            "codex_type": 1, "length": length_of(edge["xy"]),
        })
        mid = pts[len(pts) // 2]
        off_motorway.append({
            "lnglat": game_to_lnglat(*mid),
            "km": round(length_of(edge["xy"]) / 1000, 2),
            "name": edge["name"],
            "already_traced": False,
        })
    print("with off-motorway type 1", len(edges), flush=True)

    # One more snap so the added highways share nodes with the traced core.
    merge_endpoints([edge["xy"] for edge in edges], 2.6)

    # Drop isolated scraps under 30 m. A short piece that meets a longer road stays.
    parent = list(range(len(edges)))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    end_refs = []
    for index, edge in enumerate(edges):
        end_refs.append((edge["xy"][0], index))
        end_refs.append((edge["xy"][-1], index))
    if end_refs:
        end_tree = cKDTree(np.array([item[0] for item in end_refs]))
        for a, b in end_tree.query_pairs(0.5):
            ia, ib = end_refs[a][1], end_refs[b][1]
            ra, rb = find(ia), find(ib)
            if ra != rb:
                parent[rb] = ra
    groups = defaultdict(list)
    for index in range(len(edges)):
        groups[find(index)].append(index)
    drop = set()
    for members in groups.values():
        total = sum(edges[i]["length"] for i in members)
        if total < 30 and len(members) <= 2:
            drop.update(members)
    edges = [edge for index, edge in enumerate(edges) if index not in drop]
    print("after scraps", len(edges), flush=True)

    # Degree at the shared coordinates, then class from width and connectivity.
    deg_pts = []
    for edge in edges:
        deg_pts.append(edge["xy"][0])
        deg_pts.append(edge["xy"][-1])
    degree = Counter()
    if deg_pts:
        deg_tree = cKDTree(np.array(deg_pts))
        deg_parent = list(range(len(deg_pts)))

        def dfind(a):
            while deg_parent[a] != a:
                deg_parent[a] = deg_parent[deg_parent[a]]
                a = deg_parent[a]
            return a

        for a, b in deg_tree.query_pairs(0.4):
            ra, rb = dfind(a), dfind(b)
            if ra != rb:
                deg_parent[rb] = ra
        for i in range(len(deg_pts)):
            degree[dfind(i)] += 1
        end_deg = [(degree[dfind(i)], degree[dfind(i + 1)]) for i in range(0, len(deg_pts), 2)]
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

    for edge in edges:
        coords = edge["xy"]
        if len(coords) >= 3:
            nxt = [coords[0]]
            for a, b in zip(coords, coords[1:]):
                nxt.append((0.75 * a[0] + 0.25 * b[0], 0.75 * a[1] + 0.25 * b[1]))
                nxt.append((0.25 * a[0] + 0.75 * b[0], 0.25 * a[1] + 0.75 * b[1]))
            nxt.append(coords[-1])
            line = LineString(nxt)
            simple = list(line.simplify(1.4).coords) if line.length > 3 else [coords[0], coords[-1]]
            simple[0], simple[-1] = coords[0], coords[-1]
            edge["xy"] = [(round(p[0], 2), round(p[1], 2)) for p in simple]
        edge["length"] = length_of(edge["xy"])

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
            "geometry": {"type": "LineString", "coordinates": [list(game_to_lnglat(*p)) for p in edge["xy"]]},
        })
    with open(os.path.join(OUT, "roads.json"), "w") as handle:
        json.dump({"type": "FeatureCollection", "features": features}, handle, separators=(",", ":"))

    nodes, ids, graph_edges, name_list, name_at = [], {}, [], [], {}

    def nid(pt):
        key = (round(pt[0], 2), round(pt[1], 2))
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
    motor_ids = []
    for feature in json.load(open(os.path.join(OUT, "motorways.json")))["features"]:
        xy = [lnglat_to_game(*p) for p in feature["geometry"]["coordinates"]]
        if len(xy) < 2:
            continue
        a, b = nid(xy[0]), nid(xy[-1])
        graph_edges.append([a, b, round(length_of(xy), 1), 1, -1, 0, "m"])
        motor_ids.append((a, b, xy))

    # Street components from shared coordinates.
    parent = list(range(len(nodes)))

    def nfind(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    seen = set()
    degree = Counter()
    for edge in graph_edges:
        if edge[6] == "m":
            continue
        ra, rb = nfind(edge[0]), nfind(edge[1])
        if ra != rb:
            parent[rb] = ra
        seen.add(edge[0])
        seen.add(edge[1])
        degree[edge[0]] += 1
        degree[edge[1]] += 1
    comp = Counter(nfind(i) for i in seen)
    sizes = sorted(comp.values(), reverse=True)
    largest = sizes[0] if sizes else 0
    street_n = len(seen)

    # Dead ends: a degree-1 node whose paint stops is a real cul-de-sac.
    # One whose paint continues is a break.
    broken = 0
    genuine = 0
    broken_at = []
    for edge in edges:
        for end, other, deg in (
            (edge["xy"][0], edge["xy"][1] if len(edge["xy"]) > 1 else edge["xy"][0], edge["d0"]),
            (edge["xy"][-1], edge["xy"][-2] if len(edge["xy"]) > 1 else edge["xy"][-1], edge["d1"]),
        ):
            if deg != 1:
                continue
            vx, vy = end[0] - other[0], end[1] - other[1]
            norm = math.hypot(vx, vy) or 1
            vx, vy = vx / norm, vy / norm
            hits = 0
            for dist in (8, 14, 20):
                point = (end[0] + vx * dist, end[1] + vy * dist)
                hits += on_mask(point, mask, 1)
            if hits >= 2:
                broken += 1
                if len(broken_at) < 12:
                    broken_at.append(list(game_to_lnglat(*end)))
            else:
                genuine += 1

    # Precision / recall at 5 m against the same mask, per region.
    scores = {}
    line_pts = []
    line_reg = []
    for edge in edges:
        for point in samples(edge["xy"], 6):
            line_pts.append(point)
            line_reg.append(region_of(*point))
    line_tree = cKDTree(np.array(line_pts)) if line_pts else None
    for name, x0, x1, y0, y1 in REGIONS:
        c0 = max(0, int((x0 - XMIN) / CELL))
        c1 = min(GW, int((x1 - XMIN) / CELL))
        r0 = max(0, int((y0 - YMIN) / CELL))
        r1 = min(GH, int((y1 - YMIN) / CELL))
        sub = np.array(mask[r0:r1, c0:c1])
        ys, xs = np.where(sub[::3, ::3])
        if len(xs) < 30 or line_tree is None:
            scores[name] = {"precision_5m": None, "recall_5m": None, "mask_cells": int(sub.sum())}
            continue
        world = np.column_stack((XMIN + (c0 + xs * 3) * CELL, YMIN + (r0 + ys * 3) * CELL))
        dist, _ = line_tree.query(world)
        recall = float(np.mean(dist <= 5))
        region_pts = [p for p, reg in zip(line_pts, line_reg) if reg == name]
        if not region_pts:
            precision = None
        else:
            hit = sum(1 for point in region_pts[::2] if on_mask(point, mask, 2))
            precision = hit / max(1, len(region_pts[::2]))
        scores[name] = {
            "precision_5m": round(precision, 3) if precision is not None else None,
            "recall_5m": round(recall, 3),
            "mask_cells": int(sub.sum()),
        }
        print("score", name, scores[name], flush=True)

    km = Counter()
    cnt = Counter()
    src = Counter()
    for edge in edges:
        km[edge["cls"]] += edge["length"] / 1000
        cnt[edge["cls"]] += 1
        src[edge["source"]] += edge["length"] / 1000
    report = {
        "mask": MASK_NOTE,
        "nodes": street_n,
        "components": len(comp),
        "largest": largest,
        "largest_fraction": round(largest / street_n, 4) if street_n else 0,
        "component_sizes_top": sizes[:8],
        "dead_ends_genuine": genuine,
        "dead_ends_paint_continues": broken,
        "broken_examples": broken_at,
        "class_count": dict(cnt),
        "class_km": {k: round(v, 1) for k, v in km.items()},
        "source_km": {k: round(v, 1) for k, v in src.items()},
        "scores": scores,
        "codex_type1_off_motorway": off_motorway,
    }
    print(json.dumps({k: report[k] for k in (
        "nodes", "components", "largest_fraction", "dead_ends_genuine",
        "dead_ends_paint_continues", "class_km", "source_km",
    )}, indent=2))
    with open("/tmp/streets-v18-report.json", "w") as handle:
        json.dump(report, handle, indent=2)
    with open(os.path.join(ROOT, "data", "roads-graph.json"), "w") as handle:
        json.dump({
            "names": name_list, "nodes": nodes, "edges": graph_edges,
            "class": {"1": "motorway", "2": "primary", "3": "secondary", "4": "residential", "5": "service"},
        }, handle, separators=(",", ":"))
    print("wrote", len(features), flush=True)


if __name__ == "__main__":
    main()
