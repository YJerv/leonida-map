#!/usr/bin/env python3
"""Classify GTAVIMap roads by the carriageway width painted on the zoom-16 tiles.

Each chain is sampled across its direction. The median run of road-coloured
pixels is the width. Yellow multi-lane paint marks a freeway. Short stubs do
not inherit a wide road they merely touch, and a chain keeps one class so the
colour does not flicker along it.
"""

import json
import math
import os
from collections import Counter

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROADS = os.path.join(ROOT, "data", "vector", "roads.json")
CACHE = "/tmp/gtavi-tiles"
X0, Y0 = 32572, 32548
ZN = 65536
TILE = 256

tiles = {}


def lnglat_px(lng, lat):
    gx = ((lng + 180) / 360 * ZN - X0) * TILE
    rad = math.radians(lat)
    ny = (1 - math.asinh(math.tan(rad)) / math.pi) / 2 * ZN
    gy = (ny - Y0) * TILE
    return gx, gy


def tile_hsv(tx, ty):
    key = (tx, ty)
    if key in tiles:
        return tiles[key]
    path = os.path.join(CACHE, f"16_{tx}_{ty}.jpg")
    image = cv2.imread(path) if os.path.exists(path) else None
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV) if image is not None else None
    if len(tiles) > 500:
        tiles.clear()
    tiles[key] = hsv
    return hsv


def pixel(gx, gy):
    tx = X0 + math.floor(gx / TILE)
    ty = Y0 + math.floor(gy / TILE)
    lx = int(gx - (tx - X0) * TILE)
    ly = int(gy - (ty - Y0) * TILE)
    image = tile_hsv(int(tx), int(ty))
    if image is None or not (0 <= lx < TILE and 0 <= ly < TILE):
        return None
    return image[ly, lx]


def point_along(coords, fraction):
    lengths = []
    total = 0.0
    pixels = [lnglat_px(lng, lat) for lng, lat in coords]
    for start, end in zip(pixels, pixels[1:]):
        step = math.hypot(end[0] - start[0], end[1] - start[1])
        lengths.append(step)
        total += step
    if total < 1:
        return None
    target = total * fraction
    walked = 0.0
    for index, step in enumerate(lengths):
        if walked + step >= target and step > 0:
            blend = (target - walked) / step
            x = pixels[index][0] + (pixels[index + 1][0] - pixels[index][0]) * blend
            y = pixels[index][1] + (pixels[index + 1][1] - pixels[index][1]) * blend
            dx = pixels[index + 1][0] - pixels[index][0]
            dy = pixels[index + 1][1] - pixels[index][1]
            return x, y, dx, dy
        walked += step
    return None


def sample_width(x, y, dx, dy):
    length = math.hypot(dx, dy) or 1
    side_x, side_y = -dy / length, dx / length
    half = 42
    yellow = np.zeros(half * 2 + 1, np.uint8)
    pale = np.zeros(half * 2 + 1, np.uint8)
    for offset in range(-half, half + 1):
        sample = pixel(x + side_x * offset, y + side_y * offset)
        if sample is None:
            continue
        hue, sat, val = int(sample[0]), int(sample[1]), int(sample[2])
        slot = offset + half
        if hue < 42 and 15 < sat < 115 and val > 175:
            yellow[slot] = 1
            pale[slot] = 1
        elif sat < 48 and val > 190:
            pale[slot] = 1
    centre = half
    if pale[centre] == 0 and yellow[centre] == 0:
        # The graph line can sit a few pixels off the painted centre.
        found = None
        for delta in range(1, 14):
            if pale[centre - delta] or yellow[centre - delta]:
                found = centre - delta
                break
            if pale[centre + delta] or yellow[centre + delta]:
                found = centre + delta
                break
        if found is None:
            return 0.0, 0.0
        centre = found
    left = centre
    gap = 0
    index = centre
    while index > 0:
        index -= 1
        if pale[index] or yellow[index]:
            left = index
            gap = 0
        else:
            gap += 1
            if gap > 3:
                break
    right = centre
    gap = 0
    index = centre
    while index < len(pale) - 1:
        index += 1
        if pale[index] or yellow[index]:
            right = index
            gap = 0
        else:
            gap += 1
            if gap > 3:
                break
    span = right - left + 1
    yellow_fraction = float(yellow[left:right + 1].sum()) / span
    return float(span), yellow_fraction


def measure(coords):
    widths = []
    yellows = []
    for fraction in (0.3, 0.5, 0.7):
        located = point_along(coords, fraction)
        if located is None:
            continue
        width, yellow = sample_width(*located)
        if width > 0:
            widths.append(width)
            yellows.append(yellow)
    if not widths:
        return 0.0, 0.0
    widths.sort()
    return widths[len(widths) // 2], float(np.median(yellows))


def classify(width, yellow, metres):
    # A stub that merely touches a freeway samples the freeway's paint.
    # Keep it off the motorway class so it does not sprout a blue whisker.
    if metres < 80:
        if width >= 8:
            return "minor"
        return "track"
    if yellow >= 0.4 and width >= 20 and metres >= 160:
        return "motorway"
    if width >= 16:
        return "primary"
    if width >= 8:
        return "secondary"
    if width >= 4:
        return "minor"
    return "track"


def main():
    data = json.load(open(ROADS))
    features = data["features"]
    print("measuring", len(features), flush=True)
    for index, feature in enumerate(features):
        width, yellow = measure(feature["geometry"]["coordinates"])
        feature["properties"]["widthPx"] = round(width, 1)
        feature["properties"]["yellow"] = round(yellow, 2)
        feature["properties"]["kind"] = classify(width, yellow, feature["properties"].get("metres", 0))
        if index and index % 4000 == 0:
            print(" measured", index, flush=True)
    # One class per chain is already hysteresis along the chain. Promote a
    # link that sits between two motorways and is itself wide and yellow.
    buckets = {}
    for feature in features:
        coords = feature["geometry"]["coordinates"]
        for end in (coords[0], coords[-1]):
            key = (round(end[0], 4), round(end[1], 4))
            buckets.setdefault(key, []).append(feature)
    # One pass, judged against the classes just assigned, so motorway
    # status cannot spread through the whole network.
    motor_ids = {id(feature) for feature in features if feature["properties"]["kind"] == "motorway"}
    for feature in features:
        if id(feature) in motor_ids:
            continue
        props = feature["properties"]
        if props["widthPx"] < 18 or props["yellow"] < 0.35 or props["metres"] < 140:
            continue
        coords = feature["geometry"]["coordinates"]
        touches = False
        for end in (coords[0], coords[-1]):
            key = (round(end[0], 4), round(end[1], 4))
            if any(id(item) in motor_ids for item in buckets.get(key, [])):
                touches = True
        if touches:
            feature["properties"]["kind"] = "motorway"
    counts = Counter(feature["properties"]["kind"] for feature in features)
    print("classes", dict(counts), flush=True)
    data["classification"] = "zoom-16 carriageway width and yellow freeway paint, 2026-12-08"
    with open(ROADS, "w") as handle:
        json.dump(data, handle, separators=(",", ":"))
    print("wrote", os.path.getsize(ROADS), flush=True)


if __name__ == "__main__":
    main()
