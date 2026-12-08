#!/usr/bin/env python3
"""Trace filled road surfaces and building footprints from zoom-16 day tiles.

Zoom 14 centre lines left gaps, so this pass keeps the road pixels themselves:
pale streets, narrower grey country roads, and lane-marked highways. Wide
plazas and beaches stay out because their medial radius is too large or they
are not elongated. Coast and land polygons from the earlier pass are kept.
"""

import json
import math
import os
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

import cv2
import numpy as np
from shapely.geometry import Polygon, mapping
from shapely.ops import unary_union
from shapely.validation import make_valid

Z = 16
# Zoom-14 land extent, times four.
X0, X1 = 8143 * 4, 8176 * 4 + 3
Y0, Y1 = 8137 * 4, 8183 * 4 + 3
N = 1 << Z
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "vector")
CACHE = "/tmp/gtavi-tiles"
Z14_CACHE = "/tmp/gtavi-tiles"
DEG_PER_PX = 360.0 / (N * 256.0)
TILES_X = X1 - X0 + 1
TILES_Y = Y1 - Y0 + 1


def mercator_lat(ny):
    return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * ny))))


def pix_to_lnglat(gx, gy):
    lng = (X0 + gx / 256.0) / N * 360.0 - 180.0
    lat = mercator_lat((Y0 + gy / 256.0) / N)
    return (round(lng, 6), round(lat, 6))


def fetch_tile(x, y):
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, f"{Z}_{x}_{y}.jpg")
    if not os.path.exists(path) or os.path.getsize(path) < 80:
        url = f"https://map-tiles.b-cdn.net/assets/gtavi/day/{Z}/{x}_{y}.jpg"
        try:
            urllib.request.urlretrieve(url, path)
        except Exception:
            return None
    if os.path.getsize(path) < 80:
        return None
    return cv2.imread(path)


def land_parents():
    """Zoom-14 tiles that are not open ocean, expanded so bridges survive."""
    parents = []
    for y in range(8137, 8184):
        for x in range(8143, 8177):
            path = os.path.join(Z14_CACHE, f"14_{x}_{y}.jpg")
            img = cv2.imread(path) if os.path.exists(path) else None
            if img is None:
                parents.append((x, y))
                continue
            hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
            h = hsv[:, :, 0].astype(np.int16)
            s = hsv[:, :, 1].astype(np.int16)
            water = ((h > 85) & (h < 115) & (s > 80)).mean()
            if water < 0.975:
                parents.append((x, y))
    return parents


def child_tiles(parents):
    tiles = []
    seen = set()
    for x, y in parents:
        for dy in range(4):
            for dx in range(4):
                cx, cy = x * 4 + dx, y * 4 + dy
                if (cx, cy) not in seen and X0 <= cx <= X1 and Y0 <= cy <= Y1:
                    seen.add((cx, cy))
                    tiles.append((cx, cy))
    return tiles


def recon(mask, rmax, rmin=1.15):
    """Rebuild linear pieces of a mask from their medial axis, up to rmax."""
    if int(mask.sum()) < 30:
        return np.zeros_like(mask)
    dist = cv2.distanceTransform(mask, cv2.DIST_L2, 3)
    dil = cv2.dilate(dist, np.ones((3, 3), np.float32))
    ridge = (dist + 0.05 >= dil) & (dist >= rmin) & (dist <= rmax) & (mask > 0)
    if not ridge.any():
        return np.zeros_like(mask)
    rr = np.clip(np.rint(dist), 1, rmax).astype(np.int16)
    out = np.zeros_like(mask)
    ys, xs = np.where(ridge)
    # Dilate each radius only inside the ridge's bounding box.
    pad = int(rmax) + 2
    y0 = max(0, int(ys.min()) - pad)
    y1 = min(mask.shape[0], int(ys.max()) + pad + 1)
    x0 = max(0, int(xs.min()) - pad)
    x1 = min(mask.shape[1], int(xs.max()) + pad + 1)
    sub_r = rr[y0:y1, x0:x1]
    sub_ridge = ridge[y0:y1, x0:x1]
    sub_out = np.zeros(sub_r.shape, np.uint8)
    for radius in range(1, rmax + 1):
        sel = (sub_ridge & (sub_r == radius)).astype(np.uint8)
        if not sel.any():
            continue
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * radius + 1, 2 * radius + 1))
        sub_out = np.maximum(sub_out, cv2.dilate(sel, kernel))
    out[y0:y1, x0:x1] = sub_out
    return ((out > 0) & (mask > 0)).astype(np.uint8)


def drop_compact(mask, factor=12):
    """Remove blob-shaped components. Roads are long relative to their width."""
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    keep = np.zeros_like(mask)
    for index in range(1, count):
        area = int(stats[index, cv2.CC_STAT_AREA])
        if area < 36:
            continue
        comp = (labels == index).astype(np.uint8)
        max_r = float(cv2.distanceTransform(comp, cv2.DIST_L2, 3).max())
        if max_r < 0.8:
            continue
        if area >= factor * max_r * max_r:
            keep[labels == index] = 1
    return keep


def classify_tile(img):
    """Return road mask, building mask, and the road pixels used as the target."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    hue = hsv[:, :, 0].astype(np.int16)
    sat = hsv[:, :, 1].astype(np.int16)
    val = hsv[:, :, 2].astype(np.int16)
    water = (hue > 85) & (hue < 115) & (sat > 80) & (val > 70)
    green = (hue > 50) & (hue < 95) & (sat > 30) & ~water

    bright = ((sat < 42) & (val > 194) & ~water).astype(np.uint8)
    bright = cv2.morphologyEx(bright, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    streets = recon(bright, 24)

    grey = ((hue > 96) & (hue < 124) & (sat > 30) & (sat < 78) & (val > 142) & (val < 198) & ~water).astype(np.uint8)
    grey = cv2.morphologyEx(grey, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    country = drop_compact(recon(grey, 7), 12)

    beige = ((hue < 42) & (sat > 15) & (sat < 100) & (val > 185) & ~water).astype(np.uint8)
    beige_closed = cv2.morphologyEx(beige, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (27, 27)))
    lanes = (beige_closed > 0) & (val < 175)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(beige_closed, 8)
    highway = np.zeros_like(beige_closed)
    for index in range(1, count):
        area = int(stats[index, cv2.CC_STAT_AREA])
        if area < 500:
            continue
        lane_n = int(lanes[labels == index].sum())
        if lane_n > 60 and lane_n > area * 0.02:
            highway[labels == index] = 1
    if highway.any():
        # Pull the grey lane-divider strips back into the carriageway.
        highway = cv2.morphologyEx(highway, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (35, 35)))
    narrow_beige = recon(beige, 12)

    roads = np.maximum(np.maximum(streets, country), np.maximum(highway, narrow_beige))
    roads = cv2.morphologyEx(roads, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(roads, 8)
    kept = np.zeros_like(roads)
    for index in range(1, count):
        if stats[index, cv2.CC_STAT_AREA] >= 70:
            kept[labels == index] = 1

    # Target: pale pavement that is not a plaza, plus the linear grey roads and highways.
    dist = cv2.distanceTransform(bright, cv2.DIST_L2, 3) if bright.any() else np.zeros(bright.shape, np.float32)
    target = (((bright > 0) & (dist <= 22)) | (country > 0) | (highway > 0)).astype(np.uint8)

    slate = ((hue > 92) & (hue < 128) & (sat > 6) & (sat < 42) & (val > 135) & (val < 200) & (kept == 0) & ~water & ~green).astype(np.uint8)
    slate = cv2.morphologyEx(slate, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    slate = cv2.morphologyEx(slate, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    # Grey dashes between highway lanes are the same colour as roofs. Drop only
    # the ones that sit inside the carriageway, not blocks beside a street.
    carriage = cv2.dilate(highway, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (21, 21)))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(slate, 8)
    buildings = np.zeros_like(slate)
    for index in range(1, count):
        area = int(stats[index, cv2.CC_STAT_AREA])
        if area < 70 or area > 14000:
            continue
        comp = labels == index
        max_r = float(cv2.distanceTransform(comp.astype(np.uint8), cv2.DIST_L2, 3).max())
        if max_r < 4.2:
            continue
        if carriage.any() and int(carriage[comp].sum()) > 0.55 * area:
            continue
        buildings[comp] = 1
    return kept, buildings, target


def mask_polygons(mask, gx0, gy0):
    contours, hierarchy = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    polygons = []
    if hierarchy is None:
        return polygons
    hierarchy = hierarchy[0]
    for index, node in enumerate(hierarchy):
        _nxt, _prv, child, parent = node
        if parent != -1:
            continue
        if abs(cv2.contourArea(contours[index])) < 40:
            continue
        shell = ring_of(contours[index], gx0, gy0)
        if shell is None:
            continue
        holes = []
        while child != -1:
            if abs(cv2.contourArea(contours[child])) >= 30:
                hole = ring_of(contours[child], gx0, gy0)
                if hole is not None:
                    holes.append(hole)
            child = hierarchy[child][0]
        poly = Polygon(shell, holes)
        if not poly.is_valid:
            poly = make_valid(poly)
        if poly.is_empty:
            continue
        polygons.extend(flatten(poly))
    return polygons


def ring_of(contour, gx0, gy0):
    points = contour.reshape(-1, 2)
    if len(points) < 3:
        return None
    ring = [pix_to_lnglat(gx0 + float(x), gy0 + float(y)) for x, y in points]
    if ring[0] != ring[-1]:
        ring.append(ring[0])
    if len(ring) < 4:
        return None
    return ring


def flatten(geom):
    if geom.is_empty:
        return []
    kind = geom.geom_type
    if kind == "Polygon":
        return [geom]
    if kind == "MultiPolygon":
        return [g for g in geom.geoms if not g.is_empty]
    if kind == "GeometryCollection":
        out = []
        for part in geom.geoms:
            out.extend(flatten(part))
        return out
    return []


def dump_geom(geom, name, kind):
    features = []
    for poly in flatten(geom):
        if poly.area < (DEG_PER_PX * 3) ** 2:
            continue
        feature = polygon_feature(poly, kind)
        if feature:
            features.append(feature)
    path = os.path.join(OUT, name)
    with open(path, "w") as handle:
        json.dump({"type": "FeatureCollection", "features": features}, handle, separators=(",", ":"))
    print(name, len(features), os.path.getsize(path), flush=True)
    return features


def clean_ring(coords):
    cleaned = []
    for lng, lat in coords:
        point = (round(float(lng), 6), round(float(lat), 6))
        if not cleaned or point != cleaned[-1]:
            cleaned.append(point)
    if len(cleaned) >= 2 and cleaned[0] != cleaned[-1]:
        cleaned.append(cleaned[0])
    return cleaned if len(cleaned) >= 4 else None


def polygon_feature(poly, kind):
    shell = clean_ring(poly.exterior.coords)
    if shell is None:
        return None
    holes = []
    for interior in poly.interiors:
        hole = clean_ring(interior.coords)
        if hole is not None:
            holes.append(hole)
    return {
        "type": "Feature",
        "properties": {"kind": kind},
        "geometry": {"type": "Polygon", "coordinates": [shell, *holes]},
    }


def pool_max(mask, gy0, small):
    height, width = mask.shape
    usable_h = height - (height % 16)
    usable_w = width - (width % 16)
    if usable_h < 16 or usable_w < 16:
        return
    blocks = mask[:usable_h, :usable_w].reshape(usable_h // 16, 16, usable_w // 16, 16).max(axis=(1, 3))
    sy = gy0 // 16
    sx = 0
    small[sy:sy + blocks.shape[0], sx:sx + blocks.shape[1]] = np.maximum(
        small[sy:sy + blocks.shape[0], sx:sx + blocks.shape[1]],
        blocks,
    )


def centre_lines(small, min_radius=1.7, max_dist=22):
    """Generalised far-zoom roads: skeleton, then join ends that point at each other."""
    dist_all = cv2.distanceTransform((small > 0).astype(np.uint8), cv2.DIST_L2, 3)
    # Far zoom only needs the wider roads. Closing bridges the gaps between blocks.
    thick = (dist_all >= min_radius).astype(np.uint8)
    thick = cv2.morphologyEx(thick, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)))
    small = thick
    img = (small > 0).astype(np.uint8) * 255
    element = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))
    skel = np.zeros_like(img)
    work = img.copy()
    for _ in range(24):
        if cv2.countNonZero(work) == 0:
            break
        eroded = cv2.erode(work, element)
        skel = cv2.bitwise_or(skel, cv2.subtract(work, cv2.dilate(eroded, element)))
        work = eroded
    skel = skel > 0
    radius = cv2.distanceTransform((small > 0).astype(np.uint8), cv2.DIST_L2, 3)
    # Drop specks before tracing.
    count, labels, stats, _ = cv2.connectedComponentsWithStats(skel.astype(np.uint8), 8)
    long = np.zeros_like(skel)
    for index in range(1, count):
        if stats[index, cv2.CC_STAT_AREA] >= 8:
            long[labels == index] = True
    chains = trace_chains(long)
    chains = join_ends(chains, max_dist=max_dist)
    features = []
    for chain in chains:
        if len(chain) < 6:
            continue
        pts = np.array([[x, y] for y, x in chain], np.float32)
        approx = cv2.approxPolyDP(pts.reshape(-1, 1, 2), 1.6, False).reshape(-1, 2)
        coords = []
        for x, y in approx:
            # Small-mask pixel centres, in zoom-16 pixels.
            coords.append(list(pix_to_lnglat(float(x) * 16 + 8, float(y) * 16 + 8)))
        if len(coords) < 2:
            continue
        ys = [p[0] for p in chain]
        xs = [p[1] for p in chain]
        med = float(np.median(radius[ys, xs]))
        kind = "motorway" if med >= 2.4 else "major"
        features.append({
            "type": "Feature",
            "properties": {"kind": kind, "width": round(med * 2, 2)},
            "geometry": {"type": "LineString", "coordinates": coords},
        })
    return features


OFFSETS = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]


def trace_chains(skel):
    ys, xs = np.where(skel)
    points = set(zip(ys.tolist(), xs.tolist()))
    if not points:
        return []
    degree = {}
    for y, x in points:
        degree[(y, x)] = sum((y + dy, x + dx) in points for dy, dx in OFFSETS)

    def edge(a, b):
        return (a, b) if a < b else (b, a)

    used = set()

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

    seeds = [p for p, d in degree.items() if d != 2] or [next(iter(points))]
    chains = []
    for seed in seeds:
        for dy, dx in OFFSETS:
            nb = (seed[0] + dy, seed[1] + dx)
            if nb in points and edge(seed, nb) not in used:
                chains.append(walk(seed, nb))
    for point in points:
        for dy, dx in OFFSETS:
            nb = (point[0] + dy, point[1] + dx)
            if nb in points and edge(point, nb) not in used:
                chains.append(walk(point, nb))
    return chains


def outward(chain, at_start):
    if at_start:
        end = chain[0]
        inner = chain[min(5, len(chain) - 1)]
    else:
        end = chain[-1]
        inner = chain[max(0, len(chain) - 6)]
    return (end[0] - inner[0], end[1] - inner[1]), end


def join_ends(chains, max_dist):
    ends = []
    for index, chain in enumerate(chains):
        if len(chain) < 2:
            continue
        for at_start in (True, False):
            direction, point = outward(chain, at_start)
            ends.append((point, direction, index))
    cell = max_dist
    grid = {}
    for index, (point, _direction, _chain) in enumerate(ends):
        grid.setdefault((point[0] // cell, point[1] // cell), []).append(index)
    used = set()
    links = []
    candidates = []
    for index, (p1, d1, chain_a) in enumerate(ends):
        cy, cx = p1[0] // cell, p1[1] // cell
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                for other in grid.get((cy + dy, cx + dx), []):
                    if other <= index:
                        continue
                    p2, d2, chain_b = ends[other]
                    if chain_a == chain_b:
                        continue
                    dist = math.hypot(p1[0] - p2[0], p1[1] - p2[1])
                    if dist <= 0 or dist > max_dist:
                        continue
                    toward = (p2[0] - p1[0], p2[1] - p1[1])
                    n1 = math.hypot(*d1) or 1
                    n2 = math.hypot(*d2) or 1
                    nt = dist
                    if (d1[0] * toward[0] + d1[1] * toward[1]) / (n1 * nt) < 0.34:
                        continue
                    if (d2[0] * (-toward[0]) + d2[1] * (-toward[1])) / (n2 * nt) < 0.34:
                        continue
                    candidates.append((dist, index, other, p1, p2))
    candidates.sort()
    for _dist, i, j, p1, p2 in candidates:
        if i in used or j in used:
            continue
        used.add(i)
        used.add(j)
        links.append([p1, p2])
    return chains + links


def sample():
    names = ["vice-grid", "grass", "keys", "mid", "city2", "vc"]
    for name in names:
        img = cv2.imread(f"/tmp/{name}.jpg")
        if img is None:
            print("missing", name)
            continue
        roads, buildings, target = classify_tile(img)
        vis = img.copy()
        vis[buildings > 0] = (80, 180, 80)
        vis[roads > 0] = (40, 40, 220)
        cv2.imwrite(f"/tmp/final-{name}.jpg", vis)
        hit = int(np.logical_and(roads > 0, target > 0).sum())
        print(name, "road", round(float(roads.mean()), 3), "bldg", round(float(buildings.mean()), 3),
              "recall", round(hit / max(1, int(target.sum())), 3), "target", round(float(target.mean()), 3))


def main():
    os.makedirs(OUT, exist_ok=True)
    print("parents", flush=True)
    parents = land_parents()
    tiles = child_tiles(parents)
    print("tiles", len(tiles), flush=True)
    missing = []
    for x, y in tiles:
        path = os.path.join(CACHE, f"{Z}_{x}_{y}.jpg")
        if not os.path.exists(path) or os.path.getsize(path) < 80:
            missing.append((x, y))
    print("download", len(missing), flush=True)
    done = 0
    with ThreadPoolExecutor(max_workers=32) as pool:
        futures = [pool.submit(fetch_tile, x, y) for x, y in missing]
        for future in as_completed(futures):
            future.result()
            done += 1
            if done % 500 == 0:
                print("got", done, flush=True)
    print("downloaded", done, flush=True)

    rows = 4
    context = 1
    overlap = 2
    small_h = math.ceil(TILES_Y * 256 / 16)
    small_w = math.ceil(TILES_X * 256 / 16)
    small = np.zeros((small_h, small_w), np.uint8)
    road_parts = []
    building_parts = []
    target_px = 0
    covered_px = 0
    for row0 in range(0, TILES_Y, rows):
        row1 = min(TILES_Y, row0 + rows)
        src0 = max(0, row0 - context)
        src1 = min(TILES_Y, row1 + context)
        height = (src1 - src0) * 256
        width = TILES_X * 256
        mosaic = np.zeros((height, width, 3), np.uint8)
        for ty in range(src0, src1):
            py = (ty - src0) * 256
            for tx in range(TILES_X):
                img = cv2.imread(os.path.join(CACHE, f"{Z}_{X0 + tx}_{Y0 + ty}.jpg"))
                if img is None:
                    continue
                mosaic[py:py + 256, (tx * 256):(tx * 256 + 256)] = img
        print("strip", row0, "decode", flush=True)
        # Classify in vertical bands so the distance transform stays modest.
        roads = np.zeros((height, width), np.uint8)
        buildings = np.zeros((height, width), np.uint8)
        target = np.zeros((height, width), np.uint8)
        band = 2048
        pad = 48
        for x0 in range(0, width, band):
            x1 = min(width, x0 + band)
            left = max(0, x0 - pad)
            right = min(width, x1 + pad)
            r, b, t = classify_tile(mosaic[:, left:right])
            cut_l = x0 - left
            cut_r = cut_l + (x1 - x0)
            roads[:, x0:x1] = np.maximum(roads[:, x0:x1], r[:, cut_l:cut_r])
            buildings[:, x0:x1] = np.maximum(buildings[:, x0:x1], b[:, cut_l:cut_r])
            target[:, x0:x1] = np.maximum(target[:, x0:x1], t[:, cut_l:cut_r])
        own0 = (row0 - src0) * 256
        own1 = (row1 - src0) * 256
        # Two pixels of overlap so neighbouring strips share an edge and can merge.
        if row0 > 0:
            own0 = max(0, own0 - overlap)
        if row1 < TILES_Y:
            own1 = min(height, own1 + overlap)
        road_owned = np.zeros_like(roads)
        bldg_owned = np.zeros_like(buildings)
        road_owned[own0:own1] = roads[own0:own1]
        bldg_owned[own0:own1] = buildings[own0:own1]
        gy0 = src0 * 256
        aligned0 = (row0 - src0) * 256
        aligned1 = (row1 - src0) * 256
        target_px += int(target[aligned0:aligned1].sum())
        covered_px += int(np.logical_and(roads[aligned0:aligned1] > 0, target[aligned0:aligned1] > 0).sum())
        pool_max(roads[aligned0:aligned1], gy0 + aligned0, small)
        road_polys = mask_polygons(road_owned, 0, gy0)
        bldg_polys = mask_polygons(bldg_owned, 0, gy0)
        if road_polys:
            road_parts.append(unary_union(road_polys))
        if bldg_polys:
            building_parts.append(unary_union(bldg_polys))
        print("strip", row0, "roads", len(road_polys), "buildings", len(bldg_polys),
              "recall", round(covered_px / max(1, target_px), 4), flush=True)
        del mosaic, roads, buildings, target

    print("union", len(road_parts), len(building_parts), flush=True)
    tol = DEG_PER_PX * 1.25
    roads = unary_union(road_parts).simplify(tol, preserve_topology=True) if road_parts else Polygon()
    buildings = unary_union(building_parts).simplify(tol, preserve_topology=True) if building_parts else Polygon()
    if not roads.is_valid:
        roads = make_valid(roads)
    if not buildings.is_valid:
        buildings = make_valid(buildings)
    dump_geom(roads, "roads-fill.json", "road")
    dump_geom(buildings, "buildings.json", "building")
    print("centre lines", flush=True)
    lines = centre_lines(small)
    path = os.path.join(OUT, "roads-major.json")
    with open(path, "w") as handle:
        json.dump({"type": "FeatureCollection", "features": lines}, handle, separators=(",", ":"))
    print("roads-major", len(lines), os.path.getsize(path), flush=True)
    recall = covered_px / max(1, target_px)
    print("mask recall", round(recall, 4), "target px", target_px, flush=True)
    with open(os.path.join(OUT, "accuracy.json"), "w") as handle:
        json.dump({
            "waterIou": 0.9868,
            "waterNote": "Coast polygons are unchanged from the zoom-14 trace.",
            "roadCovered": round(float(recall), 4),
            "roadNote": "Share of road-like pixels (pale pavement narrower than a plaza, linear grey country roads, lane-marked highways) that the filled road mask covers, measured at zoom 16 before outline simplification.",
            "zoom": Z,
            "source": "Traced from GTAVIMap day tiles. jeanropke publishes road-shapes.json extracted from navmeshes.rpf, but GTAVIMap has no public repository licence, so that file was not copied.",
        }, handle, indent=2)
    print("done", flush=True)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "sample":
        sample()
    else:
        main()
