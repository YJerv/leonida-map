import { createMap } from "./map.js";
import { createSheet } from "./sheet.js";

const LAYER_KEY = "leonida-map-layers-v1";
const SAVE_KEY = "leonida-map-saved-v1";

const state = {
  places: [],
  byId: new Map(),
  chips: [],
  enabled: new Set(),
  labels: { areas: true, regions: true, towns: true, districts: true, pinLabels: true },
  saved: new Set(),
  activeSuggest: -1,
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
    closeSuggest();
    closeLayers();
    sheet.collapse();
  },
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
  closeSuggest();
  closeLayers();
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
  chipsEl.innerHTML = state.chips.map((chip) => `
    <button type="button" class="chip${state.enabled.has(chip.id) ? " is-on" : ""}" data-chip="${chip.id}" aria-pressed="${state.enabled.has(chip.id)}">
      <span class="dot" style="background:${chip.pin}"></span>${escapeHtml(chip.label)}
    </button>`).join("");
}

function toggleChip(id) {
  if (state.enabled.has(id)) state.enabled.delete(id);
  else state.enabled.add(id);
  persist();
  renderChips();
  renderLayers();
  mapApi.setEnabled(state.enabled);
}

chipsEl.addEventListener("click", (event) => {
  const button = event.target.closest("[data-chip]");
  if (button) toggleChip(button.dataset.chip);
});

const labelRows = [
  ["areas", "Approximate areas", "Shaded guides, not official borders"],
  ["regions", "Region names", "Counties and the large places"],
  ["towns", "Town names", "Shown as you zoom in"],
  ["districts", "District names", "Neighbourhoods at closer zoom"],
  ["pinLabels", "Place names", "Labels next to pins when zoomed in"],
];

function renderLayers() {
  const switches = (on) => `<span class="switch${on ? " is-on" : ""}" aria-hidden="true"><i></i></span>`;
  const labels = labelRows.map(([key, label, note]) => `
    <button type="button" class="switch-row" data-label="${key}" aria-pressed="${state.labels[key]}">
      <span class="switch-copy">${escapeHtml(label)}<small>${escapeHtml(note)}</small></span>
      ${switches(state.labels[key])}
    </button>`).join("");
  const cats = state.chips.map((chip) => `
    <button type="button" class="switch-row" data-chip="${chip.id}" aria-pressed="${state.enabled.has(chip.id)}">
      <span class="dot" style="background:${chip.pin}"></span>
      <span class="switch-copy">${escapeHtml(chip.label)}<small>${chip.count.toLocaleString("en-GB")} places</small></span>
      ${switches(state.enabled.has(chip.id))}
    </button>`).join("");
  layersBody.innerHTML = `<h3>Map details</h3>${labels}<h3>Categories</h3>${cats}<button type="button" class="reset" id="reset-layers">Reset layers</button>`;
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
  } else if (chip) {
    toggleChip(chip.dataset.chip);
  } else if (event.target.closest("#reset-layers")) {
    state.labels = { areas: true, regions: true, towns: true, districts: true, pinLabels: true };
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

function suggestions(query) {
  const needle = query.trim().toLowerCase();
  if (!needle) return [];
  const ranked = [];
  for (const place of state.places) {
    const name = place.name.toLowerCase();
    const category = place.category.toLowerCase();
    let score = 9;
    if (name.startsWith(needle)) score = 0;
    else if (name.split(/\s+/).some((word) => word.startsWith(needle))) score = 1;
    else if (name.includes(needle)) score = 2;
    else if (category.includes(needle)) score = 3;
    else continue;
    ranked.push({ place, score });
  }
  ranked.sort((a, b) => a.score - b.score || a.place.name.localeCompare(b.place.name, "en-GB") || String(a.place.area).localeCompare(String(b.place.area), "en-GB"));
  return ranked.slice(0, 8);
}

function closeSuggest() {
  suggestEl.hidden = true;
  suggestEl.innerHTML = "";
  input.setAttribute("aria-expanded", "false");
  input.setAttribute("aria-activedescendant", "");
  state.activeSuggest = -1;
}

function renderSuggest(items, query) {
  if (!query.trim()) {
    closeSuggest();
    return;
  }
  if (!items.length) {
    suggestEl.hidden = false;
    suggestEl.innerHTML = `<li><button type="button" disabled><span class="s-name">No places found</span></button></li>`;
    input.setAttribute("aria-expanded", "true");
    return;
  }
  suggestEl.hidden = false;
  input.setAttribute("aria-expanded", "true");
  suggestEl.innerHTML = items.map(({ place }, index) => `
    <li><button type="button" role="option" id="opt-${index}" data-id="${escapeHtml(place.id)}" aria-selected="${index === state.activeSuggest}">
      <span class="s-name">${highlight(place.name, query)}</span>
      <span class="s-meta">${escapeHtml(place.category)}${place.area ? ` · ${escapeHtml(place.area)}` : ""}</span>
    </button></li>`).join("");
}

let searchTimer = 0;
input.addEventListener("input", () => {
  clearBtn.hidden = !input.value;
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    state.activeSuggest = -1;
    renderSuggest(suggestions(input.value), input.value.trim());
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
  input.value = place?.name || "";
  clearBtn.hidden = !input.value;
  closeSuggest();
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
    closeSuggest();
  }
});

document.getElementById("zoom-in").addEventListener("click", () => mapApi.zoomBy(1));
document.getElementById("zoom-out").addEventListener("click", () => mapApi.zoomBy(-1));
document.getElementById("centre-btn").addEventListener("click", () => {
  closeLayers();
  mapApi.fitIsland(true);
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    if (!suggestEl.hidden) closeSuggest();
    else if (!layersEl.hidden) closeLayers();
    else if (sheet.mode() !== "closed") sheet.close();
  }
});

const chrome = document.querySelector(".chrome");
new ResizeObserver(() => {
  document.documentElement.style.setProperty("--chrome-bottom", `${Math.ceil(chrome.getBoundingClientRect().bottom)}px`);
}).observe(chrome);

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
  state.chips = chips;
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

async function load() {
  try {
    const [placesDoc, labelsDoc, areasDoc] = await Promise.all([
      fetch("data/places.json").then((response) => response.json()),
      fetch("data/labels.json").then((response) => response.json()),
      fetch("data/areas.json").then((response) => response.json()),
    ]);
    state.places = expand(placesDoc);
    state.byId = new Map(state.places.map((place) => [place.id, place]));
    restoreLayers(placesDoc.chips);
    renderChips();
    renderLayers();
    mapApi.setFlags(state.labels);
    mapApi.setEnabled(state.enabled);
    mapApi.setData({
      chips: placesDoc.chips,
      places: state.places,
      labels: labelsDoc.labels,
      areas: areasDoc.areas,
    });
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

load();

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("sw.js").catch(() => {});
}

window.__map = mapApi.map;
window.__sheet = sheet;
window.__state = state;
