import { createMap } from "./map.js";
import { createSheet } from "./sheet.js";

const LAYER_KEY = "leonida-map-layers-v1";
const SAVE_KEY = "leonida-map-saved-v1";
const SAVED_CHIP_KEY = "leonida-map-saved-chip-v1";
const HERE_KEY = "leonida-map-here-v1";

const state = {
  places: [],
  byId: new Map(),
  chips: [],
  enabled: new Set(),
  labels: { regions: true, towns: true, districts: true, pinLabels: true, overlay: false },
  saved: new Set(),
  showSaved: false,
  here: null,
  placing: false,
  activeSuggest: -1,
  taxonomy: null,
  allowed: new Set(),
  activeChip: null,
};

const suggestEl = document.getElementById("suggest");
const input = document.getElementById("q");
const clearBtn = document.getElementById("clear");
const chipsEl = document.getElementById("chips");
const layersEl = document.getElementById("layers");
const layersBody = document.getElementById("layers-body");
const layersBtn = document.getElementById("layers-btn");

function readJson(key, fallback) {
  try {
    const value = JSON.parse(localStorage.getItem(key) || "null");
    return value ?? fallback;
  } catch {
    return fallback;
  }
}

state.saved = new Set(readJson(SAVE_KEY, []).filter((id) => typeof id === "string" && id.length < 80));
state.showSaved = readJson(SAVED_CHIP_KEY, false) === true;

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[char]));
}

let toastTimer = 0;
function toast(message) {
  const el = document.getElementById("toast");
  el.textContent = message;
  el.classList.add("is-on");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("is-on"), 2200);
}

function persist() {
  const chips = {};
  for (const chip of state.chips) chips[chip.id] = state.enabled.has(chip.id);
  localStorage.setItem(LAYER_KEY, JSON.stringify({ labels: state.labels, chips }));
}

function colorFor(id) {
  return state.chips.find((chip) => chip.id === id)?.pin || "#EA4335";
}

document.addEventListener("touchmove", (event) => {
  if (event.touches.length > 1) event.preventDefault();
}, { passive: false });
document.addEventListener("gesturestart", (event) => event.preventDefault());
window.addEventListener("wheel", (event) => {
  if (event.ctrlKey) event.preventDefault();
}, { passive: false });

let mapReady = false;
let dataReady = false;
function markReady() {
  if (mapReady && dataReady) {
    document.body.classList.add("is-ready");
    window.__ready = true;
  }
}

const mapApi = createMap(document.getElementById("map"), {
  onPlace: (id) => openPlace(state.byId.get(id)),
  onBackground: () => {
    dismissSuggest();
    closeLayers();
    closeLoc();
    sheet.collapse();
  },
  onLongPress: (lngLat) => setHere(lngLat.lng, lngLat.lat),
  onMapTap: (lngLat) => {
    if (state.placing) setHere(lngLat.lng, lngLat.lat);
  },
  isPlacing: () => state.placing,
  onHere: () => openLoc(),
  onHereMove: (lngLat) => rememberHere(lngLat.lng, lngLat.lat, false),
  onHereMoveEnd: (lngLat) => rememberHere(lngLat.lng, lngLat.lat, true),
  onGlFail: () => {
    const note = document.createElement("p");
    note.className = "map-error";
    note.textContent = "This browser couldn’t draw the map.";
    document.body.append(note);
  },
  onReady: () => {
    mapReady = true;
    markReady();
  },
});

const codexToggle = document.getElementById("codex-toggle");
if (codexToggle) {
  codexToggle.addEventListener("click", () => {
    const on = codexToggle.getAttribute("aria-pressed") !== "true";
    codexToggle.setAttribute("aria-pressed", on ? "true" : "false");
    for (const id of ["codex-0", "codex-1"]) {
      if (mapApi.map.getLayer(id)) mapApi.map.setLayoutProperty(id, "visibility", on ? "visible" : "none");
    }
  });
}

const sheet = createSheet({
  places: () => state.places,
  color: colorFor,
  isSaved: (place) => state.saved.has(place.id),
  onToggleSave: (place) => {
    if (state.saved.has(place.id)) {
      state.saved.delete(place.id);
      toast("Removed from saved");
    } else {
      state.saved.add(place.id);
      toast("Saved");
    }
    localStorage.setItem(SAVE_KEY, JSON.stringify([...state.saved]));
    mapApi.setSaved([...state.saved]);
    renderYou();
  },
  onShare: sharePlace,
  onGoTo: (place, bottom) => mapApi.flyTo(place.lng, place.lat, bottom),
  onPlace: (id) => openPlace(state.byId.get(id)),
  onClosed: () => {
    mapApi.clearSelect();
    if (location.hash.startsWith("#p=")) history.replaceState(null, "", location.pathname + location.search);
  },
});

function openPlace(place) {
  if (!place) return;
  hideList();
  state.suspendArea = true;
  closeLayers();
  closeLoc();
  setPlacing(false);
  if (!state.enabled.has(place.chip)) {
    state.enabled.add(place.chip);
    persist();
    renderChips();
    renderLayers();
    mapApi.setEnabled(state.enabled);
  }
  const bottom = sheet.open(place);
  mapApi.select(place);
  mapApi.flyTo(place.lng, place.lat, bottom);
  history.replaceState(null, "", `#p=${encodeURIComponent(place.id)}`);
}

async function sharePlace(place) {
  const url = new URL(location.href);
  url.hash = `p=${encodeURIComponent(place.id)}`;
  const payload = { title: place.name, text: `${place.name}, ${place.category}`, url: url.toString() };
  try {
    if (navigator.share) {
      await navigator.share(payload);
      return;
    }
  } catch (error) {
    if (error?.name === "AbortError") return;
  }
  try {
    await navigator.clipboard.writeText(url.toString());
    toast("Link copied");
  } catch {
    toast("Couldn’t copy the link");
  }
}

function renderChips() {
  const highlights = state.taxonomy?.highlights || [];
  const saved = `
    <button type="button" class="chip${state.showSaved ? " is-on" : ""}" data-chip="saved" aria-pressed="${state.showSaved}">
      <span class="chip-ico" style="--ico:url('../vendor/icons/bookmark.svg')"></span>
      <span>Saved</span>
      ${state.showSaved ? '<span class="chip-x" aria-hidden="true">×</span>' : ""}
    </button>`;
  chipsEl.innerHTML = saved + highlights.map((chip) => `
    <button type="button" class="chip${state.activeChip === chip.id ? " is-on" : ""}" data-chip="${chip.id}" aria-pressed="${state.activeChip === chip.id}">
      <span class="chip-ico" style="--ico:url('../vendor/icons/${chip.icon}.svg')"></span>
      <span>${escapeHtml(chip.label)}</span>
      ${state.activeChip === chip.id ? '<span class="chip-x" aria-hidden="true">×</span>' : ""}
    </button>`).join("");
}

function toggleSaved() {
  state.showSaved = !state.showSaved;
  localStorage.setItem(SAVED_CHIP_KEY, JSON.stringify(state.showSaved));
  mapApi.setShowSaved(state.showSaved);
  renderChips();
}

function toggleChip(id) {
  const chip = state.taxonomy?.highlights.find((item) => item.id === id);
  if (!chip) return;
  if (state.activeChip === id) {
    state.activeChip = null;
    state.focusKind = "";
    mapApi.setFocus(null);
    hideList();
    document.getElementById("area-pill").hidden = true;
  } else {
    state.activeChip = id;
    const keys = new Set(chip.keys);
    const places = state.places.filter((place) => keys.has(place.categoryKey));
    const ranked = rankPlaces(places);
    showPins(ranked);
    armSearch(id);
    state.suggestKind = id;
    state.activeSuggest = -1;
    renderSuggest(ranked.slice(0, 8), "", chip.label);
  }
  renderChips();
}

chipsEl.addEventListener("click", (event) => {
  const button = event.target.closest("[data-chip]");
  if (!button) return;
  if (button.dataset.chip === "saved") toggleSaved();
  else toggleChip(button.dataset.chip);
});
document.getElementById("you-avatar").addEventListener("click", () => showTab("you"));

const labelRows = [
  ["regions", "Region names", "Counties and the large places"],
  ["towns", "Town names", "Shown as you zoom in"],
  ["districts", "District names", "Neighbourhoods at closer zoom"],
  ["pinLabels", "Place names", "Labels next to pins when zoomed in"],
  ["overlay", "Original map overlay", "The game map, faintly, so you can check the tracing"],
];

function renderLayers() {
  const switches = (on) => `<span class="switch${on ? " is-on" : ""}" aria-hidden="true"><i></i></span>`;
  const labels = labelRows.map(([key, label, note]) => `
    <button type="button" class="switch-row" data-label="${key}" aria-pressed="${state.labels[key]}">
      <span class="switch-copy">${escapeHtml(label)}<small>${escapeHtml(note)}</small></span>
      ${switches(state.labels[key])}
    </button>`).join("");
  layersBody.innerHTML = `<h3>Map details</h3>${labels}<button type="button" class="reset" id="reset-layers">Reset layers</button>`;
}

layersBody.addEventListener("click", (event) => {
  const label = event.target.closest("[data-label]");
  const chip = event.target.closest("[data-chip]");
  if (label) {
    const key = label.dataset.label;
    state.labels[key] = !state.labels[key];
    persist();
    mapApi.setFlags(state.labels);
    renderLayers();
  } else if (event.target.closest("#reset-layers")) {
    state.labels = { regions: true, towns: true, districts: true, pinLabels: true, overlay: false };
    state.enabled = new Set(state.chips.filter((item) => item.defaultOn).map((item) => item.id));
    persist();
    mapApi.setFlags(state.labels);
    mapApi.setEnabled(state.enabled);
    renderChips();
    renderLayers();
  }
});

function closeLayers() {
  layersEl.hidden = true;
  layersBtn.setAttribute("aria-expanded", "false");
}
function toggleLayers() {
  layersEl.hidden = !layersEl.hidden;
  layersBtn.setAttribute("aria-expanded", layersEl.hidden ? "false" : "true");
}
layersBtn.addEventListener("click", toggleLayers);
document.getElementById("layers-close").addEventListener("click", closeLayers);
document.addEventListener("click", (event) => {
  if (layersEl.hidden) return;
  if (event.target.closest("#layers") || event.target.closest("#layers-btn")) return;
  closeLayers();
});

function highlight(text, query) {
  const source = text.toLowerCase();
  const needle = query.toLowerCase();
  const index = source.indexOf(needle);
  if (index < 0) return escapeHtml(text);
  return `${escapeHtml(text.slice(0, index))}<mark>${escapeHtml(text.slice(index, index + query.length))}</mark>${escapeHtml(text.slice(index + query.length))}`;
}

const CHIP_COLOR = {
  cars: "#1A73E8",
  weapons: "#D93025",
  shops: "#D93025",
  boats: "#1A73E8",
  aircraft: "#1A73E8",
  collectibles: "#F9AB00",
  bikes: "#1A73E8",
  food: "#E8710A",
  fuel: "#1A73E8",
  landmarks: "#188038",
  activities: "#A142F4",
  services: "#1A73E8",
  work: "#5F6368",
};

const WORD_GROUPS = [
  ["shop", "shops", "store", "stores"],
  ["gun", "guns", "weapon", "weapons"],
  ["car", "cars", "vehicle", "vehicles"],
  ["boat", "boats"],
  ["plane", "planes", "aircraft", "air"],
  ["bike", "bikes", "bicycle", "bicycles"],
  ["food", "cafe", "bar", "restaurant"],
  ["fuel", "gas", "petrol"],
  ["landmark", "landmarks"],
  ["collectible", "collectibles"],
];

function wordForms(token) {
  const group = WORD_GROUPS.find((words) => words.includes(token));
  return group || [token];
}

function matchesQuery(place, query) {
  const chip = state.chips.find((item) => item.id === place.chip);
  const blob = `${place.name} ${place.category} ${chip?.label || ""}`.toLowerCase();
  if (blob.includes(query)) return 0;
  const parts = query.split(/[^a-z0-9]+/).filter((part) => part.length > 1);
  if (!parts.length || !parts.every((part) => wordForms(part).some((word) => blob.includes(word)))) return 9;
  return place.name.toLowerCase().includes(query) ? 1 : 2;
}

function lngLatToGame(lng, lat) {
  const n = 256;
  const r = (lng + 180) / 360;
  const i = 0.5 * (1 - Math.asinh(Math.tan((lat * Math.PI) / 180)) / Math.PI);
  return {
    x: -15872 + (r * n - 127) * 24576,
    y: 13312 - (i * n - 127) * 24576,
  };
}

function formatDistance(metres) {
  if (!Number.isFinite(metres)) return "";
  if (metres < 30) return "Here";
  if (metres < 950) return `${Math.max(10, Math.round(metres / 10) * 10)} m`;
  const km = metres / 1000;
  return `${km < 10 ? km.toFixed(1) : Math.round(km)} km`;
}

function referencePoint() {
  if (state.here) return state.here;
  const center = mapApi.getCenter();
  return { ...center, ...lngLatToGame(center.lng, center.lat) };
}

function metresFrom(place, origin) {
  return Math.hypot(place.x - origin.x, place.y - origin.y);
}

function inView(place, bounds) {
  return place.lng >= bounds.west && place.lng <= bounds.east && place.lat >= bounds.south && place.lat <= bounds.north;
}

function rankPlaces(places) {
  const origin = referencePoint();
  return places
    .map((place) => ({ place, metres: metresFrom(place, origin) }))
    .sort((a, b) => a.metres - b.metres || a.place.name.localeCompare(b.place.name, "en-GB"));
}

function showPins(places, drop) {
  mapApi.setFocus(places.map(({ place, metres }) => ({ ...place, priority: metres })), drop);
}

function shiftedView(previous, next) {
  if (!previous) return false;
  const width = Math.max(previous.east - previous.west, 1e-9);
  const height = Math.max(previous.north - previous.south, 1e-9);
  const nextWidth = Math.max(next.east - next.west, 1e-9);
  const zoomChanged = Math.abs(Math.log(nextWidth / width)) > 0.22;
  const oldLng = (previous.west + previous.east) / 2;
  const oldLat = (previous.south + previous.north) / 2;
  const lng = (next.west + next.east) / 2;
  const lat = (next.south + next.north) / 2;
  const panned = Math.abs(lng - oldLng) / width > 0.12 || Math.abs(lat - oldLat) / height > 0.12;
  return zoomChanged || panned;
}

function armSearch(kind) {
  state.focusKind = kind;
  state.searchBounds = mapApi.getBounds();
  document.getElementById("area-pill").hidden = true;
}

function suggestions(query, bounds = mapApi.getBounds()) {
  const needle = query.trim().toLowerCase();
  if (!needle) return [];
  const matches = [];
  for (const place of state.places) {
    const score = matchesQuery(place, needle);
    if (score === 9) continue;
    matches.push({ place, score });
  }
  const visible = matches.filter((item) => inView(item.place, bounds));
  const pool = visible.length ? visible : matches;
  const ranked = rankPlaces(pool.map((item) => item.place)).map((item) => ({
    ...item,
    score: pool.find((row) => row.place === item.place)?.score ?? 2,
  }));
  ranked.sort((a, b) => a.metres - b.metres || a.score - b.score);
  const pinPool = (visible.length ? visible : matches).map((item) => item.place);
  state.activeChip = null;
  renderChips();
  showPins(rankPlaces(pinPool), true);
  armSearch("search");
  return ranked.slice(0, 8);
}

function nearestInChip(chip, bounds = mapApi.getBounds()) {
  const all = state.places.filter((place) => place.chip === chip.id);
  const visible = all.filter((place) => inView(place, bounds));
  const pool = visible.length ? visible : all;
  showPins(rankPlaces(pool));
  armSearch(chip.id);
  return rankPlaces(pool).slice(0, 8);
}

function hideList() {
  suggestEl.hidden = true;
  suggestEl.innerHTML = "";
  input.setAttribute("aria-expanded", "false");
  input.setAttribute("aria-activedescendant", "");
  state.activeSuggest = -1;
}

function closeSuggest() {
  hideList();
  state.suggestKind = "";
  state.focusKind = "";
  state.activeChip = null;
  document.getElementById("area-pill").hidden = true;
  mapApi.setFocus(null);
  renderChips();
}

function dismissSuggest() {
  if (state.activeChip) {
    hideList();
    document.getElementById("area-pill").hidden = true;
    return;
  }
  closeSuggest();
}

function renderSuggest(items, query, heading) {
  if (!items.length) {
    suggestEl.hidden = false;
    suggestEl.innerHTML = `${heading ? `<li class="suggest-note">${escapeHtml(heading)}</li>` : ""}<li><button type="button" disabled><span class="s-name">No places found</span></button></li>`;
    input.setAttribute("aria-expanded", "true");
    return;
  }
  suggestEl.hidden = false;
  input.setAttribute("aria-expanded", "true");
  const note = heading ? `<li class="suggest-note">${escapeHtml(heading)}</li>` : "";
  suggestEl.innerHTML = note + items.map(({ place, metres }, index) => `
    <li><button type="button" role="option" id="opt-${index}" data-id="${escapeHtml(place.id)}" aria-selected="${index === state.activeSuggest}">
      <span class="s-name">${query ? highlight(place.name, query) : escapeHtml(place.name)}</span>
      <span class="s-meta">${escapeHtml(place.category)}${place.area ? ` · ${escapeHtml(place.area)}` : ""} · ${formatDistance(metres)}</span>
    </button></li>`).join("");
}

function showNearest(chip) {
  if (!chip) return;
  state.suggestKind = chip.id;
  state.activeSuggest = -1;
  renderSuggest(nearestInChip(chip), "", `Nearest ${chip.label.toLowerCase()}`);
}

let searchTimer = 0;
input.addEventListener("input", () => {
  clearBtn.hidden = !input.value;
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    const query = input.value.trim();
    if (!query) {
      closeSuggest();
      return;
    }
    state.activeSuggest = -1;
    state.suggestKind = "search";
    renderSuggest(suggestions(query), query);
  }, 40);
});
clearBtn.addEventListener("click", () => {
  input.value = "";
  clearBtn.hidden = true;
  closeSuggest();
  input.focus();
});
suggestEl.addEventListener("click", (event) => {
  const button = event.target.closest("[data-id]");
  if (!button) return;
  const place = state.byId.get(button.dataset.id);
  if (state.suggestKind === "search") {
    input.value = place?.name || input.value;
    clearBtn.hidden = !input.value;
  }
  openPlace(place);
});
document.getElementById("search-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const items = suggestions(input.value);
  const place = items[Math.max(0, state.activeSuggest)]?.place || items[0]?.place;
  if (place) {
    input.value = place.name;
    clearBtn.hidden = false;
    closeSuggest();
    openPlace(place);
  }
});
input.addEventListener("keydown", (event) => {
  const options = [...suggestEl.querySelectorAll("[data-id]")];
  if (event.key === "ArrowDown" || event.key === "ArrowUp") {
    if (!options.length) return;
    event.preventDefault();
    const delta = event.key === "ArrowDown" ? 1 : -1;
    state.activeSuggest = (state.activeSuggest + delta + options.length) % options.length;
    options.forEach((option, index) => option.setAttribute("aria-selected", index === state.activeSuggest ? "true" : "false"));
    input.setAttribute("aria-activedescendant", options[state.activeSuggest].id);
    options[state.activeSuggest].scrollIntoView({ block: "nearest" });
  } else if (event.key === "Escape") {
    dismissSuggest();
  }
});

document.getElementById("compass-btn").addEventListener("click", () => mapApi.map.easeTo({ bearing: 0, duration: 300 }));
document.getElementById("loc-go").addEventListener("click", () => document.getElementById("centre-btn").click());
document.getElementById("mic").addEventListener("click", () => {
  const Speech = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!Speech) {
    toast("Voice search isn’t available in this browser.");
    input.focus();
    return;
  }
  const recognition = new Speech();
  recognition.lang = "en-GB";
  recognition.onresult = (event) => {
    input.value = event.results[0][0].transcript;
    input.dispatchEvent(new Event("input"));
  };
  recognition.start();
});
document.getElementById("centre-btn").addEventListener("click", () => {
  closeLayers();
  if (state.placing) {
    setPlacing(false);
    return;
  }
  if (state.here) {
    mapApi.centreOn(state.here.lng, state.here.lat);
    openLoc();
    return;
  }
  setPlacing(true);
});
document.getElementById("loc-centre").addEventListener("click", () => {
  if (state.here) mapApi.centreOn(state.here.lng, state.here.lat);
});
document.getElementById("loc-clear").addEventListener("click", () => clearHere());
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    if (!suggestEl.hidden) dismissSuggest();
    else if (!layersEl.hidden) closeLayers();
    else if (state.placing) setPlacing(false);
    else if (!locSheet.hidden) closeLoc();
    else if (sheet.mode() !== "closed") sheet.close();
  }
});

const chrome = document.querySelector(".chrome");
new ResizeObserver(() => {
  document.documentElement.style.setProperty("--chrome-bottom", `${Math.ceil(chrome.getBoundingClientRect().bottom)}px`);
}).observe(chrome);

const locSheet = document.getElementById("loc-sheet");
const locHint = document.getElementById("loc-hint");
const centreBtn = document.getElementById("centre-btn");

function setLocVisible(open) {
  const height = open ? locSheet.offsetHeight : 0;
  document.documentElement.style.setProperty("--loc-visible", `${height}px`);
}

function openLoc() {
  if (sheet.mode() !== "closed") sheet.close();
  locSheet.hidden = false;
  requestAnimationFrame(() => setLocVisible(true));
}

function closeLoc() {
  locSheet.hidden = true;
  setLocVisible(false);
}

function setPlacing(on) {
  state.placing = on;
  locHint.hidden = !on;
  centreBtn.classList.toggle("is-placing", on);
  centreBtn.setAttribute("aria-pressed", on ? "true" : "false");
  if (on) closeLoc();
}

function rememberHere(lng, lat, persistIt) {
  const game = lngLatToGame(lng, lat);
  state.here = { lng, lat, x: game.x, y: game.y };
  mapApi.setHere(state.here);
  centreBtn.classList.add("is-on");
  if (persistIt) localStorage.setItem(HERE_KEY, JSON.stringify({ lng, lat }));
}

function setHere(lng, lat) {
  setPlacing(false);
  rememberHere(lng, lat, true);
  openLoc();
}

function clearHere() {
  state.here = null;
  localStorage.removeItem(HERE_KEY);
  mapApi.setHere(null);
  centreBtn.classList.remove("is-on");
  closeLoc();
}

function restoreHere() {
  const stored = readJson(HERE_KEY, null);
  if (!stored || !Number.isFinite(stored.lng) || !Number.isFinite(stored.lat)) return;
  rememberHere(stored.lng, stored.lat, false);
}

function expand(doc) {
  return doc.places.map((row) => ({
    id: row[0],
    name: row[1],
    category: row[2],
    lng: row[3],
    lat: row[4],
    chip: row[5],
    area: row[6],
    description: doc.texts[row[7]] || "",
    categoryKey: row[8],
    x: row[9],
    y: row[10],
  }));
}

function restoreLayers(chips) {
  const stored = readJson(LAYER_KEY, null);
  state.chips = chips.map((chip) => ({ ...chip, pin: CHIP_COLOR[chip.id] || chip.pin }));
  state.enabled = new Set();
  for (const chip of chips) {
    const storedOn = stored?.chips && typeof stored.chips[chip.id] === "boolean" ? stored.chips[chip.id] : null;
    if (storedOn === null ? chip.defaultOn : storedOn) state.enabled.add(chip.id);
  }
  if (stored?.labels && typeof stored.labels === "object") {
    for (const key of Object.keys(state.labels)) {
      if (typeof stored.labels[key] === "boolean") state.labels[key] = stored.labels[key];
    }
  }
}

const FILTER_KEY = "leonida-map-keys-v1";

function defaultKeys(tax) {
  const keys = new Set();
  tax.highlights.forEach((chip) => chip.keys.forEach((key) => keys.add(key)));
  Object.entries(tax.byKey).forEach(([key, meta]) => {
    if (meta.sub === "places-food" || meta.sub === "places-shops") keys.add(key);
  });
  return keys;
}

function applyAllowed() {
  localStorage.setItem(FILTER_KEY, JSON.stringify([...state.allowed]));
  if (!state.activeChip && state.focusKind !== "search") mapApi.setAllowed([...state.allowed]);
}

function groupKeys(id) {
  const group = state.taxonomy?.groups.find((item) => item.id === id);
  if (!group) return [];
  return group.subs.flatMap((sub) => sub.categories.map((cat) => cat.key));
}

function subKeys(id) {
  for (const group of state.taxonomy?.groups || []) {
    const sub = group.subs.find((item) => item.id === id);
    if (sub) return sub.categories.map((cat) => cat.key);
  }
  return [];
}

function keysForBox(box) {
  return box.dataset.sub ? subKeys(box.dataset.sub) : groupKeys(box.dataset.group);
}

function syncFilters() {
  document.querySelectorAll("#filters-body input[data-key]").forEach((box) => {
    box.checked = state.allowed.has(box.dataset.key);
  });
  document.querySelectorAll("#filters-body input.tri").forEach((box) => {
    const keys = keysForBox(box);
    const on = keys.filter((key) => state.allowed.has(key)).length;
    box.indeterminate = on > 0 && on < keys.length;
    box.checked = keys.length > 0 && on === keys.length;
    box.setAttribute("aria-checked", box.indeterminate ? "mixed" : String(box.checked));
  });
}

function setKeys(keys, on) {
  for (const key of keys) {
    if (on) state.allowed.add(key);
    else state.allowed.delete(key);
  }
  applyAllowed();
  syncFilters();
}

function renderFilters() {
  const root = document.getElementById("filters-body");
  if (!state.taxonomy) return;
  const open = new Set([...root.querySelectorAll("details[open]")].map((el) => el.dataset.node));
  root.innerHTML = `<div class="filter-actions"><button type="button" id="show-all">Show all</button><button type="button" id="hide-all">Hide all</button></div>${
    state.taxonomy.groups.map((group) => `<details class="filter-group" data-node="${group.id}" ${open.has(group.id) ? "open" : ""}><summary><label class="tri-hit"><input class="tri" type="checkbox" data-group="${group.id}" aria-label="Select all in ${escapeHtml(group.label)}"></label><span>${escapeHtml(group.label)}</span><small>${group.count.toLocaleString("en-GB")}</small></summary>${
      group.subs.map((sub) => `<details class="filter-sub" data-node="${sub.id}" ${open.has(sub.id) ? "open" : ""}><summary><label class="tri-hit"><input class="tri" type="checkbox" data-sub="${sub.id}" aria-label="Select all in ${escapeHtml(sub.label)}"></label><span class="chip-ico" style="--ico:url('../vendor/icons/${sub.icon}.svg')"></span><span>${escapeHtml(sub.label)}</span> <small>${sub.count.toLocaleString("en-GB")}</small></summary>${
        sub.categories.map((cat) => `<label class="check-row"><input type="checkbox" data-key="${cat.key}" ${state.allowed.has(cat.key) ? "checked" : ""}><span>${escapeHtml(cat.name)}</span><small>${cat.count.toLocaleString("en-GB")}</small></label>`).join("")
      }</details>`).join("")
    }</details>`).join("")
  }`;
  syncFilters();
}

function renderYou() {
  const root = document.getElementById("you-list");
  const items = [...state.saved].map((id) => state.byId.get(id)).filter(Boolean);
  root.innerHTML = items.length
    ? items.map((place) => `<div class="you-row"><button type="button" data-open="${escapeHtml(place.id)}"><strong>${escapeHtml(place.name)}</strong><span>${escapeHtml(place.category)}${place.area ? ` · ${escapeHtml(place.area)}` : ""}</span></button><button type="button" data-remove="${escapeHtml(place.id)}">Remove</button></div>`).join("")
    : `<p class="empty">No saved places yet. Open a place and tap Save.</p>`;
}

function showTab(name) {
  document.body.dataset.tab = name;
  document.querySelectorAll(".navbtn").forEach((button) => {
    const on = button.dataset.tab === name;
    button.classList.toggle("is-on", on);
    if (on) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  });
  document.getElementById("panel-you").hidden = name !== "you";
  document.getElementById("panel-filters").hidden = name !== "filters";
  if (name === "you") renderYou();
  if (name !== "explore" && sheet.mode() !== "closed") sheet.close();
}

document.querySelector(".tabbar").addEventListener("click", (event) => {
  const button = event.target.closest("[data-tab]");
  if (button) showTab(button.dataset.tab);
});
document.getElementById("you-list").addEventListener("click", (event) => {
  const open = event.target.closest("[data-open]");
  const remove = event.target.closest("[data-remove]");
  if (open) {
    showTab("explore");
    openPlace(state.byId.get(open.dataset.open));
  } else if (remove) {
    state.saved.delete(remove.dataset.remove);
    localStorage.setItem(SAVE_KEY, JSON.stringify([...state.saved]));
    mapApi.setSaved([...state.saved]);
    renderYou();
  }
});
document.getElementById("filters-body").addEventListener("click", (event) => {
  const hit = event.target.closest(".tri-hit, input.tri");
  if (hit) {
    event.preventDefault();
    event.stopPropagation();
    const tri = hit.matches("input.tri") ? hit : hit.querySelector("input.tri");
    const keys = keysForBox(tri);
    const allOn = keys.length > 0 && keys.every((key) => state.allowed.has(key));
    setKeys(keys, !allOn);
    setTimeout(syncFilters, 0);
    return;
  }
  if (event.target.id === "show-all" || event.target.id === "hide-all") {
    state.allowed = event.target.id === "show-all" ? new Set(Object.keys(state.taxonomy.byKey)) : new Set();
    applyAllowed();
    syncFilters();
  }
});
document.getElementById("filters-body").addEventListener("change", (event) => {
  const key = event.target.dataset.key;
  if (!key) return;
  if (event.target.checked) state.allowed.add(key);
  else state.allowed.delete(key);
  applyAllowed();
  syncFilters();
});

async function load() {
  try {
    const [placesDoc, labelsDoc, taxonomy] = await Promise.all([
      fetch("data/places.json").then((response) => response.json()),
      fetch("data/labels.json").then((response) => response.json()),
      fetch("data/taxonomy.json").then((response) => response.json()),
    ]);
    state.taxonomy = taxonomy;
    state.places = expand(placesDoc);
    state.byId = new Map(state.places.map((place) => [place.id, place]));
    restoreLayers(placesDoc.chips);
    const storedKeys = readJson(FILTER_KEY, null);
    state.allowed = new Set(Array.isArray(storedKeys) ? storedKeys : [...defaultKeys(taxonomy)]);
    renderChips();
    renderLayers();
    renderFilters();
    renderYou();
    await mapApi.prepare(taxonomy.byKey);
    mapApi.setFlags(state.labels);
    mapApi.setAllowed([...state.allowed]);
    mapApi.setSaved([...state.saved]);
    mapApi.setShowSaved(state.showSaved);
    mapApi.setData({
      chips: state.chips,
      places: state.places,
      labels: labelsDoc.labels,
    });
    restoreHere();
    const hash = decodeURIComponent(location.hash.replace(/^#p=/, ""));
    if (location.hash.startsWith("#p=") && state.byId.has(hash)) openPlace(state.byId.get(hash));
  } catch (error) {
    console.error(error);
    toast("The map data could not be loaded.");
  } finally {
    dataReady = true;
    markReady();
  }
}

const areaPill = document.getElementById("area-pill");
areaPill.addEventListener("click", () => {
  const bounds = mapApi.getBounds();
  state.searchBounds = bounds;
  areaPill.hidden = true;
  state.activeSuggest = -1;
  if (state.focusKind === "search" && input.value.trim()) {
    state.suggestKind = "search";
    renderSuggest(suggestions(input.value.trim(), bounds), input.value.trim());
  } else if (state.focusKind) {
    const chip = state.chips.find((item) => item.id === state.focusKind);
    if (chip) showNearest(chip);
  }
});
mapApi.onMoveEnd(() => {
  if (state.suspendArea) {
    state.suspendArea = false;
    if (state.focusKind) state.searchBounds = mapApi.getBounds();
    areaPill.hidden = true;
    return;
  }
  if (!state.focusKind || !state.searchBounds) return;
  areaPill.hidden = !shiftedView(state.searchBounds, mapApi.getBounds());
});

load();

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("sw.js").catch(() => {});
}

window.__map = mapApi.map;
window.__sheet = sheet;
window.__state = state;
