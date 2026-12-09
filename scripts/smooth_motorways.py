#!/usr/bin/env python3
"""Smooth motorway centrelines and carriageways from the gold tile paint.

Only gold that follows the GTAVIMap freeway graph, plus the ramps that join
it, is kept. The Vice City gold depot is not a freeway and is left out.
"""

import json
import math
import os
import sys

import cv2
import numpy as np
from shapely.geometry import LineString, Polygon
from shapely.geometry.polygon import orient

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import trace_close as tc

METRES = 111320.0
CELL = 8.0 / METRES
OUT = tc.OUT


def chaikin(coords, iterations=2):
    points = coords
    for _ in range(iterations):
        nxt = [points[0]]
        for start, end in zip(points, points[1:]):
            nxt.append((0.75 * start[0] + 0.25 * end[0], 0.75 * start[1] + 0.25 * end[1]))
            nxt.append((0.25 * start[0] + 0.75 * end[0], 0.25 * start[1] + 0.75 * end[1]))
        nxt.append(points[-1])
        points = nxt
    return points


def length_m(coords):
    return sum(math.hypot(a[0] - b[0], a[1] - b[1]) for a, b in zip(coords, coords[1:])) * METRES


def build_mask():
    lng0, _ = tc.pix_to_lnglat(0, 0)
    lng1, _ = tc.pix_to_lnglat(tc.TILES_X * 256, 0)
    _, lat0 = tc.pix_to_lnglat(0, tc.TILES_Y * 256)
    _, lat1 = tc.pix_to_lnglat(0, 0)
    width = int((lng1 - lng0) / CELL) + 3
    height = int((lat1 - lat0) / CELL) + 3
    gold = np.zeros((height, width), np.uint8)
    graph = np.zeros((height, width), np.uint8)

    def paint(grid, lng, lat):
        col = int((lng - lng0) / CELL)
        row = int((lat1 - lat) / CELL)
        if 0 <= row < height and 0 <= col < width:
            grid[row, col] = 1

    print("raster", width, height, flush=True)
    for ty in range(tc.TILES_Y):
        for tx in range(tc.TILES_X):
            path = os.path.join(tc.CACHE, f"{tc.Z}_{tc.X0 + tx}_{tc.Y0 + ty}.jpg")
            image = cv2.imread(path) if os.path.exists(path) else None
            if image is None:
                continue
            hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
            hue = hsv[:, :, 0].astype(np.int16)
            sat = hsv[:, :, 1].astype(np.int16)
            val = hsv[:, :, 2].astype(np.int16)
            amber = (hue >= 18) & (hue <= 28) & (sat >= 32) & (sat <= 52) & (val >= 210) & (val <= 245)
            ys, xs = np.where(amber[::2, ::2])
            if len(xs) == 0:
                continue
            gx = (tx * 256) + xs * 2
            gy = (ty * 256) + ys * 2
            lng = (tc.X0 + gx / 256.0) / tc.N * 360.0 - 180.0
            ny = (tc.Y0 + gy / 256.0) / tc.N
            lat = np.degrees(np.arctan(np.sinh(np.pi * (1 - 2 * ny))))
            cols = ((lng - lng0) / CELL).astype(np.int32)
            rows = ((lat1 - lat) / CELL).astype(np.int32)
            ok = (rows >= 0) & (rows < height) & (cols >= 0) & (cols < width)
            gold[rows[ok], cols[ok]] = 1
        if ty % 20 == 0:
            print(" row", ty, "gold", int(gold.sum()), flush=True)

    roads = json.load(open(os.path.join(OUT, "roads.json")))
    for feature in roads["features"]:
        if feature["properties"].get("kind") != "motorway":
            continue
        coords = feature["geometry"]["coordinates"]
        pixels = []
        for lng, lat in coords:
            col = int((lng - lng0) / CELL)
            row = int((lat1 - lat) / CELL)
            pixels.append((col, row))
        if len(pixels) >= 2:
            cv2.polylines(graph, [np.array(pixels, np.int32)], False, 1, 1)
    # 50 m reaches both carriageways of a dual freeway, not a separate depot.
    radius = max(1, int(round(50 / 8)))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (radius * 2 + 1, radius * 2 + 1))
    near = cv2.dilate(graph, kernel)
    # Gold on the freeway graph, then a short walk along narrow gold for the ramps.
    # The Vice City depot does not meet the graph, so it stays out.
    dist = cv2.distanceTransform(gold, cv2.DIST_L2, 5)
    keep = ((gold > 0) & (near > 0)).astype(np.uint8)
    narrow = ((gold > 0) & (dist <= 4)).astype(np.uint8)
    kernel = np.ones((3, 3), np.uint8)
    for _ in range(50):
        grown = cv2.dilate(keep, kernel) & narrow
        if int(grown.sum()) == int(keep.sum()):
            break
        keep = grown
    print("kept cells", int(keep.sum()), "of", int(gold.sum()), flush=True)
    return keep, lng0, lat1


def to_lnglat(col, row, lng0, lat1):
    return (round(lng0 + col * CELL, 6), round(lat1 - row * CELL, 6))


def prune_spurs(skel, min_cells):
    offsets = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]
    skel = skel.copy()
    for _ in range(6):
        ys, xs = np.where(skel > 0)
        points = set(zip(ys.tolist(), xs.tolist()))
        if not points:
            break
        degree = {p: sum((p[0] + dy, p[1] + dx) in points for dy, dx in offsets) for p in points}
        drop = set()
        for start, deg in degree.items():
            if deg != 1 or start in drop:
                continue
            chain = [start]
            prev, cur = None, start
            while True:
                nbrs = [(cur[0] + dy, cur[1] + dx) for dy, dx in offsets]
                nbrs = [p for p in nbrs if p in points and p != prev and p not in drop]
                if not nbrs:
                    break
                nxt = nbrs[0]
                chain.append(nxt)
                if degree.get(nxt, 0) != 2 or len(chain) > min_cells:
                    break
                prev, cur = cur, nxt
            if len(chain) <= min_cells and degree.get(chain[-1], 0) != 1:
                drop.update(chain[:-1])
            elif len(chain) <= min_cells and degree.get(chain[0], 0) == 1 and degree.get(chain[-1], 0) == 1:
                drop.update(chain)
        if not drop:
            break
        for row, col in drop:
            skel[row, col] = 0
    return skel


def skeleton_lines(mask, lng0, lat1):
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    lines = []
    for index in range(1, count):
        x, y, w, h, area = [int(v) for v in stats[index]]
        if area < 12:
            continue
        x0, y0 = max(0, x - 2), max(0, y - 2)
        x1, y1 = min(mask.shape[1], x + w + 2), min(mask.shape[0], y + h + 2)
        sub = (labels[y0:y1, x0:x1] == index).astype(np.uint8)
        skel = prune_spurs(tc.zhang_suen(sub), min_cells=10)
        for chain in tc.trace_chains(skel * 255, min_len=4):
            coords = []
            for row, col in chain:
                point = to_lnglat(x0 + col, y0 + row, lng0, lat1)
                if not coords or coords[-1] != point:
                    coords.append(point)
            if len(coords) >= 2 and length_m(coords) >= 40:
                lines.append(coords)
    return lines


def bearing(a, b):
    return math.atan2(b[0] - a[0], b[1] - a[1])


def angle_delta(a, b):
    delta = abs(a - b) % (2 * math.pi)
    return min(delta, 2 * math.pi - delta)


def link_gaps(lines, gap_m=110):
    gap = gap_m / METRES
    changed = True
    guard = 0
    while changed and guard < 8:
        changed = False
        guard += 1
        ends = []
        for index, line in enumerate(lines):
            if len(line) < 2:
                continue
            ends.append((line[0], bearing(line[1], line[0]), index, 0))
            ends.append((line[-1], bearing(line[-2], line[-1]), index, 1))
        cell = gap * 1.2
        buckets = {}
        for item in ends:
            buckets.setdefault((int(item[0][0] / cell), int(item[0][1] / cell)), []).append(item)
        used = set()
        joins = []
        for pos, direction, index, which in ends:
            if index in used:
                continue
            cx, cy = int(pos[0] / cell), int(pos[1] / cell)
            best = None
            for ix in range(cx - 1, cx + 2):
                for iy in range(cy - 1, cy + 2):
                    for other_pos, other_dir, other, other_which in buckets.get((ix, iy), ()):
                        if other == index or other in used:
                            continue
                        dist = math.hypot(other_pos[0] - pos[0], other_pos[1] - pos[1])
                        if dist < 12 / METRES or dist > gap:
                            continue
                        if angle_delta(direction, bearing(pos, other_pos)) > math.radians(24):
                            continue
                        if angle_delta(other_dir, bearing(other_pos, pos)) > math.radians(24):
                            continue
                        if best is None or dist < best[0]:
                            best = (dist, other, other_which)
            if best is None:
                continue
            joins.append((index, which, best[1], best[2]))
            used.add(index)
            used.add(best[1])
        if not joins:
            break
        drop = set()
        for left, left_end, right, right_end in joins:
            first = list(lines[left])
            second = list(lines[right])
            if left_end == 0:
                first.reverse()
            if right_end == 1:
                second.reverse()
            lines.append(first + second)
            drop.add(left)
            drop.add(right)
            changed = True
        lines = [line for index, line in enumerate(lines) if index not in drop]
    print("gap links done, lines", len(lines), flush=True)
    return lines


def merge_chains(lines):
    """Join pieces that share an endpoint so a carriageway is one line, not beads."""
    adj = {}
    edge = {}
    for coords in lines:
        start, end = tuple(coords[0]), tuple(coords[-1])
        adj.setdefault(start, []).append(end)
        adj.setdefault(end, []).append(start)
        edge[(start, end)] = coords
        edge[(end, start)] = list(reversed(coords))
    used = set()

    def undirected(a, b):
        return (a, b) if a <= b else (b, a)

    def consume(start, nxt):
        chain = list(edge[(start, nxt)])
        used.add(undirected(start, nxt))
        prev, cur = start, nxt
        while len(adj.get(cur, [])) == 2:
            nbrs = [n for n in adj[cur] if n != prev and undirected(cur, n) not in used]
            if not nbrs:
                break
            nxt = nbrs[0]
            chain.extend(edge[(cur, nxt)][1:])
            used.add(undirected(cur, nxt))
            prev, cur = cur, nxt
        return chain

    out = []
    for node, nbrs in list(adj.items()):
        if len(nbrs) == 2:
            continue
        for nxt in nbrs:
            if undirected(node, nxt) not in used:
                out.append(consume(node, nxt))
    for node, nbrs in list(adj.items()):
        for nxt in nbrs:
            if undirected(node, nxt) not in used:
                out.append(consume(node, nxt))
    return out


def smooth_lines(lines):
    out = []
    for coords in lines:
        if len(coords) < 2 or length_m(coords) < 50:
            continue
        curved = chaikin(coords, 2)
        simplified = LineString(curved).simplify(18 / METRES, preserve_topology=False)
        points = [(round(x, 6), round(y, 6)) for x, y in simplified.coords]
        if len(points) >= 2:
            out.append(points)
    return out


def polygons_from(mask, lng0, lat1):
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    features = []
    for contour in contours:
        if cv2.contourArea(contour) < 12:
            continue
        approx = cv2.approxPolyDP(contour, 1.6, True)
        if len(approx) < 3:
            continue
        ring = [to_lnglat(int(col), int(row), lng0, lat1) for col, row in approx.reshape(-1, 2)]
        if ring[0] != ring[-1]:
            ring.append(ring[0])
        if len(ring) < 4:
            continue
        poly = Polygon(ring)
        if not poly.is_valid:
            poly = poly.buffer(0)
        if poly.is_empty:
            continue
        # Half a zoom-16 pixel, so the outer gold pixel is inside the shape.
        poly = poly.buffer(1.2 / METRES).simplify(6 / METRES, preserve_topology=True)
        parts = [poly] if poly.geom_type == "Polygon" else list(getattr(poly, "geoms", []))
        for part in parts:
            if part.geom_type != "Polygon" or part.area < (tc.DEG * 3) ** 2:
                continue
            part = orient(part, sign=1.0)
            shell = [(round(x, 6), round(y, 6)) for x, y in part.exterior.coords]
            if shell[0] != shell[-1]:
                shell.append(shell[0])
            features.append({
                "type": "Feature",
                "properties": {"kind": "motorway"},
                "geometry": {"type": "Polygon", "coordinates": [shell]},
            })
    return features


def main():
    mask, lng0, lat1 = build_mask()
    lines = smooth_lines(merge_chains(link_gaps(skeleton_lines(mask, lng0, lat1))))
    fills = polygons_from(mask, lng0, lat1)
    for name, features in (("motorways.json", [{
        "type": "Feature",
        "properties": {"kind": "motorway"},
        "geometry": {"type": "LineString", "coordinates": line},
    } for line in lines]), ("motorways-fill.json", fills)):
        path = os.path.join(OUT, name)
        with open(path, "w") as handle:
            json.dump({"type": "FeatureCollection", "features": features}, handle, separators=(",", ":"))
        print(name, len(features), os.path.getsize(path), flush=True)


if __name__ == "__main__":
    main()
