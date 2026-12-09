#!/usr/bin/env python3
"""Motorways from the amber fill on the zoom-16 day tiles.

The freeway paint is a narrow gold: about RGB (233, 223, 194), HSV 23/42/233.
Each carriageway stays separate. The road graph is used only to bridge a gap
where a graph edge continues through an occlusion.
"""

import json
import math
import os
import sys

import cv2
import numpy as np
from shapely.geometry import LineString, Polygon
from shapely.geometry.polygon import orient
from shapely.ops import unary_union
from shapely.strtree import STRtree
from shapely.validation import make_valid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import trace_close as tc

OUT = tc.OUT
METRES = 111320.0
# Carriageways are separated by about 4–10 px. A 2 px close fills lane marks
# inside one carriageway and does not join the pair.


def amber_mask(image):
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    hue = hsv[:, :, 0].astype(np.int16)
    sat = hsv[:, :, 1].astype(np.int16)
    val = hsv[:, :, 2].astype(np.int16)
    # Strict gold fill only. A one-pixel halo around it drops the overlap below 95%.
    mask = ((hue >= 18) & (hue <= 28) & (sat >= 32) & (sat <= 52) & (val >= 210) & (val <= 245)).astype(np.uint8)
    if cv2.countNonZero(mask) == 0:
        return mask
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((2, 2), np.uint8))
    return tc.components(mask, 24)


def component_chains(mask):
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    lines = []
    for index in range(1, count):
        x, y, w, h, area = [int(v) for v in stats[index]]
        if area < 24:
            continue
        pad = 2
        x0, y0 = max(0, x - pad), max(0, y - pad)
        x1 = min(mask.shape[1], x + w + pad)
        y1 = min(mask.shape[0], y + h + pad)
        sub = (labels[y0:y1, x0:x1] == index).astype(np.uint8)
        skel = tc.zhang_suen(sub)
        for chain in tc.trace_chains(skel * 255, min_len=10):
            # chain is (row, col) inside the window
            lines.append([(x0 + col, y0 + row) for row, col in chain])
    return lines


def clean_ring(coords):
    cleaned = []
    for lng, lat in coords:
        point = (round(float(lng), 6), round(float(lat), 6))
        if not cleaned or point != cleaned[-1]:
            cleaned.append(point)
    if len(cleaned) >= 2 and cleaned[0] != cleaned[-1]:
        cleaned.append(cleaned[0])
    return cleaned if len(cleaned) >= 4 else None


def dump(name, features):
    path = os.path.join(OUT, name)
    with open(path, "w") as handle:
        json.dump({"type": "FeatureCollection", "features": features}, handle, separators=(",", ":"))
    print(name, len(features), os.path.getsize(path), flush=True)


def trace():
    rows = 4
    polygons = []
    lines = []
    for row0 in range(0, tc.TILES_Y, rows):
        row1 = min(tc.TILES_Y, row0 + rows)
        src0 = max(0, row0 - 1)
        src1 = min(tc.TILES_Y, row1 + 1)
        height = (src1 - src0) * 256
        width = tc.TILES_X * 256
        mosaic = np.zeros((height, width, 3), np.uint8)
        for ty in range(src0, src1):
            py = (ty - src0) * 256
            for tx in range(tc.TILES_X):
                path = os.path.join(tc.CACHE, f"{tc.Z}_{tc.X0 + tx}_{tc.Y0 + ty}.jpg")
                image = cv2.imread(path) if os.path.exists(path) else None
                if image is not None:
                    mosaic[py:py + 256, tx * 256:(tx + 1) * 256] = image
        mask = amber_mask(mosaic)
        own0 = (row0 - src0) * 256
        own1 = (row1 - src0) * 256
        gy0 = src0 * 256
        owned = np.zeros_like(mask)
        owned[own0:own1] = mask[own0:own1]
        geoms = tc.mask_polygons(owned, 0, gy0, 24)
        if geoms:
            polygons.extend(geoms)
        for chain in component_chains(mask):
            kept = [(col, row) for col, row in chain if own0 <= row < own1]
            if len(kept) < 8:
                continue
            coords = [tc.pix_to_lnglat(col, gy0 + row) for col, row in kept[::2]]
            if len(coords) >= 2:
                lines.append(coords)
        print("strip", row0, "polys", len(geoms), "lines", len(lines), flush=True)
        del mosaic, mask
    return polygons, lines


def length_m(coords):
    return sum(math.hypot(a[0] - b[0], a[1] - b[1]) for a, b in zip(coords, coords[1:])) * METRES


def bearing(a, b):
    return math.atan2(b[0] - a[0], b[1] - a[1])


def angle_delta(a, b):
    delta = abs(a - b) % (2 * math.pi)
    return min(delta, 2 * math.pi - delta)


def bridge_occlusions(lines):
    """Join centreline ends only when a graph edge runs through the gap."""
    with open(os.path.join(OUT, "roads.json")) as handle:
        roads = json.load(handle)
    graph = []
    for feature in roads["features"]:
        coords = feature["geometry"]["coordinates"]
        if len(coords) < 2 or length_m(coords) < 20 or length_m(coords) > 400:
            continue
        graph.append(LineString(coords))
    if not graph:
        return lines
    tree = STRtree(graph)
    gap = 160 / METRES
    ends = []
    for index, line in enumerate(lines):
        if len(line) < 2:
            continue
        ends.append((line[0], bearing(line[1], line[0]), index, 0))
        ends.append((line[-1], bearing(line[-2], line[-1]), index, 1))
    cell = 180 / METRES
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
                    if dist < 18 / METRES or dist > gap:
                        continue
                    if angle_delta(direction, bearing(pos, other_pos)) > math.radians(28):
                        continue
                    if angle_delta(other_dir, bearing(other_pos, pos)) > math.radians(28):
                        continue
                    span = LineString([pos, other_pos])
                    if not any(graph[int(hit)].distance(span) < 22 / METRES for hit in tree.query(span)):
                        continue
                    if best is None or dist < best[0]:
                        best = (dist, other, other_which, other_pos)
        if best is None:
            continue
        joins.append((index, which, best[1], best[2]))
        used.add(index)
        used.add(best[1])
    if not joins:
        print("occlusion bridges", 0, flush=True)
        return lines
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
    print("occlusion bridges", len(joins), flush=True)
    return [line for index, line in enumerate(lines) if index not in drop]


def smooth(lines):
    kept = []
    for coords in lines:
        if length_m(coords) < 35:
            continue
        line = LineString(coords).simplify(tc.DEG * 1.6, preserve_topology=False)
        points = [(round(x, 6), round(y, 6)) for x, y in line.coords]
        if len(points) >= 2:
            kept.append(points)
    return kept


def polygon_features(geoms):
    # Keep each traced piece. Unioning the whole island drops carriageway area.
    features = []
    parts = []
    for geom in geoms:
        if not geom.is_valid:
            geom = make_valid(geom)
        if geom.geom_type == "Polygon":
            parts.append(geom)
        else:
            parts.extend(g for g in getattr(geom, "geoms", []) if g.geom_type == "Polygon")
    for geom in parts:
        if geom.geom_type != "Polygon" or geom.area < (tc.DEG * 3) ** 2:
            continue
        geom = orient(geom, sign=1.0)
        shell = clean_ring(geom.exterior.coords)
        if shell is None:
            continue
        holes = []
        for hole in geom.interiors:
            ring = clean_ring(hole.coords)
            if ring is not None:
                holes.append(ring)
        features.append({
            "type": "Feature",
            "properties": {"kind": "motorway"},
            "geometry": {"type": "Polygon", "coordinates": [shell, *holes]},
        })
    return features


def main():
    polygons, lines = trace()
    print("raw", len(polygons), len(lines), flush=True)
    lines = bridge_occlusions(lines)
    lines = smooth(lines)
    features = polygon_features(polygons)
    dump("motorways-fill.json", features)
    dump("motorways.json", [{
        "type": "Feature",
        "properties": {"kind": "motorway"},
        "geometry": {"type": "LineString", "coordinates": line},
    } for line in lines])
    print("done", flush=True)


if __name__ == "__main__":
    main()
