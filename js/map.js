const BOUNDS = {
  minLng: -1.40625,
  minLat: 0,
  maxLng: 0,
  maxLat: 1.4061088354351563,
};
const OCEAN = "#4991a9";
const RAW_TILES = "https://map-tiles.b-cdn.net/assets/gtavi/day/{z}/{x}_{y}.jpg";

function vectorPalette(dark) {
  const contrast = window.matchMedia("(prefers-contrast: more)").matches;
  if (dark) {
    return {
      water: "#17263C",
      land: "#1B2636",
      urban: "#243140",
      park: "#1E3A32",
      sand: "#3A3428",
      road: "#E8EAED",
      casing: "#2C3848",
      track: "#8B939E",
      motor: "#8AB4F8",
      motorCase: "#669DF6",
      building: "#3A4C60",
      buildingCase: "#243044",
      rail: contrast ? "#FFFFFF" : "#E4E8EE",
      railTick: contrast ? "#FFFFFF" : "#C5CDD6",
      railCase: contrast ? "#000000" : "#0E1520",
      hierRoad: contrast ? "#FFFFFF" : "#F4F6F8",
      hierCase: contrast ? "#D5DDE6" : "#8B97A6",
      roadSurface: "#E8EAED",
      roadSurfaceCase: "#2A3544",
    };
  }
  return {
    water: "#AADAFF",
    land: "#EEF0F2",
    urban: "#EEF0F2",
    park: "#C8EFD4",
    sand: "#FAF2C7",
    road: "#FFFFFF",
    casing: "#D0D4D9",
    track: "#B0B6C0",
    motor: "#A8C7FA",
    motorCase: "#7FA6E0",
    building: "#D5D9DF",
    buildingCase: "#BDC3CB",
    rail: contrast ? "#202124" : "#5C6770",
    railTick: contrast ? "#202124" : "#4B5563",
    railCase: "#FFFFFF",
    hierRoad: "#FFFFFF",
      hierCase: contrast ? "#202124" : "#5C636A",
    roadSurface: "#FFFFFF",
    roadSurfaceCase: "#D0D4D9",
  };
}

const EMPTY = { type: "FeatureCollection", features: [] };

function reduced() {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}
function fontScale() {
  const px = parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
  const contrast = window.matchMedia("(prefers-contrast: more)").matches ? 1.08 : 1;
  return (px / 16) * contrast;
}
function darkScheme() {
  return window.matchMedia("(prefers-color-scheme: dark)").matches;
}
function clamp(value, min, max) {
  return Math.min(max, Math.max(min, value));
}

const PRIORITY = {
  landmarks: 1,
  shops: 2,
  food: 3,
  weapons: 4,
  fuel: 5,
  services: 6,
  activities: 7,
  collectibles: 8,
  cars: 9,
  boats: 10,
  aircraft: 11,
  bikes: 12,
  work: 13,
};
const BADGE = new Set(["fuel", "services"]);

function strokeGlyph(g, kind, cx, cy) {
  g.save();
  g.translate(cx, cy);
  g.fillStyle = "#fff";
  g.strokeStyle = "#fff";
  g.lineWidth = 2.1;
  g.lineCap = "round";
  g.lineJoin = "round";
  if (kind === "food") {
    g.fillRect(-6.4, -6.2, 1.5, 4.2);
    g.fillRect(-4.4, -6.2, 1.5, 4.2);
    g.fillRect(-5.5, -2.4, 1.7, 8.4);
    g.beginPath();
    g.moveTo(1.6, -6.2);
    g.lineTo(4.4, -6.2);
    g.lineTo(4.4, 0.2);
    g.quadraticCurveTo(4.4, 2.2, 3, 2.2);
    g.lineTo(3, 6.2);
    g.lineTo(1.6, 6.2);
    g.closePath();
    g.fill();
  } else if (kind === "shops") {
    g.beginPath();
    g.moveTo(-5, -0.5);
    g.lineTo(-6, 6);
    g.lineTo(6, 6);
    g.lineTo(5, -0.5);
    g.closePath();
    g.fill();
    g.beginPath();
    g.arc(0, -0.6, 2.6, Math.PI, 0);
    g.stroke();
  } else if (kind === "weapons") {
    g.beginPath();
    g.arc(0, 0, 4.6, 0, Math.PI * 2);
    g.moveTo(0, -6.4);
    g.lineTo(0, 6.4);
    g.moveTo(-6.4, 0);
    g.lineTo(6.4, 0);
    g.stroke();
  } else if (kind === "landmarks") {
    g.beginPath();
    g.moveTo(-7, 5);
    g.lineTo(-2.2, -6);
    g.lineTo(0.6, 0.5);
    g.lineTo(3, -2.2);
    g.lineTo(7, 5);
    g.closePath();
    g.fill();
  } else if (kind === "cars" || kind === "work") {
    g.beginPath();
    g.moveTo(-6.5, 1.2);
    g.lineTo(-4.6, -2.2);
    g.lineTo(3.4, -2.2);
    g.lineTo(6.5, 1.2);
    g.lineTo(6.5, 4.2);
    g.lineTo(-6.5, 4.2);
    g.closePath();
    g.fill();
  } else if (kind === "boats") {
    g.beginPath();
    g.moveTo(-6.5, 0.5);
    g.quadraticCurveTo(0, 7, 6.5, 0.5);
    g.lineTo(4, 0.5);
    g.quadraticCurveTo(0, 4.2, -4, 0.5);
    g.closePath();
    g.fill();
    g.beginPath();
    g.moveTo(0, 0.2);
    g.lineTo(0, -6);
    g.lineTo(4.2, -2);
    g.stroke();
  } else if (kind === "aircraft") {
    g.fillRect(-1, -6.5, 2, 13);
    g.fillRect(-6.5, -1.6, 13, 2);
    g.fillRect(-3.2, 3.2, 6.4, 1.8);
  } else if (kind === "bikes") {
    g.beginPath();
    g.arc(-3.3, 2.4, 2.6, 0, Math.PI * 2);
    g.moveTo(6, 2.4);
    g.arc(3.4, 2.4, 2.6, 0, Math.PI * 2);
    g.moveTo(-3.3, 2.4);
    g.lineTo(0, -3.4);
    g.lineTo(3.4, 2.4);
    g.moveTo(0, -3.4);
    g.lineTo(2.6, -3.4);
    g.stroke();
  } else if (kind === "fuel") {
    g.fillRect(-3.2, -5.5, 5.4, 11.5);
    g.fillRect(2.2, -1.2, 2.6, 3.2);
  } else if (kind === "collectibles") {
    g.beginPath();
    g.moveTo(0, -6.4);
    g.lineTo(1.8, -1.8);
    g.lineTo(6.5, -1.2);
    g.lineTo(2.8, 1.8);
    g.lineTo(4, 6.4);
    g.lineTo(0, 3.8);
    g.lineTo(-4, 6.4);
    g.lineTo(-2.8, 1.8);
    g.lineTo(-6.5, -1.2);
    g.lineTo(-1.8, -1.8);
    g.closePath();
    g.fill();
  } else if (kind === "activities") {
    g.fillRect(-1.3, -6.2, 2, 12.4);
    g.beginPath();
    g.moveTo(-1.3, -6.2);
    g.lineTo(6, -3);
    g.lineTo(-1.3, 0.2);
    g.closePath();
    g.fill();
  } else {
    g.beginPath();
    g.arc(0, -1, 2.4, 0, Math.PI * 2);
    g.fill();
    g.fillRect(-1, 1.6, 2, 4.4);
  }
  g.restore();
}

function pinImage(kind, color) {
  const ratio = 2;
  const w = 40;
  const h = BADGE.has(kind) ? 40 : 54;
  const canvas = document.createElement("canvas");
  canvas.width = w * ratio;
  canvas.height = h * ratio;
  const g = canvas.getContext("2d");
  g.scale(ratio, ratio);
  g.fillStyle = "rgba(32, 33, 36, 0.28)";
  g.beginPath();
  g.ellipse(20, h - 4, 5.5, 2, 0, 0, Math.PI * 2);
  g.fill();
  g.fillStyle = color;
  if (BADGE.has(kind)) {
    const x = 6;
    const y = 5;
    const s = 28;
    const r = 7;
    g.beginPath();
    g.moveTo(x + r, y);
    g.arcTo(x + s, y, x + s, y + s, r);
    g.arcTo(x + s, y + s, x, y + s, r);
    g.arcTo(x, y + s, x, y, r);
    g.arcTo(x, y, x + s, y, r);
    g.closePath();
    g.fill();
    strokeGlyph(g, kind, 20, 19);
  } else {
    const cx = 20;
    const cy = 15;
    const radius = 11;
    g.beginPath();
    g.arc(cx, cy, radius, 0, Math.PI * 2);
    g.fill();
    g.beginPath();
    g.moveTo(cx - radius * 0.55, cy + radius * 0.5);
    g.lineTo(cx + radius * 0.55, cy + radius * 0.5);
    g.lineTo(cx, cy + radius * 2.45);
    g.closePath();
    g.fill();
    strokeGlyph(g, kind, cx, cy - 0.4);
  }
  return g.getImageData(0, 0, canvas.width, canvas.height);
}

function opacity(stops) {
  const expr = ["interpolate", ["linear"], ["zoom"]];
  stops.forEach(([z, v]) => expr.push(z, v));
  return expr;
}

export function createMap(container, hooks) {
  const glyphs = new URL("../fonts/", import.meta.url).href + "{fontstack}/{range}.pbf";
  const map = new maplibregl.Map({
    container,
    style: {
      version: 8,
      glyphs,
      sources: {
        raster: {
          type: "raster",
          tiles: [RAW_TILES],
          tileSize: 256,
          minzoom: 8,
          maxzoom: 17,
          bounds: [BOUNDS.minLng, BOUNDS.minLat, BOUNDS.maxLng, BOUNDS.maxLat],
        },
      },
      layers: [
        { id: "ocean", type: "background", paint: { "background-color": vectorPalette(darkScheme()).water } },
        {
          id: "tiles",
          type: "raster",
          source: "raster",
          layout: { visibility: "none" },
          paint: {
            "raster-opacity": 0.82,
            "raster-fade-duration": 0,
            "raster-resampling": "linear",
          },
        },
      ],
    },
    center: [(BOUNDS.minLng + BOUNDS.maxLng) / 2, (BOUNDS.minLat + BOUNDS.maxLat) / 2],
    zoom: 8.4,
    minZoom: 7.25,
    maxZoom: 19,
    pixelRatio: Math.min(window.devicePixelRatio || 1, 3),
    maxPitch: 0,
    pitch: 0,
    bearing: 0,
    fadeDuration: 0,
    attributionControl: false,
    dragRotate: false,
    pitchWithRotate: false,
    touchPitch: false,
    doubleClickZoom: false,
    localIdeographFontFamily: false,
    maxBounds: [
      [BOUNDS.minLng - 1.35, BOUNDS.minLat - 1.35],
      [BOUNDS.maxLng + 1.35, BOUNDS.maxLat + 1.35],
    ],
    renderWorldCopies: false,
  });

  let ready = false;
  let queued = null;
  let master = [];
  let chips = new Map();
  const enabled = new Set();
  const flags = { regions: true, towns: true, districts: true, pinLabels: true, overlay: false };
  let original = { on: false, opacity: 0.75 };
  const vectorColors = [];
  let here = null;

  map.touchZoomRotate.disableRotation();
  map.keyboard.disableRotation?.();
  if (map.scrollZoom.setWheelZoomRate) map.scrollZoom.setWheelZoomRate(1 / 420);
  if (map.scrollZoom.setZoomRate) map.scrollZoom.setZoomRate(1 / 80);

  map.on("error", (event) => {
    const message = String(event?.error?.message || event?.error || "");
    if (/webgl|initialize/i.test(message)) hooks.onGlFail?.(message);
  });

  map.on("load", () => {
    try {
      addSources();
      addLayers();
      map.armSkip = () => {
        map.__skipClick = true;
        clearTimeout(map.__skipTimer);
        map.__skipTimer = setTimeout(() => { map.__skipClick = false; }, 350);
      };
      installGestures(map, {
        hitHere,
        onLongPress: (lngLat) => hooks.onLongPress?.(lngLat),
        onHereMove: (lngLat) => hooks.onHereMove?.(lngLat),
        onHereMoveEnd: (lngLat) => hooks.onHereMoveEnd?.(lngLat),
      });
      ready = true;
      loadVectorData();
      fitIsland(false);
      if (queued) applyData(queued);
      applyTheme();
      map.addControl(new maplibregl.ScaleControl({ maxWidth: 90, unit: "metric" }), "bottom-left");
      hooks.onReady?.();
    } catch (error) {
      console.error(error);
    }
  });

  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", applyTheme);
  window.matchMedia("(prefers-contrast: more)").addEventListener("change", applyTheme);
  window.addEventListener("resize", applyTheme);

  const svgCache = new Map();

  function loadSvg(name) {
    if (svgCache.has(name)) return svgCache.get(name);
    const pending = fetch(new URL(`../vendor/icons/${name}.svg`, import.meta.url))
      .then((response) => response.text())
      .then((text) => {
        const white = text.replace(/<path\b/g, '<path fill="#ffffff"');
        const blob = new Blob([white], { type: "image/svg+xml" });
        const url = URL.createObjectURL(blob);
        const image = new Image();
        image.src = url;
        return image.decode().then(() => image);
      })
      .catch(() => null);
    svgCache.set(name, pending);
    return pending;
  }

  function roundBox(g, x, y, s, r) {
    g.beginPath();
    g.moveTo(x + r, y);
    g.arcTo(x + s, y, x + s, y + s, r);
    g.arcTo(x + s, y + s, x, y + s, r);
    g.arcTo(x, y + s, x, y, r);
    g.arcTo(x, y, x + s, y, r);
    g.closePath();
  }

  function rasterize(glyph, color, shape) {
    const ratio = 2;
    const w = shape === "drop" ? 40 : 28;
    const h = shape === "drop" ? 52 : 28;
    const canvas = document.createElement("canvas");
    canvas.width = w * ratio;
    canvas.height = h * ratio;
    const g = canvas.getContext("2d");
    g.scale(ratio, ratio);
    g.fillStyle = "rgba(60,64,67,0.28)";
    g.beginPath();
    g.ellipse(w / 2, h - 2.5, 5, 1.8, 0, 0, Math.PI * 2);
    g.fill();
    g.fillStyle = color;
    g.strokeStyle = "#ffffff";
    g.lineWidth = 1.6;
    let gx = w / 2;
    let gy = h / 2;
    if (shape === "drop") {
      const cx = 20;
      const cy = 14;
      const radius = 11;
      g.beginPath();
      g.arc(cx, cy, radius, 0, Math.PI * 2);
      g.fill();
      g.stroke();
      g.beginPath();
      g.moveTo(cx - radius * 0.55, cy + radius * 0.45);
      g.lineTo(cx + radius * 0.55, cy + radius * 0.45);
      g.lineTo(cx, cy + radius * 2.5);
      g.closePath();
      g.fill();
      gx = cx;
      gy = cy;
    } else if (shape === "circle") {
      g.beginPath();
      g.arc(14, 14, 11, 0, Math.PI * 2);
      g.fill();
      g.stroke();
    } else {
      roundBox(g, 2, 2, 24, 4);
      g.fill();
      g.stroke();
    }
    if (glyph) {
      const size = 14;
      g.drawImage(glyph, gx - size / 2, gy - size / 2, size, size);
    }
    return g.getImageData(0, 0, canvas.width, canvas.height);
  }

  async function buildMarker(icon, color) {
    const glyph = await loadSvg(icon);
    await new Promise((resolve) => afterLoad(resolve));
    for (const shape of ["badge", "circle", "drop"]) {
      const id = markerName(shape, icon, color);
      if (!map.hasImage(id)) map.addImage(id, rasterize(glyph, color, shape), { pixelRatio: 2 });
    }
  }

  function ensurePin() {}

  function addSources() {
    map.addSource("me", { type: "geojson", data: EMPTY });
    map.addSource("pins", { type: "geojson", data: EMPTY });
    map.addSource("selected", { type: "geojson", data: EMPTY });
    for (const id of ["leonida", "region", "county-fade", "county", "town", "d11", "d12", "d13"]) {
      map.addSource(`lab-${id}`, { type: "geojson", data: EMPTY });
    }
  }

  function noFade(paint) {
    return paint;
  }

    function lineWidth(stops) {
    const expr = ["interpolate", ["exponential", 1.6], ["zoom"]];
    stops.forEach((value) => expr.push(value));
    return expr;
  }

  function addVectorLayers() {
    const empty = { type: "FeatureCollection", features: [] };
    const sources = ["land-far", "land-detail", "green-far", "green-detail", "urban-far", "urban-detail", "sand", "roads", "roads-surface", "roads-gap", "buildings", "rail", "rail-ticks", "motorways", "motorways-fill", "roads-hierarchy", "road-names"];
    for (const id of sources) {
      const source = { type: "geojson", data: empty };
      // Keep drawing past the tiled zoom, down to the 20 m scale.
      if (id === "roads" || id === "roads-surface" || id === "roads-gap" || id === "buildings" || id === "rail" || id === "rail-ticks" || id === "motorways-fill") source.maxzoom = 16;
      if (id === "motorways") source.tolerance = 0;
      map.addSource(id, source);
    }
    const palette = vectorPalette(darkScheme());
    const fill = (id, source, key, minzoom, maxzoom) => {
      const layer = {
        id,
        type: "fill",
        source,
        paint: { "fill-color": palette[key] },
      };
      if (minzoom != null) layer.minzoom = minzoom;
      if (maxzoom != null) layer.maxzoom = maxzoom;
      map.addLayer(layer);
      vectorColors.push([id, "fill-color", key]);
    };
    // Screen pixels grow exponentially from a thin far-zoom line to the
    // carriageway width measured on the zoom-16 tiles.
    const sized = (atFar, scale) => ["interpolate", ["exponential", 1.6], ["zoom"],
      8, ["max", atFar, ["*", ["get", "widthPx"], 0.028]],
      12, ["min", 3.2 * scale, ["*", ["get", "widthPx"], 0.14 * scale]],
      14.2, ["min", 5.5 * scale, ["*", ["get", "widthPx"], 0.26 * scale]],
      15.2, ["*", ["get", "widthPx"], 0.5 * scale]];
    const road = (id, source, kind, key, minzoom, role, minWidth, maxWidth, floor, options) => {
      const extra = options || {};
      const parts = [["==", ["get", "kind"], kind]];
      if (!extra.noMetres) parts.push([">=", ["get", "metres"], 30]);
      if (minWidth != null) parts.push([">=", ["get", "widthPx"], minWidth]);
      if (maxWidth != null) parts.push(["<", ["get", "widthPx"], maxWidth]);
      const casing = role === "casing";
      const atFar = floor != null ? floor : (casing ? 1.45 : 1);
      const paint = {
        "line-color": palette[key],
        "line-width": extra.width || (kind === "track"
          ? lineWidth([15.2, 1, 16.5, 2.2, 18, 6])
          : sized(atFar, casing ? 1.35 : 1)),
        // Graph streets fade out as the traced carriageways take over, around zoom 14.5.
        "line-opacity": extra.opacity || ["interpolate", ["linear"], ["zoom"], 13.2, 1, 14.05, 0],
      };
      if (kind === "track") paint["line-dasharray"] = [1.4, 1.2];
      map.addLayer({
        id,
        type: "line",
        source,
        minzoom,
        maxzoom: extra.maxzoom != null ? extra.maxzoom : 14.15,
        filter: ["all", ...parts],
        layout: { "line-cap": "butt", "line-join": "bevel" },
        paint,
      });
      vectorColors.push([id, "line-color", key]);
    };
    const fillPaint = (id, source, fillKey, lineKey, minzoom) => {
      const layer = {
        id,
        type: "fill",
        source,
        paint: {
          "fill-color": palette[fillKey],
          "fill-outline-color": palette[lineKey],
        },
      };
      if (minzoom != null) layer.minzoom = minzoom;
      map.addLayer(layer);
      vectorColors.push([id, "fill-color", fillKey]);
      vectorColors.push([id, "fill-outline-color", lineKey]);
    };
    fill("vec-land-far", "land-far", "land");
    fill("vec-land", "land-detail", "land", 12.4);
    fill("vec-green-far", "green-far", "park");
    fill("vec-green", "green-detail", "park", 12.4);
    fill("vec-urban-far", "urban-far", "urban");
    fill("vec-urban", "urban-detail", "urban", 12.4);
    map.addLayer({
      id: "vec-roads-surface",
      type: "fill",
      source: "roads-surface",
      minzoom: 13.2,
      paint: {
        "fill-color": palette.roadSurface,
        "fill-outline-color": palette.roadSurfaceCase,
        "fill-opacity": ["interpolate", ["linear"], ["zoom"], 13.2, 0, 14.05, 1],
      },
    });
    vectorColors.push(["vec-roads-surface", "fill-color", "roadSurface"]);
    vectorColors.push(["vec-roads-surface", "fill-outline-color", "roadSurfaceCase"]);
    fillPaint("vec-buildings", "buildings", "building", "buildingCase", 13.4);
    map.addLayer({
      id: "vec-buildings-line",
      type: "line",
      source: "buildings",
      minzoom: 13.4,
      layout: { "line-join": "miter" },
      paint: {
        "line-color": palette.buildingCase,
        "line-width": ["interpolate", ["linear"], ["zoom"], 13.4, 1, 16, 1.15, 18, 1.25],
      },
    });
    vectorColors.push(["vec-buildings-line", "line-color", "buildingCase"]);
    const gapScale = ["interpolate", ["exponential", 2], ["zoom"], 13.5, 0.18, 16, 1, 18, 4];
    map.addLayer({
      id: "road-gap-case",
      type: "line",
      source: "roads-gap",
      minzoom: 13.5,
      layout: { "line-cap": "butt", "line-join": "bevel" },
      paint: {
        "line-color": palette.casing,
        "line-width": ["+", ["*", ["max", 2.4, ["get", "widthPx"]], gapScale], 1],
      },
    });
    vectorColors.push(["road-gap-case", "line-color", "casing"]);
    map.addLayer({
      id: "road-gap",
      type: "line",
      source: "roads-gap",
      minzoom: 13.5,
      layout: { "line-cap": "butt", "line-join": "bevel" },
      paint: {
        "line-color": palette.road,
        "line-width": ["*", ["max", 2.4, ["get", "widthPx"]], gapScale],
      },
    });
    vectorColors.push(["road-gap", "line-color", "road"]);
    map.addLayer({
      id: "rail-case",
      type: "line",
      source: "rail",
      minzoom: 9,
      layout: { "line-cap": "round", "line-join": "round" },
      paint: {
        "line-color": palette.railCase,
        "line-width": ["interpolate", ["linear"], ["zoom"], 9, 2.8, 13, 3.6, 16, 4.8],
      },
    });
    vectorColors.push(["rail-case", "line-color", "railCase"]);
    map.addLayer({
      id: "rail-line",
      type: "line",
      source: "rail",
      minzoom: 9,
      layout: { "line-cap": "round", "line-join": "round" },
      paint: {
        "line-color": palette.rail,
        "line-width": ["interpolate", ["linear"], ["zoom"], 9, 1.35, 13, 1.7, 16, 2.2, 18, 2.6],
      },
    });
    vectorColors.push(["rail-line", "line-color", "rail"]);
    map.addLayer({
      id: "rail-ticks",
      type: "line",
      source: "rail-ticks",
      minzoom: 13.5,
      layout: { "line-cap": "butt" },
      paint: {
        "line-color": palette.railTick,
        "line-width": ["interpolate", ["linear"], ["zoom"], 13.5, 1.1, 16, 1.8, 18, 2.4],
      },
    });
    vectorColors.push(["rail-ticks", "line-color", "railTick"]);
    // Far out, only thin motorways and primaries. Widths grow exponentially
    // toward the carriageway width measured at zoom 16.
    road("road-track", "roads", "track", "track", 15.2, "fill");
    road("road-minor-case", "roads", "minor", "casing", 13.6, "casing");
    road("road-minor", "roads", "minor", "road", 13.6, "fill");
    // Far and mid zoom use the collapsed graph (one centreline per road).
    // These lines are gone by zoom 14, where the v15 carriageway polygons take over.
    const hierWidth = (base) => ["interpolate", ["linear"], ["zoom"], 8, base, 11, base * 1.45, 13.2, base * 1.85];
    const hierFade = ["interpolate", ["linear"], ["zoom"], 7.8, 0, 8.7, 1, 12.8, 1, 14, 0];
    const hierSecFade = ["interpolate", ["linear"], ["zoom"], 10.6, 0, 11.5, 1, 12.8, 1, 14, 0];
    const hierarchy = (id, kind, key, width, opacity) => {
      map.addLayer({
        id,
        type: "line",
        source: "roads-hierarchy",
        maxzoom: 14.05,
        filter: ["==", ["get", "kind"], kind],
        layout: { "line-cap": "round", "line-join": "round" },
        paint: {
          "line-color": palette[key],
          "line-width": width,
          "line-opacity": opacity,
        },
      });
      vectorColors.push([id, "line-color", key]);
    };
    hierarchy("hier-grid-case", "grid", "hierCase", hierWidth(2.05), hierSecFade);
    hierarchy("hier-grid", "grid", "hierRoad", hierWidth(1.15), hierSecFade);
    hierarchy("hier-primary-case", "primary", "casing", hierWidth(2.2), hierFade);
    hierarchy("hier-primary", "primary", "road", hierWidth(1.25), hierFade);
    hierarchy("hier-secondary-case", "secondary", "hierCase", hierWidth(2.05), hierSecFade);
    hierarchy("hier-secondary", "secondary", "hierRoad", hierWidth(1.15), hierSecFade);
    const roadName = (id, kind, minzoom) => {
      map.addLayer({
        id,
        type: "symbol",
        source: "road-names",
        minzoom,
        filter: ["==", ["get", "kind"], kind],
        layout: {
          "symbol-placement": "line",
          "text-field": ["get", "name"],
          "text-font": ["Open Sans Regular"],
          "text-size": 12,
          "text-max-angle": 28,
          "text-padding": 10,
          "symbol-spacing": 320,
        },
        paint: {
          "text-color": "#3C4043",
          "text-halo-color": "#ffffff",
          "text-halo-width": 1.5,
        },
      });
    };
    roadName("road-name-primary", "primary", 11);
    roadName("road-name-secondary", "secondary", 12.8);
    roadName("road-name-residential", "residential", 14.8);
    roadName("road-name-motorway", "motorway", 11);
    const motorWidth = (pixels) => ["interpolate", ["linear"], ["zoom"], 8, pixels, 11, pixels * 1.7, 12.2, pixels * 2.2];
    const motorFade = ["interpolate", ["linear"], ["zoom"], 11.4, 1, 12.2, 0];
    map.addLayer({
      id: "road-motor-case",
      type: "line",
      source: "motorways",
      maxzoom: 12.4,
      filter: ["==", ["get", "kind"], "motorway"],
      layout: { "line-cap": "butt", "line-join": "round" },
      paint: {
        "line-color": palette.motorCase,
        "line-width": motorWidth(2.3),
        "line-opacity": motorFade,
      },
    });
    vectorColors.push(["road-motor-case", "line-color", "motorCase"]);
    map.addLayer({
      id: "road-motor",
      type: "line",
      source: "motorways",
      maxzoom: 12.4,
      filter: ["==", ["get", "kind"], "motorway"],
      layout: { "line-cap": "butt", "line-join": "round" },
      paint: {
        "line-color": palette.motor,
        "line-width": motorWidth(1.5),
        "line-opacity": motorFade,
      },
    });
    vectorColors.push(["road-motor", "line-color", "motor"]);
    map.addLayer({
      id: "vec-motorways",
      type: "fill",
      source: "motorways-fill",
      minzoom: 11.4,
      paint: {
        "fill-color": palette.motor,
        "fill-outline-color": palette.motorCase,
        "fill-opacity": ["interpolate", ["linear"], ["zoom"], 11.4, 0, 12.2, 1],
      },
    });
    vectorColors.push(["vec-motorways", "fill-color", "motor"]);
    vectorColors.push(["vec-motorways", "fill-outline-color", "motorCase"]);
  }

  let roadGraph = null;
  function loadVectorData() {
    const take = async (source, file) => {
      const response = await fetch(file);
      if (!response.ok) return;
      map.getSource(source)?.setData(await response.json());
    };
    const first = [
      ["land-far", "data/vector/land-far.json"],
      ["green-far", "data/vector/green-far.json"],
      ["urban-far", "data/vector/urban-far.json"],
      ["roads", "data/vector/roads.json?v=13"],
      ["roads-surface", "data/vector/roads-surface.json?v=13"],
      ["roads-gap", "data/vector/roads-gap.json?v=13"],
      ["buildings", "data/vector/buildings.json?v=13"],
      ["rail", "data/vector/rail.json?v=22"],
      ["rail-ticks", "data/vector/rail-ticks.json?v=22"],
      ["motorways", "data/vector/motorways.json?v=15"],
      ["motorways-fill", "data/vector/motorways-fill.json?v=15"],
      ["roads-hierarchy", "data/vector/roads-hierarchy.json?v=22"],
    ];
    Promise.all(first.map(([source, file]) => take(source, file))).then(() => {
      // Names and the routable graph wait until the streets, land and motorways
      // are already in. Neither is drawn as a line at close zoom.
      fetch("data/vector/road-names.json?v=22").then((response) => response.ok ? response.json() : null).then((data) => {
        if (data) map.getSource("road-names")?.setData(data);
      }).catch((error) => console.error(error));
      // After the opening view's files are in, yield once so that view can paint,
      // then fetch the routable graph. It is not a line layer.
      let graphStarted = false;
      const startGraph = () => {
        if (graphStarted) return;
        graphStarted = true;
        fetch("data/roads-graph.json?v=22").then((response) => response.ok ? response.json() : null).then((data) => {
          roadGraph = data;
        }).catch((error) => console.error(error));
      };
      map.once("idle", startGraph);
      setTimeout(startGraph, 60);
    }).catch((error) => console.error(error));
    const rest = () => {
      const later = [
        ["land-detail", "data/vector/land-detail.json"],
        ["green-detail", "data/vector/green-detail.json"],
        ["urban-detail", "data/vector/urban-detail.json"],
      ];
      Promise.all(later.map(([source, file]) => take(source, file))).then(() => {
        for (const id of ["vec-land-far", "vec-green-far", "vec-urban-far"]) {
          if (map.getLayer(id)) map.setLayerZoomRange(id, 0, 12.4);
        }
      }).catch((error) => console.error(error));
    };
    if (typeof requestIdleCallback === "function") requestIdleCallback(rest);
    else setTimeout(rest, 400);
  }

  function addLayers() {
    addVectorLayers();
    map.addLayer({
      id: "pins",
      type: "symbol",
      source: "pins",
      filter: ["!=", ["get", "shape"], "drop"],
      layout: {
        "icon-image": ["get", "marker"],
        "icon-anchor": "center",
        "icon-size": 1,
        "icon-overlap": "never",
        "icon-padding": [-8, -8, -8, -8],
        "symbol-sort-key": ["get", "priority"],
        "symbol-z-order": "auto",
      },
      paint: {},
    });
    map.addLayer({
      id: "pin-labels",
      type: "symbol",
      source: "pins",
      layout: {
        "text-field": ["get", "name"],
        "text-font": ["Open Sans Bold"],
        "text-size": 13.5,
        "text-anchor": "left",
        "text-offset": [0.8, 0],
        "text-justify": "left",
        "text-max-width": 9,
        "text-overlap": "never",
        "text-padding": 1,
        "text-optional": true,
        "symbol-sort-key": ["get", "priority"],
      },
      paint: {
        "text-color": ["to-color", ["get", "color"]],
        "text-halo-color": "#ffffff",
        "text-halo-width": 1.5,
      },
    });
    map.addLayer({
      id: "pins-drop",
      type: "symbol",
      source: "pins",
      filter: ["==", ["get", "shape"], "drop"],
      layout: {
        "icon-image": ["get", "marker"],
        "icon-anchor": "bottom",
        "icon-size": 1,
        "icon-overlap": "always",
        "symbol-sort-key": ["get", "priority"],
      },
      paint: {},
    });
    const labelSpecs = [
      ["leonida", 22, "Open Sans Bold", [[7.6, 0], [8.15, 1], [8.85, 1], [9.5, 0]], true],
      ["region", 18, "Open Sans Bold", [[7.6, 0], [8.15, 1], [11.15, 1], [12.05, 0]], true],
      ["county-fade", 15, "Open Sans Bold", [[8.5, 0], [9.15, 1], [10.6, 1], [11.45, 0]], false],
      ["county", 15, "Open Sans Bold", [[8.5, 0], [9.15, 1], [12.0, 1], [12.85, 0]], false],
      ["town", 13.5, "Open Sans Regular", [[9.65, 0], [10.35, 1]], false],
      ["d11", 12.5, "Open Sans Regular", [[10.6, 0], [11.3, 1]], false],
      ["d12", 12.5, "Open Sans Regular", [[11.55, 0], [12.3, 1]], false],
      ["d13", 12.5, "Open Sans Regular", [[12.55, 0], [13.3, 1]], false],
    ];
    for (const [id, size, font, stops, overlap] of labelSpecs) {
      map.addLayer({
        id: `label-${id}`,
        type: "symbol",
        source: `lab-${id}`,
        layout: {
          "text-field": ["get", "name"],
          "text-font": [font],
          "text-size": size,
          "text-allow-overlap": overlap,
          "text-optional": !overlap,
          "text-padding": overlap ? 1 : 6,
          "text-max-width": 12,
          "text-letter-spacing": id === "leonida" || id === "region" ? 0.04 : 0,
        },
        paint: noFade({
          "text-color": "#202124",
          "text-halo-color": "#ffffff",
          "text-halo-width": id === "leonida" ? 2 : 1.5,
          "text-opacity": opacity(stops),
        }),
      });
    }
    map.addLayer({
      id: "selected-pin",
      type: "symbol",
      source: "selected",
      layout: {
        "icon-image": ["get", "marker"],
        "icon-anchor": "bottom",
        "icon-size": 1.05,
        "icon-overlap": "always",
        "icon-ignore-placement": true,
        "text-field": ["get", "name"],
        "text-font": ["Open Sans Bold"],
        "text-size": 14,
        "text-anchor": "left",
        "text-offset": [0.9, -1.2],
        "text-justify": "left",
        "text-overlap": "always",
        "text-max-width": 10,
      },
      paint: noFade({
        "icon-opacity": 1,
        "text-color": "#202124",
        "text-halo-color": "#ffffff",
        "text-halo-width": 1.6,
        "text-opacity": 1,
      }),
    });

    map.addLayer({
      id: "me-halo",
      type: "circle",
      source: "me",
      paint: {
        "circle-radius": 22,
        "circle-color": "#1A73E8",
        "circle-opacity": 0.28,
      },
    });
    map.addLayer({
      id: "me-dot",
      type: "circle",
      source: "me",
      paint: {
        "circle-radius": 8,
        "circle-color": "#1A73E8",
        "circle-stroke-width": 3,
        "circle-stroke-color": "#ffffff",
      },
    });

    for (const id of ["label-leonida", "label-region", "label-county-fade", "label-county", "label-town", "label-d11", "label-d12", "label-d13", "selected-pin", "me-halo", "me-dot"]) {
      if (map.getLayer(id)) map.moveLayer(id);
    }
    map.on("click", (event) => {
      if (map.__skipClick) {
        map.__skipClick = false;
        return;
      }
      if (hitHere(event.point)) {
        hooks.onHere?.();
        return;
      }
      if (hooks.isPlacing?.()) {
        hooks.onMapTap?.(event.lngLat);
        return;
      }
      const layers = ["selected-pin", "pins-drop", "pins"].filter((id) => map.getLayer(id));
      const hits = map.queryRenderedFeatures(event.point, { layers });
      if (!hits.length) {
        hooks.onBackground?.();
        return;
      }
      hooks.onPlace?.(hits[0].properties.id);
    });
    for (const id of ["pins", "pins-drop", "selected-pin", "me-dot", "me-halo"]) {
      map.on("mouseenter", id, () => { map.getCanvas().style.cursor = "pointer"; });
      map.on("mouseleave", id, () => { map.getCanvas().style.cursor = ""; });
    }
    syncVisibility();
  }

  let tax = {};

  function metaFor(place) {
    return tax[place.categoryKey] || { icon: "location_on", color: "#EA4335", sub: "places-poi" };
  }

  function markerShape(meta, place) {
    if (place.shape === "drop") return "drop";
    if (meta.icon === "park" || meta.sub === "collectibles-waink") return "circle";
    return "badge";
  }

  function markerName(shape, icon, color) {
    return `mk-${shape}-${icon}-${String(color).replace("#", "")}`;
  }

  function feature(place) {
    const meta = metaFor(place);
    const shape = markerShape(meta, place);
    const color = meta.color || "#EA4335";
    return {
      type: "Feature",
      id: place.id,
      properties: {
        id: place.id,
        name: place.name,
        category: place.category,
        categoryKey: place.categoryKey,
        chip: place.chip,
        area: place.area,
        icon: meta.icon,
        color,
        shape,
        marker: markerName(shape, meta.icon, color),
        priority: Number.isFinite(place.priority) ? place.priority : (PRIORITY[place.chip] ?? 8),
      },
      geometry: { type: "Point", coordinates: [place.lng, place.lat] },
    };
  }

  function collection(features) {
    return { type: "FeatureCollection", features };
  }

  function applyData(data) {
    queued = data;
    chips = new Map((data.chips || []).map((chip) => [chip.id, chip]));
    master = data.places.map((place) => feature(place));
    const buckets = {
      leonida: [], region: [], "county-fade": [], county: [], town: [], d11: [], d12: [], d13: [],
    };
    for (const label of data.labels) {
      const item = {
        type: "Feature",
        properties: { name: label.name },
        geometry: { type: "Point", coordinates: [label.lng, label.lat] },
      };
      if (label.tier === "region" && label.z1) buckets.leonida.push(item);
      else if (label.tier === "region") buckets.region.push(item);
      else if (label.tier === "county" && label.z1) buckets["county-fade"].push(item);
      else if (label.tier === "county") buckets.county.push(item);
      else if (label.tier === "town") buckets.town.push(item);
      else if ((label.z0 || 12) <= 11) buckets.d11.push(item);
      else if (label.z0 === 12) buckets.d12.push(item);
      else buckets.d13.push(item);
    }
    for (const [id, features] of Object.entries(buckets)) {
      map.getSource(`lab-${id}`).setData(collection(features));
    }
    refreshFilters();
  }

  let focus = null;

  let allowed = null;

  const SAVED_COLOR = "#0D9488";
  let savedIds = new Set();
  let showSaved = false;

  function savedFeature(item) {
    return {
      ...item,
      properties: {
        ...item.properties,
        icon: "bookmark",
        color: SAVED_COLOR,
        shape: "badge",
        marker: markerName("badge", "bookmark", SAVED_COLOR),
        priority: 0,
      },
    };
  }

  function refreshFilters() {
    if (!ready) return;
    let places = master;
    if (focus) places = focus;
    else if (allowed) places = master.filter((item) => allowed.has(item.properties.categoryKey));
    else places = master.filter((item) => enabled.has(item.properties.chip));
    if (showSaved && savedIds.size) {
      const byId = new Map(places.map((item) => [item.properties.id, item]));
      for (const item of master) {
        if (savedIds.has(item.properties.id)) byId.set(item.properties.id, savedFeature(item));
      }
      places = [...byId.values()];
    }
    map.getSource("pins").setData(collection(places));
  }

  function syncVisibility() {
    if (!ready) return;
    const show = (ids, on) => {
      for (const id of ids) if (map.getLayer(id)) map.setLayoutProperty(id, "visibility", on ? "visible" : "none");
    };
    show(["label-leonida", "label-region", "label-county-fade", "label-county"], flags.regions);
    show(["label-town"], flags.towns);
    show(["label-d11", "label-d12", "label-d13"], flags.districts);
    show(["pin-labels"], flags.pinLabels);
    if (map.getLayer("tiles")) {
      const on = flags.overlay || original.on;
      map.setLayoutProperty("tiles", "visibility", on ? "visible" : "none");
      map.setPaintProperty("tiles", "raster-opacity", original.on ? original.opacity : 0.82);
      if (original.on && map.getLayer("road-motor-case")) map.moveLayer("tiles", "road-motor-case");
      else if (on && map.getLayer("vec-roads-surface")) map.moveLayer("tiles", "vec-roads-surface");
      for (const id of ["pins", "pin-labels", "pins-drop", "label-leonida", "label-region", "label-county-fade", "label-county", "label-town", "label-d11", "label-d12", "label-d13", "selected-pin"]) {
        if (map.getLayer(id)) map.moveLayer(id);
      }
    }
  }

  function applyTheme() {
    if (!ready) return;
    const dark = darkScheme();
    const scale = fontScale();
    const text = dark ? "#f1f3f4" : "#202124";
    const halo = dark ? "#202124" : "#ffffff";
    const haloWidth = window.matchMedia("(prefers-contrast: more)").matches ? 2.3 : (dark ? 1.9 : 1.45);
    const hereColor = dark ? "#8AB4F8" : "#1A73E8";
    const palette = vectorPalette(dark);
    if (map.getLayer("ocean")) map.setPaintProperty("ocean", "background-color", palette.water);
    for (const [id, prop, key] of vectorColors) {
      if (map.getLayer(id)) map.setPaintProperty(id, prop, palette[key]);
    }
    if (map.getLayer("me-dot")) {
      map.setPaintProperty("me-dot", "circle-color", hereColor);
      map.setPaintProperty("me-halo", "circle-color", hereColor);
      map.setPaintProperty("me-dot", "circle-stroke-color", dark ? "#202124" : "#ffffff");
    }
    const textLayers = [
      ["pin-labels", 13.5],
      ["selected-pin", 14],
      ["label-leonida", 22],
      ["label-region", 18],
      ["label-county-fade", 15],
      ["label-county", 15],
      ["label-town", 13.5],
      ["label-d11", 12.5],
      ["label-d12", 12.5],
      ["label-d13", 12.5],
    ];
    for (const [id, size] of textLayers) {
      if (!map.getLayer(id)) continue;
      const pinText = id === "pin-labels" || id === "selected-pin";
      map.setPaintProperty(id, "text-color", pinText ? ["to-color", ["get", "color"]] : text);
      map.setPaintProperty(id, "text-halo-color", pinText ? (dark ? "#202124" : "#ffffff") : halo);
      map.setPaintProperty(id, "text-halo-width", pinText ? (dark ? 1.7 : 1.45) : haloWidth);
      map.setLayoutProperty(id, "text-size", size * scale);
    }
    const contrast = window.matchMedia("(prefers-contrast: more)").matches;
    const nameSize = 12 * scale;
    for (const id of ["road-name-primary", "road-name-secondary", "road-name-residential", "road-name-motorway"]) {
      if (!map.getLayer(id)) continue;
      map.setLayoutProperty(id, "text-size", contrast ? Math.max(nameSize, 14) : nameSize);
      map.setPaintProperty(id, "text-color", dark || contrast ? (dark ? "#FFFFFF" : "#202124") : "#3C4043");
      map.setPaintProperty(id, "text-halo-color", dark ? "#101820" : "#ffffff");
      map.setPaintProperty(id, "text-halo-width", contrast ? 2.4 : 1.6);
    }
  }

  function chromePadding(bottomOverride) {
    const height = map.getContainer().clientHeight || window.innerHeight;
    const chrome = document.querySelector(".chrome");
    let top = 120;
    if (chrome && getComputedStyle(chrome).opacity !== "0") {
      top = Math.ceil(chrome.getBoundingClientRect().bottom) + 10;
    } else {
      top = 28 + (parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--sat")) || 0);
    }
    let bottom = bottomOverride == null ? 24 : bottomOverride;
    const maxBottom = Math.max(0, height - top - 90);
    bottom = clamp(bottom, 0, maxBottom);
    return { top, bottom, left: 16, right: 58 };
  }

  function afterLoad(fn) {
    if (ready) fn();
    else map.once("load", fn);
  }

  function fitIsland(animate) {
    afterLoad(() => {
      const pad = chromePadding(24);
      const width = map.getContainer().clientWidth || window.innerWidth;
      const height = map.getContainer().clientHeight || window.innerHeight;
      const availW = Math.max(120, width - pad.left - pad.right);
      const availH = Math.max(120, height - pad.top - pad.bottom);
      // The whole published map is one tile across at zoom 8.
      const zoom = clamp(Math.min(Math.log2(availW), Math.log2(availH)), map.getMinZoom(), 10.5);
      const camera = {
        center: [(BOUNDS.minLng + BOUNDS.maxLng) / 2, (BOUNDS.minLat + BOUNDS.maxLat) / 2],
        zoom,
        bearing: 0,
        pitch: 0,
        padding: pad,
      };
      if (animate && !reduced()) map.easeTo({ ...camera, duration: 650 });
      else map.jumpTo(camera);
    });
  }

  function flyTo(lng, lat, bottomPx) {
    afterLoad(() => {
      const zoom = clamp(Math.max(map.getZoom(), 16.15), map.getMinZoom(), 18.25);
      const options = {
        center: [lng, lat],
        zoom,
        padding: chromePadding(bottomPx),
        essential: true,
      };
      if (reduced()) map.jumpTo(options);
      else map.easeTo({ ...options, duration: 700 });
    });
  }

  function select(place) {
    afterLoad(() => {
      if (!place) {
        map.getSource("selected").setData(EMPTY);
        return;
      }
      map.getSource("selected").setData(collection([feature({ ...place, shape: "drop" })]));
      if (map.getLayer("pins")) map.setFilter("pins", ["all", ["!=", ["get", "shape"], "drop"], ["!=", ["get", "id"], place.id]]);
      if (map.getLayer("pins-drop")) map.setFilter("pins-drop", ["all", ["==", ["get", "shape"], "drop"], ["!=", ["get", "id"], place.id]]);
      if (map.getLayer("pin-labels")) map.setFilter("pin-labels", ["!=", ["get", "id"], place.id]);
    });
  }

  function clearSelect() {
    afterLoad(() => {
      map.getSource("selected").setData(EMPTY);
      if (map.getLayer("pins")) map.setFilter("pins", ["!=", ["get", "shape"], "drop"]);
      if (map.getLayer("pins-drop")) map.setFilter("pins-drop", ["==", ["get", "shape"], "drop"]);
      if (map.getLayer("pin-labels")) map.setFilter("pin-labels", null);
    });
  }

  function hitHere(point) {
    if (!ready || !here || !map.getLayer("me-dot")) return false;
    const x = Array.isArray(point) ? point[0] : point.x;
    const y = Array.isArray(point) ? point[1] : point.y;
    const hits = map.queryRenderedFeatures([[x - 24, y - 24], [x + 24, y + 24]], { layers: ["me-dot", "me-halo"] });
    return hits.length > 0;
  }

  function setHere(lngLat) {
    afterLoad(() => {
      here = lngLat;
      const data = lngLat
        ? collection([{
          type: "Feature",
          properties: { name: "My location" },
          geometry: { type: "Point", coordinates: [lngLat.lng, lngLat.lat] },
        }])
        : EMPTY;
      map.getSource("me").setData(data);
    });
  }

  function centreOn(lng, lat) {
    afterLoad(() => {
      const zoom = clamp(Math.max(map.getZoom(), 14.8), map.getMinZoom(), 16.8);
      const options = { center: [lng, lat], zoom, padding: chromePadding(24), essential: true };
      if (reduced()) map.jumpTo(options);
      else map.easeTo({ ...options, duration: 650 });
    });
  }

  function getCenter() {
    const center = map.getCenter();
    return { lng: center.lng, lat: center.lat };
  }

  return {
    map,
    setData(data) {
      if (!ready) queued = data;
      else applyData(data);
    },
    setEnabled(ids) {
      enabled.clear();
      ids.forEach((id) => enabled.add(id));
      if (!focus) refreshFilters();
    },
    setFocus(places, drop) {
      focus = places ? places.map((place) => feature(drop ? { ...place, shape: "drop" } : place)) : null;
      refreshFilters();
    },
    setAllowed(keys) {
      allowed = keys ? new Set(keys) : null;
      if (!focus) refreshFilters();
    },
    setSaved(ids) {
      savedIds = new Set(ids || []);
      if (showSaved) refreshFilters();
    },
    setShowSaved(on) {
      showSaved = !!on;
      refreshFilters();
    },
    prepare(byKey) {
      tax = byKey || {};
      const pairs = new Map();
      Object.values(tax).forEach((meta) => {
        if (meta && meta.icon && meta.color) pairs.set(`${meta.icon}|${meta.color}`, meta);
      });
      pairs.set(`bookmark|${SAVED_COLOR}`, { icon: "bookmark", color: SAVED_COLOR });
      return Promise.all([...pairs.values()].map((meta) => buildMarker(meta.icon, meta.color)));
    },
    getBounds() {
      const bounds = map.getBounds();
      return { west: bounds.getWest(), south: bounds.getSouth(), east: bounds.getEast(), north: bounds.getNorth() };
    },
    onMoveEnd(fn) {
      map.on("moveend", fn);
    },
    setFlags(next) {
      Object.assign(flags, next);
      syncVisibility();
    },
    setOriginal(next) {
      original = { on: !!next.on, opacity: Number(next.opacity) || 0.75 };
      syncVisibility();
    },
    select,
    clearSelect,
    flyTo,
    fitIsland,
    setHere,
    centreOn,
    getCenter,
    zoomBy(delta) {
      const zoom = clamp(map.getZoom() + delta, map.getMinZoom(), map.getMaxZoom());
      if (reduced()) map.jumpTo({ zoom });
      else map.easeTo({ zoom, duration: 220 });
    },
    applyTheme,
  };
}

function installGestures(map, handlers) {
  const el = map.getCanvasContainer();
  el.style.touchAction = "none";
  let tap = null;
  let one = null;
  let drag = null;
  let duo = null;
  let hold = null;
  let meDrag = null;

  const cancelHold = () => {
    if (!hold) return;
    clearTimeout(hold.timer);
    hold = null;
  };

  const point = (touch) => {
    const rect = el.getBoundingClientRect();
    return [touch.clientX - rect.left, touch.clientY - rect.top];
  };

  el.addEventListener("touchstart", (event) => {
    if (event.touches.length >= 2) {
      if (drag) {
        drag = null;
        if (!map.dragPan.isEnabled()) map.dragPan.enable();
      }
      const [a, b] = event.touches;
      duo = {
        t: performance.now(),
        ax: a.clientX,
        ay: a.clientY,
        bx: b.clientX,
        by: b.clientY,
        moved: false,
      };
      tap = null;
      one = null;
      cancelHold();
      if (meDrag) {
        meDrag = false;
        if (!map.dragPan.isEnabled()) map.dragPan.enable();
      }
      return;
    }
    const touch = event.touches[0];
    one = { x: touch.clientX, y: touch.clientY, moved: false };
    const now = performance.now();
    const at = point(touch);
    if (handlers.hitHere?.(at)) {
      cancelHold();
      meDrag = true;
      map.dragPan.disable();
      map.armSkip?.();
      return;
    }
    const start = point(touch);
    hold = {
      x: touch.clientX,
      y: touch.clientY,
      moved: false,
      fired: false,
      timer: setTimeout(() => {
        if (!hold || hold.moved) return;
        hold.fired = true;
        map.armSkip?.();
        handlers.onLongPress?.(map.unproject(start));
      }, 560),
    };
    if (tap && now - tap.t < 280 && Math.hypot(touch.clientX - tap.x, touch.clientY - tap.y) < 32) {
      cancelHold();
      drag = {
        y: touch.clientY,
        zoom: map.getZoom(),
        around: map.unproject(point(touch)),
        moved: false,
        lastY: touch.clientY,
        lastT: now,
        vel: 0,
      };
      map.dragPan.disable();
      tap = null;
    }
  }, { passive: true });

  el.addEventListener("touchmove", (event) => {
    if (event.touches.length >= 2) {
      if (duo) {
        const [a, b] = event.touches;
        if (Math.hypot(a.clientX - duo.ax, a.clientY - duo.ay) > 12 || Math.hypot(b.clientX - duo.bx, b.clientY - duo.by) > 12) {
          duo.moved = true;
        }
      }
      return;
    }
    const touch = event.touches[0];
    if (meDrag) {
      event.preventDefault();
      handlers.onHereMove?.(map.unproject(point(touch)));
      return;
    }
    if (one && Math.hypot(touch.clientX - one.x, touch.clientY - one.y) > 10) one.moved = true;
    if (hold && Math.hypot(touch.clientX - hold.x, touch.clientY - hold.y) > 12) {
      hold.moved = true;
      cancelHold();
    }
    if (!drag) return;
    const dy = drag.y - touch.clientY;
    if (Math.abs(dy) > 6) drag.moved = true;
    if (!drag.moved) return;
    event.preventDefault();
    const now = performance.now();
    drag.vel = (drag.lastY - touch.clientY) / Math.max(1, now - drag.lastT);
    drag.lastY = touch.clientY;
    drag.lastT = now;
    const zoom = clamp(drag.zoom + dy / 168, map.getMinZoom(), map.getMaxZoom());
    map.jumpTo({ zoom, around: drag.around });
  }, { passive: false });

  el.addEventListener("touchend", (event) => {
    if (meDrag && event.touches.length === 0) {
      const touch = event.changedTouches[0];
      handlers.onHereMoveEnd?.(map.unproject(point(touch)));
      meDrag = false;
      if (!map.dragPan.isEnabled()) map.dragPan.enable();
      map.armSkip?.();
      one = null;
      tap = null;
      return;
    }
    if (hold?.fired) {
      cancelHold();
      tap = null;
      one = null;
      return;
    }
    cancelHold();
    if (event.touches.length === 0 && duo && !duo.moved && performance.now() - duo.t < 280) {
      const rect = el.getBoundingClientRect();
      const around = map.unproject([
        (duo.ax + duo.bx) / 2 - rect.left,
        (duo.ay + duo.by) / 2 - rect.top,
      ]);
      map.easeTo({
        zoom: Math.max(map.getMinZoom(), map.getZoom() - 1),
        around,
        duration: reduced() ? 0 : 260,
      });
      duo = null;
      tap = null;
    }
    if (event.touches.length < 2) duo = null;
    if (drag && event.touches.length === 0) {
      if (!drag.moved) {
        map.easeTo({
          zoom: Math.min(map.getMaxZoom(), drag.zoom + 1),
          around: drag.around,
          duration: reduced() ? 0 : 280,
        });
      } else if (Math.abs(drag.vel) > 0.25) {
        const extra = clamp(drag.vel * 80, -0.8, 0.8);
        map.easeTo({
          zoom: clamp(map.getZoom() + extra, map.getMinZoom(), map.getMaxZoom()),
          around: drag.around,
          duration: reduced() ? 0 : 200,
        });
      }
      drag = null;
      if (!map.dragPan.isEnabled()) map.dragPan.enable();
      one = null;
      return;
    }
    if (event.touches.length === 0 && one && !one.moved) {
      tap = { x: one.x, y: one.y, t: performance.now() };
    }
    if (event.touches.length === 0) one = null;
  }, { passive: true });

  el.addEventListener("pointerdown", (event) => {
    if (event.pointerType === "touch") return;
    const at = point(event);
    if (handlers.hitHere?.(at)) {
      meDrag = true;
      map.dragPan.disable();
      map.armSkip?.();
      el.setPointerCapture(event.pointerId);
      return;
    }
    hold = {
      x: event.clientX,
      y: event.clientY,
      moved: false,
      fired: false,
      timer: setTimeout(() => {
        if (!hold || hold.moved) return;
        hold.fired = true;
        map.armSkip?.();
        handlers.onLongPress?.(map.unproject(point(event)));
      }, 560),
    };
  });
  el.addEventListener("pointermove", (event) => {
    if (event.pointerType === "touch") return;
    if (meDrag) {
      handlers.onHereMove?.(map.unproject(point(event)));
      return;
    }
    if (hold && Math.hypot(event.clientX - hold.x, event.clientY - hold.y) > 12) {
      hold.moved = true;
      cancelHold();
    }
  });
  el.addEventListener("pointerup", (event) => {
    if (event.pointerType === "touch") return;
    if (meDrag) {
      handlers.onHereMoveEnd?.(map.unproject(point(event)));
      meDrag = false;
      if (!map.dragPan.isEnabled()) map.dragPan.enable();
    }
    if (hold?.fired) tap = null;
    cancelHold();
  });

  el.addEventListener("dblclick", (event) => {
    if (event.pointerType === "touch" || event.sourceCapabilities?.firesTouchEvents) return;
    event.preventDefault();
    const rect = el.getBoundingClientRect();
    map.easeTo({
      zoom: Math.min(map.getMaxZoom(), map.getZoom() + 1),
      around: map.unproject([event.clientX - rect.left, event.clientY - rect.top]),
      duration: reduced() ? 0 : 280,
    });
  });
}
