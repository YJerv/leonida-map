# Leonida Map

A mobile-first map of Leonida for GTA VI. It opens straight onto a full-screen map: search, highlight chips and buttons float on top, and a place sheet slides up over the map. It is an installable static site, with no build step.

This is an unofficial fan map. It is not affiliated with Rockstar Games, and it does not use Google’s name, logo or map imagery. The day imagery and the place list come from GTAVIMap.

**Map and location data: GTAVIMap by jeanropke**

Area shapes are approximate guides around published place names. They are not official borders. No MapGenie tiles, data or art are used. Pin and interface glyphs are [Material Symbols](https://fonts.google.com/icons), self-hosted under `vendor/icons/` under the Apache License 2.0.

## Run it

Any static file server works. From this folder:

```bash
python3 -m http.server 8765
```

Open `http://127.0.0.1:8765/`. The first screen is the map. Do not open the file directly: the modules and the service worker need HTTP.

## Install

The site is a progressive web app (`manifest.webmanifest`, `display: standalone`). In Chrome or Edge, use “Install app” or “Add to Home screen”. It launches straight into the map, with the theme colour set to the blue used for primary controls. The map itself is edge to edge; the search bar and buttons sit in the safe area.

Pinch is reserved for the map (`touch-action: none` and a locked viewport scale) so the page does not zoom underneath it. System text size, dark mode and increased contrast still restyle the interface.

## Gestures

- Pinch to zoom, anchored between the two fingers, including while you pan
- Double-tap to zoom in
- Two-finger tap to zoom out
- Double-tap, hold and drag up or down to zoom
- Drag with inertia, mouse wheel and trackpad zoom
- Long-press the map to drop a My location pin. Drag that pin, or long-press somewhere else, to move it. Clear it from its sheet. The crosshair button centres on it, or asks you to tap the map if it is not set yet.
- The place sheet has three stops: peek, half and full. A flick snaps to the next stop; a downward flick from the peek dismisses it. The list inside scrolls only when the sheet is fully open.

Tiles are sharpest up to zoom 17 and can be overzoomed to 19.

## Layers

The bottom bar has Explore, You and Filters. Explore is the map. You lists places you have saved from the place sheet. Filters is the full category list: groups open to subtypes and checkboxes, with Show all and Hide all. The top chips are highlights only (Easter eggs, notable and super cars, gun stores, treasures, aircraft and landmarks). Each chip uses the same glyph as that category’s map pins, so the row is the key. A selected chip is tinted and can be cleared with ×. It shows only those pins, as the usual coloured badges. Search results and the open place use a teardrop instead.

Resting pins are small coloured rounded squares (a circle for some landmarks) with a white glyph and a label in the same colour. Crowded pins overlap, and a lower-priority pin is left out only when another pin would cover it. There are no count bubbles. The layers button turns region, town, district and place names on or off. Choices are remembered in this browser.

Search and a selected chip list the nearest places first, measuring from your location pin, or from the middle of the map if you have not set one. After you pan or zoom, Search this area runs that search again for what is on screen. Area outlines are not drawn.

## Data

`scripts/build_data.py` reads the public place list from [YJerv/gta6-tracker](https://github.com/YJerv/gta6-tracker) (`cursor/gta6-tracker-pwa-f0de`) and the place-name positions from [GTAVIMap’s regions.json](https://jeanropke.github.io/GTAVIMap/data/gtavi/regions.json). It writes `data/places.json` and `data/labels.json`. The running site uses those files and does not ship the tracker’s interface code. Approximate area shapes are kept in `data/areas.json` for later, and are not drawn.

Day tiles are requested from `https://map-tiles.b-cdn.net/assets/gtavi/day/{z}/{x}_{y}.jpg`. They are not stored in this repository.

## Deploy

Upload the folder as a static site (GitHub Pages, or any host that serves the files as they are). `index.html` is the entry point. The service worker caches the app shell and tiles you have already viewed so a later visit can open offline for those areas. The first view still needs a network connection for the imagery.
