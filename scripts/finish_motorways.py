#!/usr/bin/env python3
"""Turn traced gold polygons into smooth carriageways and one centreline each.

Drops gold that does not follow the freeway graph (the Vice City depot).
"""

import json
import math
import os
import sys

import cv2
import numpy as np
from shapely.geometry import LineString, Polygon, Point
from shapely.geometry.polygon import orient
from shapely.strtree import STRtree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import trace_close as tc

METRES = 111320.0
OUT = tc.OUT


def length_m(coords):
    return sum(math.hypot(a[0] - b[0], a[1] - b[1]) for a, b in zip(coords, coords[1:])) * METRES


def chaikin(coords):
    points = coords
    for _ in range(2):
        nxt = [points[0]]
        for a, b in zip(points, points[1:]):
            nxt.append((0.75 * a[0] + 0.25 * b[0], 0.75 * a[1] + 0.25 * b[1]))
            nxt.append((0.25 * a[0] + 0.75 * b[0], 0.25 * a[1] + 0.75 * b[1]))
        nxt.append(points[-1])
        points = nxt
    return points


def bearing(a, b):
    return math.atan2(b[0] - a[0], b[1] - a[1])


def angle_delta(a, b):
    delta = abs(a - b) % (2 * math.pi)
    return min(delta, 2 * math.pi - delta)


def keep_freeways(geoms, graph):
    tree = STRtree(graph)
    near = [g.buffer(55 / METRES) for g in graph]
    kept = []
    for geom in geoms:
        if geom.is_empty or geom.area <= 0:
            continue
        hits = tree.query(geom)
        overlap = 0.0
        for index in hits:
            overlap += geom.intersection(near[int(index)]).area
        if overlap / geom.area >= 0.2:
            kept.append(geom)
    # Ramps: smaller ribbons that touch a kept carriageway.
    if not kept:
        return kept
    touch = STRtree([g.buffer(18 / METRES) for g in kept])
    for geom in geoms:
        if geom in kept or geom.area <= 0 or geom.area > 8e-7:
            continue
        if any(True for _ in touch.query(geom)):
            # elongated enough to be a ramp, not a yard
            minx, miny, maxx, maxy = geom.bounds
            span = max((maxx - minx) * METRES, (maxy - miny) * METRES)
            if span > 70:
                kept.append(geom)
    print("kept polygons", len(kept), "of", len(geoms), flush=True)
    return kept


def centreline(geom):
    minx, miny, maxx, maxy = geom.bounds
    cell = 4.0 / METRES
    width = int((maxx - minx) / cell) + 6
    height = int((maxy - miny) / cell) + 6
    if width < 4 or height < 4 or width * height > 8_000_000:
        return None
    mask = np.zeros((height, width), np.uint8)

    def draw(poly):
        pts = np.array([
            (int((x - minx) / cell) + 2, int((maxy - y) / cell) + 2)
            for x, y in poly.exterior.coords
        ], np.int32)
        if len(pts) >= 3:
            cv2.fillPoly(mask, [pts], 1)

    if geom.geom_type == "Polygon":
        draw(geom)
    else:
        for part in geom.geoms:
            if part.geom_type == "Polygon":
                draw(part)
    skel = tc.zhang_suen(mask)
    chains = tc.trace_chains(skel * 255, min_len=4)
    if not chains:
        return None
    best = max(chains, key=len)
    coords = []
    for row, col in best:
        lng = minx + (col - 2) * cell
        lat = maxy - (row - 2) * cell
        point = (round(lng, 6), round(lat, 6))
        if not coords or coords[-1] != point:
            coords.append(point)
    if len(coords) < 2 or length_m(coords) < 40:
        return None
    return coords


def link_gaps(lines):
    gap = 100 / METRES
    changed = True
    guard = 0
    while changed and guard < 6:
        changed = False
        guard += 1
        ends = []
        for index, line in enumerate(lines):
            ends.append((line[0], bearing(line[1], line[0]), index, 0))
            ends.append((line[-1], bearing(line[-2], line[-1]), index, 1))
        cell = gap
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
                    for other_pos, other_dir, other, _which in buckets.get((ix, iy), ()):
                        if other == index or other in used:
                            continue
                        dist = math.hypot(other_pos[0] - pos[0], other_pos[1] - pos[1])
                        if dist < 15 / METRES or dist > gap:
                            continue
                        if angle_delta(direction, bearing(pos, other_pos)) > math.radians(22):
                            continue
                        if angle_delta(other_dir, bearing(other_pos, pos)) > math.radians(22):
                            continue
                        if best is None or dist < best[0]:
                            best = (dist, other, _which)
            if best is None:
                continue
            joins.append((index, which, best[1], best[2]))
            used.add(index)
            used.add(best[1])
        if not joins:
            break
        drop = set()
        for left, left_end, right, right_end in joins:
            first, second = list(lines[left]), list(lines[right])
            if left_end == 0:
                first.reverse()
            if right_end == 1:
                second.reverse()
            lines.append(first + second)
            drop.update((left, right))
            changed = True
        lines = [line for i, line in enumerate(lines) if i not in drop]
    return lines


def angle_delta(a, b):
    delta = abs(a - b) % (2 * math.pi)
    return min(delta, 2 * math.pi - delta)


def smooth(coords):
    curved = chaikin(coords)
    line = LineString(curved).simplify(14 / METRES, preserve_topology=False)
    return [(round(x, 6), round(y, 6)) for x, y in line.coords]


def tidy_polygon(geom):
    geom = geom.simplify(7 / METRES, preserve_topology=True).buffer(1.2 / METRES)
    geom = geom.simplify(5 / METRES, preserve_topology=True)
    out = []
    parts = [geom] if geom.geom_type == "Polygon" else list(getattr(geom, "geoms", []))
    for part in parts:
        if part.geom_type != "Polygon" or part.is_empty:
            continue
        part = orient(part, sign=1.0)
        shell = [(round(x, 6), round(y, 6)) for x, y in part.exterior.coords]
        if len(shell) >= 4:
            if shell[0] != shell[-1]:
                shell.append(shell[0])
            out.append(shell)
    return out


def main():
    raw = []
    with open(os.path.join(OUT, "motorways-fill.json")) as handle:
        for feature in json.load(handle)["features"]:
            geom = Polygon(feature["geometry"]["coordinates"][0])
            if not geom.is_valid:
                geom = geom.buffer(0)
            if geom.geom_type == "Polygon":
                raw.append(geom)
            elif geom.geom_type == "MultiPolygon":
                raw.extend(geom.geoms)
    roads = json.load(open(os.path.join(OUT, "roads.json")))
    graph = [LineString(f["geometry"]["coordinates"]) for f in roads["features"] if f["properties"].get("kind") == "motorway" and len(f["geometry"]["coordinates"]) >= 2]
    kept = keep_freeways(raw, graph)
    lines = []
    shells = []
    for geom in kept:
        shells.extend(tidy_polygon(geom))
        path = centreline(geom)
        if path:
            lines.append(path)
    print("centrelines before link", len(lines), flush=True)
    lines = link_gaps(lines)
    smooth_lines = [smooth(line) for line in lines if len(line) >= 2 and length_m(line) >= 45]
    with open(os.path.join(OUT, "motorways.json"), "w") as handle:
        json.dump({"type": "FeatureCollection", "features": [{
            "type": "Feature",
            "properties": {"kind": "motorway"},
            "geometry": {"type": "LineString", "coordinates": line},
        } for line in smooth_lines if len(line) >= 2]}, handle, separators=(",", ":"))
    with open(os.path.join(OUT, "motorways-fill.json"), "w") as handle:
        json.dump({"type": "FeatureCollection", "features": [{
            "type": "Feature",
            "properties": {"kind": "motorway"},
            "geometry": {"type": "Polygon", "coordinates": [shell]},
        } for shell in shells]}, handle, separators=(",", ":"))
    print("wrote", len(smooth_lines), len(shells), flush=True)


if __name__ == "__main__":
    main()
