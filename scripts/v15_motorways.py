#!/usr/bin/env python3
"""v15 motorways: smooth centrelines from the gold, without the Vice City depot."""

import json
import math
import os
import sys

import cv2
import numpy as np
from shapely.geometry import LineString, Polygon
from shapely.geometry.polygon import orient
from shapely.strtree import STRtree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import trace_close as tc

METRES = 111320.0
OUT = tc.OUT
RAW = "/tmp/motorways-fill-raw.json"


def length_m(coords):
    return sum(math.hypot(a[0] - b[0], a[1] - b[1]) for a, b in zip(coords, coords[1:])) * METRES


def chaikin(coords):
    points = list(coords)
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


def load_polys():
    out = []
    with open(RAW) as handle:
        for feature in json.load(handle)["features"]:
            rings = feature["geometry"]["coordinates"]
            geom = Polygon(rings[0], rings[1:] if len(rings) > 1 else None)
            if not geom.is_valid:
                geom = geom.buffer(0)
            if geom.geom_type == "Polygon" and geom.area > 0:
                out.append(geom)
            elif geom.geom_type == "MultiPolygon":
                out.extend(part for part in geom.geoms if part.area > 0)
    return out


def ribbon_width(geom):
    rect = geom.minimum_rotated_rectangle
    coords = list(rect.exterior.coords)
    sides = sorted(math.hypot(coords[i][0] - coords[i + 1][0], coords[i][1] - coords[i + 1][1]) * METRES for i in range(4))
    return sides[0]


def keep_freeways(geoms, graph):
    """Keep carriageways. The Vice City depot is gold but hundreds of metres wide, so it is removed."""
    from shapely.ops import unary_union
    corridor = unary_union([line.buffer(80 / METRES) for line in graph])
    kept = []
    for geom in geoms:
        piece = geom.intersection(corridor)
        parts = [piece] if piece.geom_type == "Polygon" else [p for p in getattr(piece, "geoms", []) if p.geom_type == "Polygon"]
        kept.extend(p for p in parts if p.area * METRES * METRES > 500)
        extra = geom.difference(corridor)
        extras = [extra] if extra.geom_type == "Polygon" else [p for p in getattr(extra, "geoms", []) if p.geom_type == "Polygon"]
        for part in extras:
            if part.area * METRES * METRES < 800:
                continue
            # A carriageway the graph missed is a thin ribbon. The depot is a wide block.
            if ribbon_width(part) <= 55:
                kept.append(part)
    print("kept pieces", len(kept), flush=True)
    return kept


def chains_of(geom):
    minx, miny, maxx, maxy = geom.bounds
    cell = 3.5 / METRES
    width = int((maxx - minx) / cell) + 6
    height = int((maxy - miny) / cell) + 6
    if width < 4 or height < 4 or width * height > 14_000_000:
        return []
    mask = np.zeros((height, width), np.uint8)

    def paint(ring, value):
        pts = np.array([(int((x - minx) / cell) + 2, int((maxy - y) / cell) + 2) for x, y in ring], np.int32)
        if len(pts) >= 3:
            cv2.fillPoly(mask, [pts], value)

    paint(geom.exterior.coords, 1)
    for hole in geom.interiors:
        paint(hole.coords, 0)
    skel = tc.zhang_suen(mask)
    out = []
    for chain in tc.trace_chains(skel * 255, min_len=5):
        coords = []
        for row, col in chain:
            point = (minx + (col - 2) * cell, maxy - (row - 2) * cell)
            if not coords or math.hypot(point[0] - coords[-1][0], point[1] - coords[-1][1]) > cell * 0.4:
                coords.append(point)
        if len(coords) >= 2 and length_m(coords) >= 35:
            out.append(coords)
    return out


def link_gaps(lines):
    gap = 280 / METRES
    for _ in range(8):
        ends = []
        for index, line in enumerate(lines):
            ends.append((line[0], bearing(line[min(3, len(line) - 1)], line[0]), index, 0))
            ends.append((line[-1], bearing(line[max(0, len(line) - 4)], line[-1]), index, 1))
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
                    for other_pos, other_dir, other, other_which in buckets.get((ix, iy), ()):
                        if other == index or other in used:
                            continue
                        dist = math.hypot(other_pos[0] - pos[0], other_pos[1] - pos[1])
                        if dist < 8 / METRES or dist > gap:
                            continue
                        limit = math.radians(18) if dist > 80 / METRES else math.radians(30)
                        if angle_delta(direction, bearing(pos, other_pos)) > limit:
                            continue
                        if angle_delta(other_dir, bearing(other_pos, pos)) > limit:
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
            first, second = list(lines[left]), list(lines[right])
            if left_end == 0:
                first.reverse()
            if right_end == 1:
                second.reverse()
            lines.append(first + second)
            drop.update((left, right))
        lines = [line for i, line in enumerate(lines) if i not in drop]
    return lines


def smooth(coords):
    curved = chaikin(coords)
    simple = LineString(curved).simplify(12 / METRES, preserve_topology=False)
    return [(round(x, 6), round(y, 6)) for x, y in simple.coords]


def ring_of(line):
    coords = [(round(x, 6), round(y, 6)) for x, y in line.coords]
    if len(coords) >= 4 and coords[0] != coords[-1]:
        coords.append(coords[0])
    return coords if len(coords) >= 4 else None


def tidy(geom):
    geom = geom.simplify(4 / METRES, preserve_topology=True).buffer(2.2 / METRES)
    geom = geom.simplify(3 / METRES, preserve_topology=True)
    parts = [geom] if geom.geom_type == "Polygon" else list(getattr(geom, "geoms", []))
    shells = []
    for part in parts:
        if part.geom_type != "Polygon" or part.is_empty:
            continue
        part = orient(part, sign=1.0)
        shell = ring_of(part.exterior)
        if not shell:
            continue
        holes = [ring for hole in part.interiors if (ring := ring_of(hole))]
        shells.append([shell, *holes])
    return shells


def smoothed_graph(roads):
    lines = []
    for feature in roads["features"]:
        if feature["properties"].get("kind") != "motorway":
            continue
        coords = feature["geometry"]["coordinates"]
        if len(coords) < 2:
            continue
        curved = coords
        for _ in range(3):
            curved = chaikin(curved)
        simple = LineString(curved).simplify(16 / METRES, preserve_topology=False)
        if simple.length * METRES >= 40:
            lines.append(list(simple.coords))
    return link_gaps(lines)


def without_depot(geoms, graph):
    """Cut the Vice City depot only. Every other carriageway is kept whole."""
    from shapely.geometry import box
    from shapely.ops import unary_union
    vice = box(-0.575, 0.612, -0.48, 0.656)
    corridor = unary_union([line.buffer(40 / METRES) for line in graph])
    kept = []
    dropped = 0
    for geom in geoms:
        if geom.intersects(vice):
            extra = geom.difference(corridor)
            parts = [extra] if extra.geom_type == "Polygon" else [p for p in getattr(extra, "geoms", []) if getattr(p, "geom_type", "") == "Polygon"]
            drop = [part for part in parts if part.intersects(vice) and part.intersection(vice).area * METRES * METRES > 8000]
            dropped += len(drop)
            if drop:
                geom = geom.difference(unary_union(drop))
        bits = [geom] if geom.geom_type == "Polygon" else list(getattr(geom, "geoms", []))
        kept.extend(bit for bit in bits if getattr(bit, "geom_type", "") == "Polygon" and bit.area * METRES * METRES > 400)
    print("dropped depot pieces", dropped, "kept", len(kept), flush=True)
    return kept


def main():
    geoms = load_polys()
    roads = json.load(open(os.path.join(OUT, "roads.json")))
    graph = [LineString(f["geometry"]["coordinates"]) for f in roads["features"] if f["properties"].get("kind") == "motorway" and len(f["geometry"]["coordinates"]) >= 2]
    kept = without_depot(geoms, graph)
    shells = []
    for geom in kept:
        shells.extend(tidy(geom))
    smooth_lines = [smooth(line) for line in smoothed_graph(roads)]
    smooth_lines = [line for line in smooth_lines if len(line) >= 2 and length_m(line) >= 40]
    with open(os.path.join(OUT, "motorways.json"), "w") as handle:
        json.dump({"type": "FeatureCollection", "features": [{
            "type": "Feature", "properties": {"kind": "motorway"},
            "geometry": {"type": "LineString", "coordinates": line},
        } for line in smooth_lines]}, handle, separators=(",", ":"))
    with open(os.path.join(OUT, "motorways-fill.json"), "w") as handle:
        json.dump({"type": "FeatureCollection", "features": [{
            "type": "Feature", "properties": {"kind": "motorway"},
            "geometry": {"type": "Polygon", "coordinates": shell},
        } for shell in shells]}, handle, separators=(",", ":"))
    print("wrote lines", len(smooth_lines), "polygons", len(shells), flush=True)


if __name__ == "__main__":
    main()
