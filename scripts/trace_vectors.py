#!/usr/bin/env python3
"""Trace GTAVIMap day tiles into simplified vector land cover and roads.

Zoom 14 is the source. One source pixel is kept in the close-zoom geometry
(Douglas-Peucker under one pixel). A coarser copy is written for the zoomed-out map.
"""

import json
import math
import os
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

import cv2
import numpy as np

Z = 14
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "vector")
CACHE = "/tmp/gtavi-tiles"
# Land extent measured from the zoom-8 tile, expanded by one tile.
X0, X1 = 8143, 8176
Y0, Y1 = 8137, 8183
N = 1 << Z

WATER, GREEN, URBAN, SAND, ROAD = 1, 2, 3, 4, 5


def mercator_lat(ny):
    return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * ny))))


def pix_to_lnglat(px, py):
    lng = (X0 + px / 256) / N * 360 - 180
    lat = mercator_lat((Y0 + py / 256) / N)
    return [round(lng, 6), round(lat, 6)]


def fetch(x, y):
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, f"{Z}_{x}_{y}.jpg")
    if not os.path.exists(path) or os.path.getsize(path) < 80:
        url = f"https://map-tiles.b-cdn.net/assets/gtavi/day/{Z}/{x}_{y}.jpg"
        try:
            urllib.request.urlretrieve(url, path)
        except Exception:
            return None
    img = cv2.imread(path)
    return img


def classify(img):
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    h = hsv[:, :, 0].astype(np.int16)
    s = hsv[:, :, 1].astype(np.int16)
    v = hsv[:, :, 2].astype(np.int16)
    b, g, r = cv2.split(img)
    b = b.astype(np.int16)
    g = g.astype(np.int16)
    r = r.astype(np.int16)
    lab = np.zeros(h.shape, np.uint8)
    water = (h > 85) & (h < 115) & (s > 80) & (v > 60)
    road = (s < 36) & (v > 198) & ~water
    green = (h > 50) & (h < 95) & (s > 26) & (g > b + 4) & ~water & ~road
    sand = (h < 40) & (s > 35) & (v > 150) & (r > b + 25) & ~water & ~road & ~green
    urban = (h > 95) & (h < 130) & (s > 24) & (s < 100) & (v > 80) & (v < 205) & ~water & ~road & ~green & ~sand
    lab[water] = WATER
    lab[green] = GREEN
    lab[sand] = SAND
    lab[urban] = URBAN
    lab[road] = ROAD
    return lab


def remove_isolated(mask):
    """Drop lone pixels, which are JPEG noise, and keep every larger feature."""
    neigh = cv2.filter2D(mask.astype(np.uint8), cv2.CV_16S, np.ones((3, 3), np.float32), borderType=cv2.BORDER_CONSTANT)
    return (neigh >= 2) & mask


def contours_to_features(mask, epsilon, min_area, kind):
    mask_u = (mask.astype(np.uint8) * 255)
    contours, hierarchy = cv2.findContours(mask_u, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    features = []
    if hierarchy is None:
        return features
    hierarchy = hierarchy[0]
    for index, node in enumerate(hierarchy):
        _nxt, _prv, _child, parent = node
        if parent != -1:
            continue
        area = abs(cv2.contourArea(contours[index]))
        if area < min_area:
            continue
        rings = [ring_of(contours[index], epsilon)]
        child = _child
        while child != -1:
            if abs(cv2.contourArea(contours[child])) >= min_area * 0.35:
                rings.append(ring_of(contours[child], epsilon))
            child = hierarchy[child][0]
        rings = [ring for ring in rings if len(ring) >= 4]
        if len(rings) == 0 or len(rings[0]) < 4:
            continue
        features.append({
            "type": "Feature",
            "properties": {"kind": kind},
            "geometry": {"type": "Polygon", "coordinates": rings},
        })
    return features


def ring_of(contour, epsilon):
    approx = cv2.approxPolyDP(contour, epsilon, True)
    points = approx.reshape(-1, 2)
    ring = [pix_to_lnglat(float(x), float(y)) for x, y in points]
    if ring and ring[0] != ring[-1]:
        ring.append(ring[0])
    return ring


def morphological_skeleton(mask, max_iter=10):
    img = mask.astype(np.uint8) * 255
    element = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))
    skel = np.zeros_like(img)
    for _ in range(max_iter):
        if cv2.countNonZero(img) == 0:
            break
        opened = cv2.morphologyEx(img, cv2.MORPH_OPEN, element)
        skel = cv2.bitwise_or(skel, cv2.subtract(img, opened))
        img = cv2.erode(img, element)
    return skel > 0


def skeletonize(mask):
    """Thin streets get a connected skeleton. Very wide pale areas are not roads."""
    road = mask.astype(np.uint8)
    thick = cv2.morphologyEx(road, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11)))
    thin = road & cv2.bitwise_not(cv2.dilate(thick, np.ones((3, 3), np.uint8)))
    skel = morphological_skeleton(thin)
    if thick.any():
        dist_thick = cv2.distanceTransform(thick, cv2.DIST_L2, 3)
        dilated = cv2.dilate(dist_thick, np.ones((3, 3), np.float32))
        skel = skel | ((dist_thick >= dilated - 1e-4) & (dist_thick >= 2))
    radius = cv2.distanceTransform(road, cv2.DIST_L2, 3)
    return skel, radius


OFFSETS = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]


def trace_chains(skel):
    h, w = skel.shape
    ys, xs = np.where(skel)
    points = set(zip(ys.tolist(), xs.tolist()))
    if not points:
        return []
    degree = {}
    for y, x in points:
        degree[(y, x)] = sum((y + dy, x + dx) in points for dy, dx in OFFSETS)
    used = set()

    def edge(a, b):
        return (a, b) if a < b else (b, a)

    def walk(start, nxt):
        chain = [start, nxt]
        used.add(edge(start, nxt))
        prev, cur = start, nxt
        while degree.get(cur, 0) == 2:
            nxts = [(cur[0] + dy, cur[1] + dx) for dy, dx in OFFSETS]
            nxts = [p for p in nxts if p in points and p != prev]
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

    seeds = [p for p, d in degree.items() if d != 2] or ([next(iter(points))] if points else [])
    chains = []
    for seed in seeds:
        for dy, dx in OFFSETS:
            nb = (seed[0] + dy, seed[1] + dx)
            if nb in points and edge(seed, nb) not in used:
                chains.append(walk(seed, nb))
    # leftover loops
    for p in points:
        for dy, dx in OFFSETS:
            nb = (p[0] + dy, p[1] + dx)
            if nb in points and edge(p, nb) not in used:
                chains.append(walk(p, nb))
    return [c for c in chains if len(c) >= 6]


def chain_feature(chain, radius, epsilon):
    pts = np.array([[x, y] for y, x in chain], np.float32)
    approx = cv2.approxPolyDP(pts.reshape(-1, 1, 2), epsilon, False)
    coords = [pix_to_lnglat(float(x), float(y)) for x, y in approx.reshape(-1, 2)]
    if len(coords) < 2:
        return None
    med = float(np.median(radius))
    length = float(len(chain))
    if med >= 3.3 or (med >= 2.5 and length > 700):
        kind = "motorway"
    elif med >= 2.15 or (med >= 1.7 and length > 380):
        kind = "primary"
    elif med >= 1.45 or length > 180:
        kind = "secondary"
    else:
        kind = "minor"
    return {
        "type": "Feature",
        "properties": {"kind": kind, "width": round(med * 2, 2)},
        "geometry": {"type": "LineString", "coordinates": coords},
    }


def dump(name, features):
    path = os.path.join(OUT, name)
    with open(path, "w") as handle:
        json.dump({"type": "FeatureCollection", "features": features}, handle, separators=(",", ":"))
    print(name, len(features), os.path.getsize(path))
    return path


def main():
    os.makedirs(OUT, exist_ok=True)
    width = (X1 - X0 + 1) * 256
    height = (Y1 - Y0 + 1) * 256
    print("mosaic", width, height, "tiles", (X1 - X0 + 1) * (Y1 - Y0 + 1), flush=True)
    labels = np.zeros((height, width), np.uint8)
    tiles = [(x, y) for y in range(Y0, Y1 + 1) for x in range(X0, X1 + 1)]
    done = 0
    with ThreadPoolExecutor(max_workers=16) as pool:
        futures = {pool.submit(fetch, x, y): (x, y) for x, y in tiles}
        for future in as_completed(futures):
            x, y = futures[future]
            img = future.result()
            done += 1
            if img is not None:
                py = (y - Y0) * 256
                px = (x - X0) * 256
                labels[py:py + 256, px:px + 256] = classify(img)
            if done % 200 == 0:
                print("fetched", done, flush=True)
    print("class fractions", {k: round(float((labels == k).mean()), 4) for k in range(6)}, flush=True)

    water = remove_isolated(labels == WATER)
    land = remove_isolated(~water)
    water = ~land
    green = remove_isolated((labels == GREEN) & land)
    urban = remove_isolated((labels == URBAN) & land & ~green)
    sand = remove_isolated((labels == SAND) & land)
    road_raw = remove_isolated((labels == ROAD) & land)
    road = cv2.dilate(road_raw.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)

    print("polygons", flush=True)
    land_detail = contours_to_features(land, 0.85, 12, "land")
    land_far = contours_to_features(land, 4.5, 40, "land")
    green_detail = contours_to_features(green, 0.85, 10, "green")
    green_far = contours_to_features(green, 3.5, 30, "green")
    urban_detail = contours_to_features(urban, 0.85, 8, "urban")
    urban_far = contours_to_features(urban, 3.2, 24, "urban")
    sand_detail = contours_to_features(sand, 0.9, 12, "sand")

    print("roads", flush=True)
    skel, _radius_on_dilated = skeletonize(road)
    radius_map = cv2.distanceTransform(road_raw.astype(np.uint8), cv2.DIST_L2, 3)
    print("skeleton", int(skel.sum()), flush=True)
    chains = trace_chains(skel)
    # Join centreline ends that stop a few pixels short of each other.
    ends = []
    for index, chain in enumerate(chains):
        ends.append((chain[0], index))
        ends.append((chain[-1], index))
    cell = 8
    grid = {}
    for index, (point, chain_index) in enumerate(ends):
        grid.setdefault((point[0] // cell, point[1] // cell), []).append(index)
    joined = []
    used_join = set()
    for index, (p1, chain_a) in enumerate(ends):
        if index in used_join:
            continue
        cy, cx = p1[0] // cell, p1[1] // cell
        best = None
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                for other in grid.get((cy + dy, cx + dx), []):
                    if other <= index or ends[other][1] == chain_a:
                        continue
                    p2 = ends[other][0]
                    dist = abs(p1[0] - p2[0]) + abs(p1[1] - p2[1])
                    if 0 < dist <= 6 and (best is None or dist < best[0]):
                        best = (dist, other, p2)
        if best:
            used_join.add(index)
            used_join.add(best[1])
            joined.append([p1, best[2]])
    chains.extend(joined)
    roads = []
    for chain in chains:
        ys = [p[0] for p in chain]
        xs = [p[1] for p in chain]
        rad = radius_map[ys, xs]
        feature = chain_feature(chain, rad, 0.75)
        if feature:
            roads.append(feature)
    counts = {}
    for feature in roads:
        counts[feature["properties"]["kind"]] = counts.get(feature["properties"]["kind"], 0) + 1
    print("road classes", counts, "chains", len(roads))

    dump("land-detail.json", land_detail)
    dump("land-far.json", land_far)
    dump("green-detail.json", green_detail)
    dump("green-far.json", green_far)
    dump("urban-detail.json", urban_detail)
    dump("urban-far.json", urban_far)
    dump("sand.json", sand_detail)
    major = [f for f in roads if f["properties"]["kind"] in ("motorway", "primary")]
    minor = [f for f in roads if f["properties"]["kind"] in ("secondary", "minor")]
    dump("roads-major.json", major)
    dump("roads-minor.json", minor)

    # Alignment: rasterise the close geometry back and compare with the masks.
    score_h, score_w = height // 2, width // 2
    def rasterise(features, fill=True):
        canvas = np.zeros((score_h, score_w), np.uint8)
        for feature in features:
            rings = feature["geometry"]["coordinates"]
            if feature["geometry"]["type"] == "LineString":
                pts = np.array([[int(px_of(c) / 2), int(py_of(c) / 2)] for c in rings], np.int32)
                if len(pts) >= 2:
                    cv2.polylines(canvas, [pts], False, 1, 1)
                continue
            outer = np.array([[int(px_of(c) / 2), int(py_of(c) / 2)] for c in rings[0]], np.int32)
            cv2.fillPoly(canvas, [outer], 1)
            for hole in rings[1:]:
                pts = np.array([[int(px_of(c) / 2), int(py_of(c) / 2)] for c in hole], np.int32)
                cv2.fillPoly(canvas, [pts], 0)
        return canvas.astype(bool)

    def px_of(coord):
        lng, lat = coord
        nx = (lng + 180) / 360 * N
        return (nx - X0) * 256

    def py_of(coord):
        lng, lat = coord
        rad = math.radians(lat)
        ny = (1 - math.asinh(math.tan(rad)) / math.pi) / 2 * N
        return (ny - Y0) * 256

    land_r = rasterise(land_detail)
    land_s = cv2.resize(land.astype(np.uint8), (score_w, score_h), interpolation=cv2.INTER_NEAREST).astype(bool)
    water_s = ~land_s
    water_r = ~land_r
    inter = np.logical_and(water_s, water_r).sum()
    union = np.logical_or(water_s, water_r).sum()
    iou = inter / union if union else 0
    road_s = cv2.resize(road.astype(np.uint8), (score_w, score_h), interpolation=cv2.INTER_NEAREST).astype(bool)
    road_r = rasterise(roads)
    road_r = cv2.dilate(road_r.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    covered = np.logical_and(road_s, road_r).sum() / max(1, road_s.sum())
    # Streets, not the broad pale plazas: pixels whose road radius is under 5.
    radius_small = cv2.resize(radius_map, (score_w, score_h), interpolation=cv2.INTER_NEAREST)
    thin = road_s & (radius_small < 5)
    thin_covered = np.logical_and(thin, road_r).sum() / max(1, thin.sum())
    print(f"water IoU {iou:.4f}")
    print(f"road pixels covered {covered:.4f}")
    print(f"thin road pixels covered {thin_covered:.4f}")
    with open(os.path.join(OUT, "accuracy.json"), "w") as handle:
        json.dump({
            "waterIou": round(float(iou), 4),
            "roadCovered": round(float(covered), 4),
            "thinRoadCovered": round(float(thin_covered), 4),
            "zoom": Z,
        }, handle)

    preview = np.zeros((score_h, score_w, 3), np.uint8)
    preview[:] = (250, 220, 170)
    preview[land_r] = (230, 232, 234)
    cv2.imwrite("/tmp/vector-preview.png", preview)
    print("done")


if __name__ == "__main__":
    main()
