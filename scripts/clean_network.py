#!/usr/bin/env python3
"""One motorway stroke per freeway, and one rail line per track corridor.

Twin carriageways are merged. Breaks of a few hundred metres are bridged.
Short urban tangents and stray rail ties are dropped.
"""

import json
import math
import os

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "vector")
METRES = 111320.0


def length_m(coords):
    return sum(math.hypot(a[0] - b[0], a[1] - b[1]) for a, b in zip(coords, coords[1:])) * METRES


def load(name):
    with open(os.path.join(OUT, name)) as handle:
        return json.load(handle)


def save(name, features):
    path = os.path.join(OUT, name)
    with open(path, "w") as handle:
        json.dump({"type": "FeatureCollection", "features": features}, handle, separators=(",", ":"))
    print(name, len(features), os.path.getsize(path), flush=True)


def raster_centerlines(lines, cell_m, close_m, spur_m, min_m):
    """Merge nearby parallel strokes and bridge short gaps, then return centre lines."""
    if not lines:
        return []
    points = [point for line in lines for point in line]
    min_lng = min(point[0] for point in points)
    max_lng = max(point[0] for point in points)
    min_lat = min(point[1] for point in points)
    max_lat = max(point[1] for point in points)
    cell = cell_m / METRES
    pad = int(close_m / cell_m) + 3
    width = int((max_lng - min_lng) / cell) + pad * 2 + 4
    height = int((max_lat - min_lat) / cell) + pad * 2 + 4
    mask = np.zeros((height, width), np.uint8)

    def to_px(lng, lat):
        return (
            int(round((lng - min_lng) / cell)) + pad,
            int(round((max_lat - lat) / cell)) + pad,
        )

    for line in lines:
        pixels = [to_px(lng, lat) for lng, lat in line]
        if len(pixels) >= 2:
            cv2.polylines(mask, [np.array(pixels, np.int32)], False, 1, 1)
    radius = max(1, int(round(close_m / cell_m)))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (radius * 2 + 1, radius * 2 + 1))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    skel = np.zeros_like(mask)
    for index in range(1, count):
        x, y, w, h, area = [int(v) for v in stats[index]]
        if area < 8:
            continue
        x0, y0 = max(0, x - 2), max(0, y - 2)
        x1, y1 = min(mask.shape[1], x + w + 2), min(mask.shape[0], y + h + 2)
        sub = (labels[y0:y1, x0:x1] == index).astype(np.uint8)
        skel[y0:y1, x0:x1] = np.maximum(skel[y0:y1, x0:x1], zhang_suen(sub))
    chains = trace_chains(skel, min_len=max(4, int(spur_m / cell_m / 3)))
    # Drop spurs: a chain with a free end shorter than spur_m, when the network has a longer route.
    kept = []
    for chain in chains:
        if len(chain) * cell_m < min_m and len(chains) > 1:
            continue
        coords = []
        for row, col in chain[::2]:
            lng = min_lng + (col - pad) * cell
            lat = max_lat - (row - pad) * cell
            coords.append((round(lng, 6), round(lat, 6)))
        if len(coords) >= 2 and length_m(coords) >= min_m:
            kept.append(coords)
    return kept


def zhang_suen(img0):
    img = (img0 > 0).astype(np.uint8).copy()
    changed = True
    iterations = 0
    while changed and iterations < 80:
        changed = False
        iterations += 1
        for step in (0, 1):
            padded = np.pad(img, 1)
            p2 = padded[:-2, 1:-1]
            p3 = padded[:-2, 2:]
            p4 = padded[1:-1, 2:]
            p5 = padded[2:, 2:]
            p6 = padded[2:, 1:-1]
            p7 = padded[2:, :-2]
            p8 = padded[1:-1, :-2]
            p9 = padded[:-2, :-2]
            neighbours = (p2 + p3 + p4 + p5 + p6 + p7 + p8 + p9).astype(np.uint8)
            sequence = (p2, p3, p4, p5, p6, p7, p8, p9, p2)
            transitions = np.zeros(img.shape, np.uint8)
            for left, right in zip(sequence, sequence[1:]):
                transitions += ((left == 0) & (right == 1))
            if step == 0:
                remove = (img == 1) & (neighbours >= 2) & (neighbours <= 6) & (transitions == 1) & ((p2 * p4 * p6) == 0) & ((p4 * p6 * p8) == 0)
            else:
                remove = (img == 1) & (neighbours >= 2) & (neighbours <= 6) & (transitions == 1) & ((p2 * p4 * p8) == 0) & ((p2 * p6 * p8) == 0)
            if remove.any():
                img[remove] = 0
                changed = True
    return img


OFFSETS = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]


def trace_chains(skel, min_len):
    ys, xs = np.where(skel > 0)
    points = set(zip(ys.tolist(), xs.tolist()))
    if not points:
        return []
    degree = {point: sum((point[0] + dy, point[1] + dx) in points for dy, dx in OFFSETS) for point in points}

    def edge(a, b):
        return (a, b) if a < b else (b, a)

    used = set()

    def walk(start, nxt):
        chain = [start, nxt]
        used.add(edge(start, nxt))
        prev, cur = start, nxt
        while degree.get(cur, 0) == 2:
            nxts = [(cur[0] + dy, cur[1] + dx) for dy, dx in OFFSETS]
            nxts = [point for point in nxts if point in points and point != prev]
            if not nxts:
                break
            nxt = nxts[0]
            mark = edge(cur, nxt)
            if mark in used:
                break
            used.add(mark)
            chain.append(nxt)
            prev, cur = cur, nxt
        return chain

    chains = []
    seeds = [point for point, deg in degree.items() if deg != 2] or [next(iter(points))]
    for seed in seeds:
        for dy, dx in OFFSETS:
            neighbour = (seed[0] + dy, seed[1] + dx)
            if neighbour in points and edge(seed, neighbour) not in used:
                chains.append(walk(seed, neighbour))
    for point in list(points):
        for dy, dx in OFFSETS:
            neighbour = (point[0] + dy, point[1] + dx)
            if neighbour in points and edge(point, neighbour) not in used:
                chains.append(walk(point, neighbour))
    # Keep a short piece when it joins two longer chains (a bridge through a junction).
    long = [chain for chain in chains if len(chain) >= min_len]
    if not long:
        long = chains
    return [chain for chain in chains if len(chain) >= max(6, min_len // 5)]


def line_feature(coords, kind):
    return {
        "type": "Feature",
        "properties": {"kind": kind},
        "geometry": {"type": "LineString", "coordinates": coords},
    }


def bearing(a, b):
    return math.atan2(b[0] - a[0], b[1] - a[1])


def angle_delta(a, b):
    delta = abs(a - b) % (2 * math.pi)
    return min(delta, 2 * math.pi - delta)


def samples(line, step_m=28):
    if len(line) < 2:
        return []
    out = [line[0]]
    walked = 0.0
    for start, end in zip(line, line[1:]):
        seg = math.hypot(end[0] - start[0], end[1] - start[1]) * METRES
        if seg <= 0:
            continue
        while walked + seg >= step_m:
            blend = (step_m - walked) / seg
            out.append((
                start[0] + (end[0] - start[0]) * blend,
                start[1] + (end[1] - start[1]) * blend,
            ))
            start = out[-1]
            seg = math.hypot(end[0] - start[0], end[1] - start[1]) * METRES
            walked = 0.0
        walked += seg
    out.append(line[-1])
    return out


def collapse_parallel(lines):
    """Replace each pair of carriageways with the line halfway between them."""
    sampled = [samples(line) for line in lines]
    cell = 50 / METRES
    buckets = {}
    for index, points in enumerate(sampled):
        for point in points[::2]:
            buckets.setdefault((int(point[0] / cell), int(point[1] / cell)), []).append((index, point))
    parent = list(range(len(lines)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    for index, points in enumerate(sampled):
        if len(points) < 3:
            continue
        votes = {}
        direction = bearing(points[0], points[-1])
        for point in points[::2]:
            cx, cy = int(point[0] / cell), int(point[1] / cell)
            best = None
            best_d = 46 / METRES
            for ix in range(cx - 1, cx + 2):
                for iy in range(cy - 1, cy + 2):
                    for other, other_point in buckets.get((ix, iy), ()):
                        if other == index:
                            continue
                        dist = math.hypot(other_point[0] - point[0], other_point[1] - point[1])
                        if dist < best_d:
                            best_d = dist
                            best = other
            if best is None:
                continue
            other_dir = bearing(sampled[best][0], sampled[best][-1])
            if angle_delta(direction, other_dir) > math.radians(22) and angle_delta(direction, other_dir + math.pi) > math.radians(22):
                continue
            votes[best] = votes.get(best, 0) + 1
        if not votes:
            continue
        partner = max(votes, key=votes.get)
        if votes[partner] >= max(3, len(points[::2]) * 0.45):
            union(index, partner)
    groups = {}
    for index in range(len(lines)):
        groups.setdefault(find(index), []).append(index)
    merged = []
    for indexes in groups.values():
        if len(indexes) == 1:
            merged.append(lines[indexes[0]])
            continue
        base = max(indexes, key=lambda item: length_m(lines[item]))
        partners = [sampled[item] for item in indexes if item != base]
        center = []
        for point in sampled[base]:
            nearest = []
            for partner in partners:
                best = min(partner, key=lambda other: math.hypot(other[0] - point[0], other[1] - point[1]))
                dist = math.hypot(best[0] - point[0], best[1] - point[1]) * METRES
                if dist <= 55:
                    nearest.append(best)
            if nearest:
                lng = (point[0] + sum(item[0] for item in nearest)) / (len(nearest) + 1)
                lat = (point[1] + sum(item[1] for item in nearest)) / (len(nearest) + 1)
                center.append((round(lng, 6), round(lat, 6)))
            else:
                center.append((round(point[0], 6), round(point[1], 6)))
        merged.append(center)
    return merged


def bridge(lines, gap_m=260):
    """Join aligned freeway ends so a short break does not split the corridor."""
    gap = gap_m / METRES
    changed = True
    guard = 0
    while changed and guard < 6:
        changed = False
        guard += 1
        ends = []
        for index, line in enumerate(lines):
            if len(line) < 2:
                continue
            ends.append((line[0], bearing(line[1], line[0]), index, 0))
            ends.append((line[-1], bearing(line[-2], line[-1]), index, 1))
        used = set()
        joins = []
        for pos, direction, index, which in ends:
            if index in used:
                continue
            best = None
            for other_pos, other_dir, other, other_which in ends:
                if other == index or other in used:
                    continue
                dist = math.hypot(other_pos[0] - pos[0], other_pos[1] - pos[1])
                if dist > gap or dist < 1 / METRES:
                    continue
                toward = bearing(pos, other_pos)
                if angle_delta(direction, toward) > math.radians(20):
                    continue
                if angle_delta(other_dir, bearing(other_pos, pos)) > math.radians(20):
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
            a = list(lines[left])
            b = list(lines[right])
            if left_end == 0:
                a.reverse()
            if right_end == 1:
                b.reverse()
            lines.append(a + b)
            drop.add(left)
            drop.add(right)
            changed = True
        lines = [line for index, line in enumerate(lines) if index not in drop]
    return lines


def drop_spurs(lines):
    """Remove short dead-end tangents. The through-corridors and the causeway stay."""
    parent = list(range(len(lines)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    cell = 60 / METRES
    buckets = {}
    for index, line in enumerate(lines):
        for point in (line[0], line[-1]):
            buckets.setdefault((int(point[0] / cell), int(point[1] / cell)), []).append(index)
    for index, line in enumerate(lines):
        for point in (line[0], line[-1]):
            cx, cy = int(point[0] / cell), int(point[1] / cell)
            for ix in range(cx - 1, cx + 2):
                for iy in range(cy - 1, cy + 2):
                    for other in buckets.get((ix, iy), ()):
                        if other != index:
                            union(index, other)
    groups = {}
    for index in range(len(lines)):
        groups.setdefault(find(index), []).append(index)
    # A tangent is a line whose component is short. Long corridors are kept whole.
    keep = []
    for indexes in groups.values():
        total = sum(length_m(lines[index]) for index in indexes)
        keys = any(
            -0.95 <= point[0] <= -0.60 and 0.16 <= point[1] <= 0.34
            for index in indexes for point in lines[index]
        )
        if total < 1200 and not keys:
            continue
        for index in indexes:
            if length_m(lines[index]) < 180 and total > length_m(lines[index]) + 800:
                # a tiny stub hanging off a real corridor
                continue
            keep.append(lines[index])
    return keep


def motorways():
    roads = load("roads.json")
    lines = []
    for feature in roads["features"]:
        props = feature["properties"]
        if props.get("kind") != "motorway" or props.get("metres", 0) < 80:
            continue
        lines.append(feature["geometry"]["coordinates"])
    print("motorway pieces", len(lines), flush=True)
    # Twin carriageways sit well under a pixel apart until the blue stroke is hidden,
    # so the far-zoom stroke is already one line. Bridging is what closes the gaps.
    lines = bridge(lines, gap_m=900)
    print("after bridge", len(lines), flush=True)
    lines = drop_spurs(lines)
    print("after spur drop", len(lines), flush=True)
    # A short line with a free end is an urban tangent, not the freeway.
    ends = []
    for index, line in enumerate(lines):
        ends.append((line[0], index))
        ends.append((line[-1], index))
    cell = 50 / METRES
    buckets = {}
    for point, index in ends:
        buckets.setdefault((int(point[0] / cell), int(point[1] / cell)), []).append((point, index))

    def linked(point, index):
        cx, cy = int(point[0] / cell), int(point[1] / cell)
        for ix in range(cx - 1, cx + 2):
            for iy in range(cy - 1, cy + 2):
                for other_point, other in buckets.get((ix, iy), ()):
                    if other != index and math.hypot(other_point[0] - point[0], other_point[1] - point[1]) * METRES < 50:
                        return True
        return False

    kept = []
    for index, line in enumerate(lines):
        if length_m(line) < 150:
            continue
        free = (not linked(line[0], index)) + (not linked(line[-1], index))
        if free and length_m(line) < 650:
            continue
        kept.append(line)
    print("after tangent drop", len(kept), flush=True)
    save("motorways.json", [line_feature(line, "motorway") for line in kept])


def rails():
    rail = load("rail.json")
    lines = [feature["geometry"]["coordinates"] for feature in rail["features"] if length_m(feature["geometry"]["coordinates"]) >= 160]
    # Join breaks in one corridor, then keep a single stroke when pieces run together.
    lines = bridge(lines, gap_m=120)
    lines = collapse_parallel(lines)
    lines = [line for line in lines if length_m(line) >= 180]
    ticks = []
    for line in lines:
        step = 0.0
        for index in range(4, len(line) - 4):
            step += math.hypot(line[index][0] - line[index - 1][0], line[index][1] - line[index - 1][1]) * METRES
            if step < 90:
                continue
            step = 0.0
            lng, lat = line[index]
            lng0, lat0 = line[index - 3]
            dx, dy = lng - lng0, lat - lat0
            norm = math.hypot(dx, dy) or 1
            side = 11 / METRES
            ox, oy = -dy / norm * side, dx / norm * side
            ticks.append([
                (round(lng - ox, 6), round(lat - oy, 6)),
                (round(lng + ox, 6), round(lat + oy, 6)),
            ])
    save("rail.json", [line_feature(line, "rail") for line in lines])
    save("rail-ticks.json", [line_feature(tick, "tick") for tick in ticks])


def gap_lines():
    """Graph edges the carriageway polygons do not cover, drawn at their real width."""
    from shapely.geometry import LineString, shape
    from shapely.strtree import STRtree

    surface = load("roads-surface.json")
    geoms = []
    for feature in surface["features"]:
        geom = shape(feature["geometry"])
        if not geom.is_empty:
            geoms.append(geom.buffer(12 / METRES))
    tree = STRtree(geoms) if geoms else None
    roads = load("roads.json")
    gaps = []
    for feature in roads["features"]:
        props = feature["properties"]
        if props.get("kind") in ("motorway", "rail"):
            continue
        if props.get("metres", 0) < 25:
            continue
        coords = feature["geometry"]["coordinates"]
        line = LineString(coords)
        if tree is not None and line.length > 0:
            covered = 0.0
            for index in tree.query(line):
                piece = geoms[int(index)].intersection(line)
                if not piece.is_empty:
                    covered += piece.length
            if covered >= line.length * 0.6:
                continue
        width = props.get("widthPx") or 0
        if width < 2:
            width = 3.5
        gaps.append({
            "type": "Feature",
            "properties": {"kind": "gap", "widthPx": round(float(width), 1)},
            "geometry": {"type": "LineString", "coordinates": coords},
        })
    save("roads-gap.json", gaps)


if __name__ == "__main__":
    import sys
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    if which in ("all", "motorways"):
        motorways()
    if which in ("all", "rails"):
        rails()
    if which in ("all", "gaps"):
        gap_lines()
