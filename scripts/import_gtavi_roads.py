#!/usr/bin/env python3
"""Turn GTAVIMap's road graph into GeoJSON in this map's coordinates.

The live site loads road-graph-*.json (every junction) and road-shapes-*.json
(the curve of a link). Coordinates are game-world metres. GTAVIMap projects
them with the constants below; the same function lands on our tiles, checked
against the region labels. The files have no lane, speed or width field, so
class comes from the length and straightness of each junction-to-junction run.
"""

import json
import math
import os
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "vector", "roads.json")
SITE = "https://jeanropke.github.io/GTAVIMap/assets"
GRAPH_NAME = "road-graph-Dhj4WgOI.json"
SHAPES_NAME = "road-shapes-4ZnwQPg4.json"
RETRIEVED = "2026-12-08"

# From GTAVIMap's map projection (base zoom 8).
LEFT, TOP, SIZE = -15872.0, 13312.0, 24576.0
ORIGIN = (127.0, 127.0)
N = 256.0


def game_to_lnglat(x, y):
    column = (ORIGIN[0] + (x - LEFT) / SIZE) / N
    row = (ORIGIN[1] + (TOP - y) / SIZE) / N
    lng = column * 360.0 - 180.0
    lat = math.degrees(math.atan(math.sinh(math.pi * (1.0 - 2.0 * row))))
    return [round(lng, 6), round(lat, 6)]


def fetch(name):
    cache = os.path.join("/tmp", name)
    if not os.path.exists(cache) or os.path.getsize(cache) < 1000:
        urllib.request.urlretrieve(f"{SITE}/{name}", cache)
    with open(cache) as handle:
        return json.load(handle)


def classify(length, straight, dead_end):
    # No lane or speed field is published. A long, fairly direct run is a
    # motorway; shorter runs step down to primary, secondary, minor. A short
    # dead end is a track.
    if dead_end and length < 70:
        return "track"
    if length >= 500 and straight >= 0.45:
        return "motorway"
    if length >= 280:
        return "primary"
    if length >= 120:
        return "secondary"
    if dead_end and length < 110:
        return "track"
    return "minor"


def main():
    graph = fetch(GRAPH_NAME)
    shapes = fetch(SHAPES_NAME)
    nodes = graph["regions"]["main"]["nodes"]
    count = len(nodes)
    neighbours = [[] for _ in range(count)]
    for index, node in enumerate(nodes):
        for encoded in node[3]:
            other = encoded // 2
            if other != index and 0 <= other < count:
                neighbours[index].append(other)
    neighbours = [list(dict.fromkeys(item)) for item in neighbours]
    degree = [len(item) for item in neighbours]
    # Pair the two edges that continue almost straight. A ramp can join a
    # highway without cutting it into a new road.
    continuation = [ {} for _ in range(count) ]
    for index, nbs in enumerate(neighbours):
        if len(nbs) < 2:
            continue
        pairs = []
        for left_i, left in enumerate(nbs):
            for right in nbs[left_i + 1:]:
                inbound = (nodes[index][0] - nodes[left][0], nodes[index][1] - nodes[left][1])
                outbound = (nodes[right][0] - nodes[index][0], nodes[right][1] - nodes[index][1])
                n1 = math.hypot(*inbound) or 1
                n2 = math.hypot(*outbound) or 1
                cosine = (inbound[0] * outbound[0] + inbound[1] * outbound[1]) / (n1 * n2)
                cosine = max(-1.0, min(1.0, cosine))
                turn = math.degrees(math.acos(cosine))
                pairs.append((turn, left, right))
        pairs.sort()
        taken = set()
        for turn, left, right in pairs:
            if turn > 28 or left in taken or right in taken:
                continue
            continuation[index][left] = right
            continuation[index][right] = left
            taken.add(left)
            taken.add(right)

    by_xyz = {(node[0], node[1], node[2]): index for index, node in enumerate(nodes)}
    curves = {}
    for shape in shapes["shapes"]:
        start = by_xyz.get(tuple(shape["from"]))
        end = by_xyz.get(tuple(shape["to"]))
        if start is None or end is None:
            continue
        key = (start, end) if start < end else (end, start)
        forward = [shape["from"], *shape["via"], shape["to"]]
        if start > end:
            forward = list(reversed(forward))
        curves[key] = forward

    def segment(a, b):
        key = (a, b) if a < b else (b, a)
        raw = curves.get(key)
        if raw is None:
            raw = [nodes[a][:3], nodes[b][:3]]
        elif a > b:
            raw = list(reversed(raw))
        return raw

    used = set()

    def edge_key(a, b):
        return (a, b) if a < b else (b, a)

    def walk(start, first):
        points = segment(start, first)
        length = 0.0
        previous, current = start, first
        used.add(edge_key(previous, current))
        while True:
            nxt = continuation[current].get(previous)
            if nxt is None and degree[current] == 2:
                nxt = next((item for item in neighbours[current] if item != previous), None)
            if nxt is None:
                break
            key = edge_key(current, nxt)
            if key in used:
                break
            used.add(key)
            extra = segment(current, nxt)[1:]
            for left, right in zip([points[-1], *extra[:-1]], extra):
                length += math.hypot(right[0] - left[0], right[1] - left[1])
            points.extend(extra)
            previous, current = current, nxt
        # Length of the opening piece was not added in the loop.
        opened = segment(start, first)
        for left, right in zip(opened, opened[1:]):
            length += math.hypot(right[0] - left[0], right[1] - left[1])
        return points, length, current

    chains = []
    for index, nbs in enumerate(neighbours):
        if degree[index] == 2:
            continue
        for other in nbs:
            if continuation[index].get(other) is not None:
                continue
            if edge_key(index, other) in used:
                continue
            points, length, finish = walk(index, other)
            chains.append((index, finish, points, length))
    for index, nbs in enumerate(neighbours):
        for other in nbs:
            if edge_key(index, other) in used:
                continue
            points, length, finish = walk(index, other)
            chains.append((index, finish, points, length))

    features = []
    counts = {}
    for start, finish, points, length in chains:
        if length < 8 or len(points) < 2:
            continue
        span = math.hypot(points[-1][0] - points[0][0], points[-1][1] - points[0][1])
        straight = span / length if length else 0
        dead = degree[start] <= 1 or degree[finish] <= 1
        kind = classify(length, straight, dead)
        counts[kind] = counts.get(kind, 0) + 1
        coords = []
        for point in points:
            lnglat = game_to_lnglat(point[0], point[1])
            if not coords or lnglat != coords[-1]:
                coords.append(lnglat)
        if len(coords) < 2:
            continue
        features.append({
            "type": "Feature",
            "properties": {"kind": kind, "metres": round(length)},
            "geometry": {"type": "LineString", "coordinates": coords},
        })

    payload = {
        "type": "FeatureCollection",
        "source": f"GTAVIMap {GRAPH_NAME} and {SHAPES_NAME}",
        "retrieved": RETRIEVED,
        "credit": "Map and location data: GTAVIMap by jeanropke",
        "features": features,
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as handle:
        json.dump(payload, handle, separators=(",", ":"))
    print("chains", len(features), "bytes", os.path.getsize(OUT))
    print("classes", counts)


if __name__ == "__main__":
    main()
