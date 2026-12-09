#!/usr/bin/env python3
"""Close-zoom surfaces from the zoom-16 day tiles.

Pale carriageways become road polygons. Dark blue-grey blocks become
buildings. Tan paint is rail, not road: it is reduced to a centre line.
"""

import json
import math
import os
import sys

import cv2
import numpy as np
from shapely.geometry import LineString, Polygon, box, mapping, shape
from shapely.geometry.polygon import orient
from shapely.ops import unary_union
from shapely.validation import make_valid

Z = 16
X0, X1 = 8143 * 4, 8176 * 4 + 3
Y0, Y1 = 8137 * 4, 8183 * 4 + 3
N = 1 << Z
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "vector")
CACHE = "/tmp/gtavi-tiles"
TILES_X = X1 - X0 + 1
TILES_Y = Y1 - Y0 + 1
DEG = 360.0 / (N * 256.0)


def mercator_lat(ny):
    return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * ny))))


def pix_to_lnglat(gx, gy):
    lng = (X0 + gx / 256.0) / N * 360.0 - 180.0
    lat = mercator_lat((Y0 + gy / 256.0) / N)
    return (round(lng, 6), round(lat, 6))


def classify(img):
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    hue = hsv[:, :, 0].astype(np.int16)
    sat = hsv[:, :, 1].astype(np.int16)
    val = hsv[:, :, 2].astype(np.int16)
    water = (hue > 85) & (hue < 115) & (sat > 80) & (val > 70)
    green = (hue > 45) & (hue < 95) & (sat > 30) & ~water
    rail = (hue < 40) & (sat > 32) & (sat < 110) & (val > 175) & ~water
    # Pale carriageways, including the narrower alleys. Dark blocks stay buildings.
    road = (sat < 36) & (val > 186) & ~rail & ~water & ~green
    building = (hue > 85) & (hue < 135) & (sat > 4) & (sat < 72) & (val > 110) & (val < 196) & ~road & ~rail & ~water & ~green
    return road, building, rail, green, water


def components(mask, min_area, max_area=None):
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), 8)
    keep = np.zeros_like(mask, np.uint8)
    for index in range(1, count):
        area = int(stats[index, cv2.CC_STAT_AREA])
        if area < min_area:
            continue
        if max_area is not None and area > max_area:
            continue
        keep[labels == index] = 1
    return keep


def mask_polygons(mask, gx0, gy0, min_area):
    contours, hierarchy = cv2.findContours((mask * 255).astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    polygons = []
    if hierarchy is None:
        return polygons
    hierarchy = hierarchy[0]
    for index, node in enumerate(hierarchy):
        _nxt, _prv, child, parent = node
        if parent != -1:
            continue
        if abs(cv2.contourArea(contours[index])) < min_area:
            continue
        shell = ring_of(contours[index], gx0, gy0)
        if shell is None:
            continue
        holes = []
        while child != -1:
            if abs(cv2.contourArea(contours[child])) >= min_area * 0.4:
                hole = ring_of(contours[child], gx0, gy0)
                if hole is not None:
                    holes.append(hole)
            child = hierarchy[child][0]
        poly = Polygon(shell, holes)
        if not poly.is_valid:
            poly = make_valid(poly)
        polygons.extend(flatten(poly))
    return polygons


def ring_of(contour, gx0, gy0):
    points = contour.reshape(-1, 2)
    if len(points) < 3:
        return None
    ring = [pix_to_lnglat(gx0 + float(x), gy0 + float(y)) for x, y in points]
    if ring[0] != ring[-1]:
        ring.append(ring[0])
    return ring if len(ring) >= 4 else None


def flatten(geom):
    if geom.is_empty:
        return []
    if geom.geom_type == "Polygon":
        return [geom]
    if geom.geom_type == "MultiPolygon":
        return [part for part in geom.geoms if not part.is_empty]
    if geom.geom_type == "GeometryCollection":
        out = []
        for part in geom.geoms:
            out.extend(flatten(part))
        return out
    return []


def skeleton(mask):
    image = (mask > 0).astype(np.uint8) * 255
    if cv2.countNonZero(image) == 0:
        return image
    element = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))
    skel = np.zeros_like(image)
    work = image
    for _ in range(48):
        if cv2.countNonZero(work) == 0:
            break
        eroded = cv2.erode(work, element)
        skel = cv2.bitwise_or(skel, cv2.subtract(work, cv2.dilate(eroded, element)))
        work = eroded
    return skel


OFFSETS = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]


def trace_chains(skel, min_len=24):
    ys, xs = np.where(skel > 0)
    points = set(zip(ys.tolist(), xs.tolist()))
    if not points:
        return []
    degree = {p: sum((p[0] + dy, p[1] + dx) in points for dy, dx in OFFSETS) for p in points}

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
    for point in list(points):
        for dy, dx in OFFSETS:
            nb = (point[0] + dy, point[1] + dx)
            if nb in points and edge(point, nb) not in used:
                chains.append(walk(point, nb))
    return [chain for chain in chains if len(chain) >= min_len]


def zhang_suen(img0):
    """One-pixel skeleton. The cross-element peel leaves diagonal corridors broken."""
    img = (img0 > 0).astype(np.uint8).copy()
    changed = True
    iterations = 0
    while changed and iterations < 600:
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


def component_chains(mask):
    """Centre line of one tan corridor. A small close fills the gaps between adjacent tracks."""
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15))
    closed = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
    return trace_chains(zhang_suen(closed) * 255, min_len=8)


def rail_features(skel, gx0, gy0, y0, y1):
    lines = []
    ticks = []
    for chain in trace_chains(skel):
        # chain points are (row, column)
        kept = [(p[1], p[0]) for p in chain if y0 <= p[0] < y1]
        if len(kept) < 20:
            continue
        coords = [pix_to_lnglat(gx0 + x, gy0 + y) for x, y in kept[::2]]
        if len(coords) >= 2:
            lines.append(coords)
        for index in range(8, len(kept) - 8, 18):
            x, y = kept[index]
            x0, y0p = kept[index - 6]
            dx, dy = x - x0, y - y0p
            length = math.hypot(dx, dy) or 1
            side_x, side_y = -dy / length * 3.2, dx / length * 3.2
            ticks.append([
                pix_to_lnglat(gx0 + x - side_x, gy0 + y - side_y),
                pix_to_lnglat(gx0 + x + side_x, gy0 + y + side_y),
            ])
    return lines, ticks


def clean_ring(coords):
    cleaned = []
    for lng, lat in coords:
        point = (round(float(lng), 6), round(float(lat), 6))
        if not cleaned or point != cleaned[-1]:
            cleaned.append(point)
    if len(cleaned) >= 2 and cleaned[0] != cleaned[-1]:
        cleaned.append(cleaned[0])
    return cleaned if len(cleaned) >= 4 else None


def dump_polys(geoms, name, kind):
    features = []
    for geom in geoms:
        for poly in flatten(geom):
            if poly.area < (DEG * 4) ** 2:
                continue
            shell = clean_ring(poly.exterior.coords)
            if shell is None:
                continue
            holes = []
            for hole in poly.interiors:
                ring = clean_ring(hole.coords)
                if ring is not None:
                    holes.append(ring)
            poly = orient(Polygon(shell, holes), sign=1.0)
            shell = clean_ring(poly.exterior.coords)
            if shell is None:
                continue
            holes = []
            for hole in poly.interiors:
                ring = clean_ring(hole.coords)
                if ring is not None:
                    holes.append(ring)
            features.append({
                "type": "Feature",
                "properties": {"kind": kind},
                "geometry": {"type": "Polygon", "coordinates": [shell, *holes]},
            })
    path = os.path.join(OUT, name)
    with open(path, "w") as handle:
        json.dump({"type": "FeatureCollection", "features": features}, handle, separators=(",", ":"))
    print(name, len(features), os.path.getsize(path), flush=True)


def dump_lines(lines, name, kind):
    features = [{
        "type": "Feature",
        "properties": {"kind": kind},
        "geometry": {"type": "LineString", "coordinates": line},
    } for line in lines if len(line) >= 2]
    path = os.path.join(OUT, name)
    with open(path, "w") as handle:
        json.dump({"type": "FeatureCollection", "features": features}, handle, separators=(",", ":"))
    print(name, len(features), os.path.getsize(path), flush=True)


def main(roads_only=False):
    rows = 4
    road_parts = []
    building_parts = []
    rail_lines = []
    rail_ticks = []
    tol = DEG * 0.9
    for row0 in range(0, TILES_Y, rows):
        row1 = min(TILES_Y, row0 + rows)
        src0 = max(0, row0 - 1)
        src1 = min(TILES_Y, row1 + 1)
        height = (src1 - src0) * 256
        width = TILES_X * 256
        mosaic = np.zeros((height, width, 3), np.uint8)
        for ty in range(src0, src1):
            py = (ty - src0) * 256
            for tx in range(TILES_X):
                path = os.path.join(CACHE, f"{Z}_{X0 + tx}_{Y0 + ty}.jpg")
                image = cv2.imread(path) if os.path.exists(path) else None
                if image is not None:
                    mosaic[py:py + 256, tx * 256:(tx + 1) * 256] = image
        road, building, rail, _green, _water = classify(mosaic)
        road = cv2.morphologyEx(road.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((2, 2), np.uint8))
        road = components(road, 10)
        if not roads_only:
            building = cv2.morphologyEx(building.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((2, 2), np.uint8))
            building = components(building, 28)
        else:
            building = np.zeros_like(road)
        own0 = (row0 - src0) * 256
        own1 = (row1 - src0) * 256
        gy0 = src0 * 256
        road_owned = np.zeros_like(road)
        bldg_owned = np.zeros_like(building)
        road_owned[own0:own1] = road[own0:own1]
        bldg_owned[own0:own1] = building[own0:own1]
        road_geoms = mask_polygons(road_owned, 0, gy0, 10)
        bldg_geoms = mask_polygons(bldg_owned, 0, gy0, 28)
        if road_geoms:
            road_parts.append(unary_union(road_geoms).simplify(tol, preserve_topology=True))
        if bldg_geoms:
            building_parts.append(unary_union(bldg_geoms).simplify(tol, preserve_topology=True))
        print("strip", row0, "roads", len(road_geoms), "buildings", len(bldg_geoms), flush=True)
        del mosaic, road, building, rail
    print("union", len(road_parts), len(building_parts), flush=True)
    # Keep each strip's roads. A single union of the whole island collapses
    # the carriageway network and drops streets.
    buildings = unary_union(building_parts).simplify(tol, preserve_topology=True) if building_parts else Polygon()
    if not buildings.is_valid:
        buildings = make_valid(buildings)
    dump_polys(road_parts, "roads-surface.json", "road")
    if not roads_only:
        dump_polys([buildings], "buildings.json", "building")
    print("done", flush=True)


def line_metres(coords):
    return sum(math.hypot(a[0] - b[0], a[1] - b[1]) for a, b in zip(coords, coords[1:])) * 111320.0


def drop_short_rail(lines, ticks, minimum=150.0):
    """Drop rail scraps under about 150 m, including the stray helipad ties.

    A short piece stays only when it joins a longer run, so the yard line
    does not open a gap where two long parts meet.
    """
    long_lines = [line for line in lines if line_metres(line) >= minimum]
    if not long_lines:
        return [], []
    cell = 40.0 / 111320.0
    buckets = {}
    for line in long_lines:
        for lng, lat in line[::2]:
            buckets.setdefault((int(lng / cell), int(lat / cell)), []).append((lng, lat))

    def near_long(lng, lat, tol=32.0 / 111320.0):
        cx, cy = int(lng / cell), int(lat / cell)
        for ix in range(cx - 1, cx + 2):
            for iy in range(cy - 1, cy + 2):
                for point in buckets.get((ix, iy), ()):
                    if math.hypot(point[0] - lng, point[1] - lat) <= tol:
                        return True
        return False

    kept = list(long_lines)
    for line in lines:
        if line_metres(line) >= minimum or line_metres(line) < 40:
            continue
        if near_long(*line[0]) and near_long(*line[-1]):
            kept.append(line)
    # Rebuild the vertex index so ties follow the lines we actually kept.
    buckets = {}
    for line in kept:
        for lng, lat in line[::3]:
            buckets.setdefault((int(lng / cell), int(lat / cell)), []).append((lng, lat))
    kept_ticks = [tick for tick in ticks if near_long(*tick[0], tol=22.0 / 111320.0)]
    return kept, kept_ticks


def trace_rail():
    """Rail centre-lines, and tan causeways folded into the road-surface polygons.

    A tan band beside buildings is a rail yard: one grey centre line with ties.
    The same tan paint beside grass (the Keys causeway) is a road, not a railway.
    """
    rows = 4
    rail_lines = []
    rail_ticks = []
    causeway_parts = []
    tol = DEG * 1.3
    ring_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (31, 31))
    for row0 in range(0, TILES_Y, rows):
        row1 = min(TILES_Y, row0 + rows)
        src0 = max(0, row0 - 1)
        src1 = min(TILES_Y, row1 + 1)
        height = (src1 - src0) * 256
        width = TILES_X * 256
        mosaic = np.zeros((height, width, 3), np.uint8)
        for ty in range(src0, src1):
            py = (ty - src0) * 256
            for tx in range(TILES_X):
                path = os.path.join(CACHE, f"{Z}_{X0 + tx}_{Y0 + ty}.jpg")
                image = cv2.imread(path) if os.path.exists(path) else None
                if image is not None:
                    mosaic[py:py + 256, tx * 256:(tx + 1) * 256] = image
        _road, building, rail, green, water = classify(mosaic)
        own0 = (row0 - src0) * 256
        own1 = (row1 - src0) * 256
        gy0 = src0 * 256
        count, labels, stats, _ = cv2.connectedComponentsWithStats(rail.astype(np.uint8), 8)
        causeway = np.zeros(rail.shape, np.uint8)
        strip_lines = 0
        for index in range(1, count):
            area = int(stats[index, cv2.CC_STAT_AREA])
            if area < 400:
                continue
            x, y, w, h, _area = [int(v) for v in stats[index]]
            pad = 24
            x0, y0 = max(0, x - pad), max(0, y - pad)
            x1, y1 = min(width, x + w + pad), min(height, y + h + pad)
            local = labels[y0:y1, x0:x1] == index
            ring = cv2.dilate(local.astype(np.uint8), ring_kernel).astype(bool) & ~local
            total = max(1, int(ring.sum()))
            buildings_near = int((ring & building[y0:y1, x0:x1]).sum()) / total
            grass_near = int((ring & (green[y0:y1, x0:x1] | water[y0:y1, x0:x1])).sum()) / total
            if buildings_near < 0.05 and grass_near > 0.35:
                rows_idx, cols_idx = np.where(local)
                causeway[rows_idx + y0, cols_idx + x0] = 1
                continue
            for chain in component_chains(local.astype(np.uint8)):
                # chain points are (row, column) inside the padded window
                kept = []
                for row, col in chain:
                    global_row = y0 + row
                    if own0 <= global_row < own1:
                        kept.append((x0 + col, global_row))
                if len(kept) < 12:
                    continue
                coords = [pix_to_lnglat(col, gy0 + row) for col, row in kept[::2]]
                if len(coords) >= 2:
                    rail_lines.append(coords)
                    strip_lines += 1
                for step in range(6, len(kept) - 6, 16):
                    col, row = kept[step]
                    col0, row0p = kept[step - 5]
                    dx, dy = col - col0, row - row0p
                    length = math.hypot(dx, dy) or 1
                    side_x, side_y = -dy / length * 5.5, dx / length * 5.5
                    rail_ticks.append([
                        pix_to_lnglat(col - side_x, gy0 + row - side_y),
                        pix_to_lnglat(col + side_x, gy0 + row + side_y),
                    ])
        owned = np.zeros_like(causeway)
        owned[own0:own1] = causeway[own0:own1]
        geoms = mask_polygons(owned, 0, gy0, 80)
        if geoms:
            causeway_parts.append(unary_union(geoms).simplify(tol, preserve_topology=True))
        print("strip", row0, "rail", strip_lines, "causeway", len(geoms), flush=True)
        del mosaic
    rail_lines, rail_ticks = drop_short_rail(rail_lines, rail_ticks)
    dump_lines(rail_lines, "rail.json", "rail")
    dump_lines(rail_ticks, "rail-ticks.json", "tick")
    if causeway_parts:
        extra = unary_union(causeway_parts)
        if not extra.is_valid:
            extra = make_valid(extra)
        roads_path = os.path.join(OUT, "roads-surface.json")
        with open(roads_path) as handle:
            existing = json.load(handle)
        geoms = []
        for feature in existing["features"]:
            try:
                poly = make_valid(shape(feature["geometry"]))
            except Exception:
                continue
            if not poly.is_empty:
                geoms.append(poly)
        geoms.append(extra)
        merged = unary_union(geoms)
        if not merged.is_valid:
            merged = make_valid(merged)
        dump_polys([merged], "roads-surface.json", "road")
    print("rail done", len(rail_lines), len(rail_ticks), flush=True)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--rail-only":
        trace_rail()
    elif len(sys.argv) > 1 and sys.argv[1] == "--roads-only":
        main(roads_only=True)
    else:
        main()
