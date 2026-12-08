#!/usr/bin/env python3
"""Build the static place, label and area files.

Positions are GTAVIMap game coordinates. The day tiles use this grid, so a
point lands on the same pixel as the published map. Area rings are the
approximate shapes published with the tracker, not official borders.
"""

import json
import math
import re
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data"

POIS_URL = "https://raw.githubusercontent.com/YJerv/gta6-tracker/cursor/gta6-tracker-pwa-f0de/data/pois.json"
AREAS_URL = "https://raw.githubusercontent.com/YJerv/gta6-tracker/cursor/gta6-tracker-pwa-f0de/data/areas.json"
REGIONS_URL = "https://jeanropke.github.io/GTAVIMap/data/gtavi/regions.json"

CREDIT = "Map and location data: GTAVIMap by jeanropke"

# Tile grid used by the published day tiles.
BASE_ZOOM = 8
ORIGIN_X = 127
ORIGIN_Y = 127
LEFT = -15872.0
TOP = 13312.0
SIZE = 24576.0

BOUNDS = {
    "minLng": -1.40625,
    "minLat": 0.0,
    "maxLng": 0.0,
    "maxLat": 1.4061088354351563,
}

CHIPS = [
    ("cars", "Cars", False, "#EA4335"),
    ("weapons", "Weapons", True, "#C5221F"),
    ("shops", "Shops", True, "#E85D4C"),
    ("boats", "Boats", False, "#D23B4B"),
    ("aircraft", "Aircraft", False, "#F06B5D"),
    ("collectibles", "Collectibles", False, "#DB3A6A"),
    ("bikes", "Bikes", False, "#E04A3A"),
    ("food", "Food", True, "#E8713A"),
    ("fuel", "Fuel", True, "#D93025"),
    ("landmarks", "Landmarks", True, "#EA4335"),
    ("activities", "Activities", False, "#C4344C"),
    ("services", "Services", False, "#E25B4A"),
    ("work", "Work vehicles", False, "#B3261E"),
]

FUEL_KEYS = {"gas_stations", "native_world_fuel_pumps", "native_region_electric_chargers"}
SERVICE_KEYS = {
    "native_world_bus_stops",
    "train_stations",
    "ferry_terminals",
    "garages",
    "native_pay_n_spray",
    "native_mod_shops",
    "native_region_car_washes",
    "purchasable_garages",
    "native_world_atms",
    "native_keypad_doors",
    "keypad_doors",
}
CAR_SPAWN_KEYS = {
    "standout_vehicles",
    "rental_vehicles",
    "moses_vehicles",
    "randy_vehicles",
    "native_vehicle_spawns",
}
WEAPON_KEYS = {"native_gun_stores", "native_region_shooting_ranges"}
AIR_WORDS = (
    "dodo", "maverick", "cargobob", "volatus", "sparrow", "shamal", "nimbus",
    "duster", "mallard", "mammatus", "lazer", "buzzard", "valkyrie", "drone",
    "seaplane", "helicopter", "besra", "hydra", "pyro", "tula", "velum",
    "vestra", "luxor", "miljet", "akula", "annihilator", "frogger", "havok",
    "skylift", "bombushka", "nokota", "alphaz", "starling", "molotok",
    "avenger", "seasparrow", "polmav", "supervolito",
)
AIR_RE = re.compile(r"\b(" + "|".join(AIR_WORDS) + r")\b", re.I)


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "leonida-map-build"})
    with urllib.request.urlopen(req, timeout=120) as response:
        return json.load(response)


def game_to_lnglat(x, y):
    n = 2 ** BASE_ZOOM
    r = (ORIGIN_X + (x - LEFT) / SIZE) / n
    i = (ORIGIN_Y + (TOP - y) / SIZE) / n
    lng = r * 360.0 - 180.0
    lat = math.atan(math.sinh(math.pi * (1.0 - 2.0 * i))) * 180.0 / math.pi
    return lng, lat


def is_aircraft(name):
    return bool(AIR_RE.search(name or ""))


def chip_for(category):
    group = category["group"]
    key = category["key"]
    name = category.get("name") or ""
    if key in WEAPON_KEYS:
        return "weapons"
    if key in FUEL_KEYS:
        return "fuel"
    if key in SERVICE_KEYS:
        return "services"
    if key in CAR_SPAWN_KEYS:
        return "cars"
    if group == "food_drink":
        return "food"
    if group in {"style", "locations"}:
        return "shops"
    if group == "points_of_interest":
        return "services" if key in SERVICE_KEYS else "landmarks"
    if key == "native_waink_landmarks":
        return "landmarks"
    if group == "waink_locations":
        return "collectibles"
    if group in {"collectible_cards", "exploration"}:
        return "collectibles"
    if group == "native_vehicle_boats":
        return "boats"
    if group in {"native_vehicle_planes", "native_vehicle_helicopters", "native_vehicle_drones"}:
        return "aircraft"
    if group in {"native_vehicle_motorbikes", "native_vehicle_bicycles", "native_vehicle_quadbikes"}:
        return "bikes"
    if group in {
        "native_vehicle_trailers",
        "native_vehicle_industrial",
        "native_vehicle_vans",
        "native_vehicle_trucks",
        "native_vehicle_utility",
        "native_vehicle_law",
        "native_vehicle_bus",
        "native_vehicle_other",
    }:
        return "work"
    if group.startswith("native_vehicle_cars_") or group == "native_vehicle_unique":
        if is_aircraft(name):
            return "aircraft"
        return "cars"
    if group in {
        "missions",
        "activities",
        "sports",
        "racing",
        "stunts",
        "robberies",
        "illegal_operations",
        "random_encounters",
        "easter_eggs",
    }:
        return "activities"
    return "activities"


def nearest_area(lng, lat, labels):
    best_name = ""
    best_d = 1e9
    for label in labels:
        if label["tier"] == "region":
            continue
        d = (label["lng"] - lng) ** 2 + (label["lat"] - lat) ** 2
        if d < best_d:
            best_d = d
            best_name = label["name"]
    return best_name


def main():
    print("downloading…")
    pois = fetch(POIS_URL)
    areas_raw = fetch(AREAS_URL)
    regions = fetch(REGIONS_URL)
    markers = regions[0]["markers"] if isinstance(regions, list) else regions["markers"]

    labels = []
    for marker in markers:
        lng, lat = game_to_lnglat(marker["x"], marker["y"])
        z0 = int(marker.get("minZoom") or 8)
        if z0 <= 8:
            tier = "region"
        elif z0 == 9:
            tier = "county"
        elif z0 == 10:
            tier = "town"
        else:
            tier = "district"
        labels.append({
            "name": marker["title"],
            "lng": round(lng, 6),
            "lat": round(lat, 6),
            "tier": tier,
            "z0": z0,
            "z1": marker.get("maxZoom"),
            "importance": marker.get("importance") or "",
        })

    by_key = {category["key"]: category for category in pois["categories"]}
    texts = [""]
    text_ids = {"": 0}
    places = []
    counts = Counter()
    fallback = Counter()
    outside = 0

    for item in pois["items"]:
        category = by_key[item["categoryKey"]]
        chip = chip_for(category)
        if chip == "activities" and category["group"] not in {
            "missions", "activities", "sports", "racing", "stunts", "robberies",
            "illegal_operations", "random_encounters", "easter_eggs",
        }:
            fallback[category["group"] + ":" + category["key"]] += 1
        lng, lat = game_to_lnglat(item["x"], item["y"])
        if not (BOUNDS["minLng"] - 0.05 <= lng <= BOUNDS["maxLng"] + 0.05 and BOUNDS["minLat"] - 0.05 <= lat <= BOUNDS["maxLat"] + 0.05):
            outside += 1
        description = (item.get("description") or "").strip()
        if description not in text_ids:
            text_ids[description] = len(texts)
            texts.append(description)
        area = nearest_area(lng, lat, labels)
        places.append([
            item["id"],
            item["name"],
            item["category"],
            round(lng, 6),
            round(lat, 6),
            chip,
            area,
            text_ids[description],
            item["categoryKey"],
            round(float(item["x"]), 2),
            round(float(item["y"]), 2),
        ])
        counts[chip] += 1

    area_features = []
    for area in areas_raw.get("areas", []):
        ring = []
        for x, y in area["polygon"]:
            lng, lat = game_to_lnglat(x, y)
            ring.append([round(lng, 6), round(lat, 6)])
        if len(ring) >= 3:
            if ring[0] != ring[-1]:
                ring.append(ring[0])
            area_features.append({"name": area["name"], "ring": ring})

    chips = []
    for chip_id, label, default_on, pin in CHIPS:
        chips.append({
            "id": chip_id,
            "label": label,
            "defaultOn": default_on,
            "pin": pin,
            "count": counts[chip_id],
        })

    places_doc = {
        "credit": CREDIT,
        "source": POIS_URL,
        "regionsSource": REGIONS_URL,
        "chips": chips,
        "texts": texts,
        "places": places,
    }
    labels_doc = {"credit": CREDIT, "labels": labels}
    areas_doc = {
        "credit": CREDIT,
        "note": "Approximate shapes around published place names, not official borders.",
        "areas": area_features,
    }

    OUT.mkdir(exist_ok=True)
    (OUT / "places.json").write_text(json.dumps(places_doc, separators=(",", ":")))
    (OUT / "labels.json").write_text(json.dumps(labels_doc, separators=(",", ":")))
    (OUT / "areas.json").write_text(json.dumps(areas_doc, separators=(",", ":")))

    print("places", len(places), "texts", len(texts), "labels", len(labels), "areas", len(area_features))
    print("outside", outside)
    for chip in chips:
        print(f"  {chip['count']:6} {chip['id']:14} default={chip['defaultOn']}")
    if fallback:
        print("fallback groups")
        for key, count in fallback.most_common(30):
            print(f"  {count:5} {key}")
    # Spot-check Vice City sits on the island.
    vice = next(label for label in labels if label["name"] == "Vice City")
    print("Vice City", vice["lng"], vice["lat"])


if __name__ == "__main__":
    main()
