function reduced() {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[char]));
}

function linkify(value) {
  return escapeHtml(value).replace(/https?:\/\/[^\s<]+/g, (url) => `<a href="${url}" rel="noopener noreferrer" target="_blank">${url}</a>`);
}

function formatDistance(metres) {
  if (metres < 30) return "Here";
  if (metres < 950) return `${Math.max(10, Math.round(metres / 10) * 10)} m`;
  const km = metres / 1000;
  return `${km < 10 ? km.toFixed(1) : Math.round(km)} km`;
}

export function createSheet(deps) {
  const root = document.getElementById("sheet");
  const scroller = document.getElementById("sheet-scroll");
  const title = document.getElementById("sheet-title");
  const area = document.getElementById("sheet-area");
  const category = document.getElementById("sheet-category");
  const photos = document.getElementById("photo-strip");
  const panels = {
    overview: document.getElementById("panel-overview"),
    photos: document.getElementById("panel-photos"),
    nearby: document.getElementById("panel-nearby"),
  };
  const tabs = [...document.querySelectorAll(".tab")];
  const pill = document.getElementById("similar-pill");
  const tray = document.getElementById("similar-tray");
  const saveButtons = [document.getElementById("sheet-save"), document.getElementById("act-save")];

  const sheet = {
    mode: "closed",
    y: 0,
    snaps: { full: 0, half: 0, peek: 0, closed: 0 },
    fullH: 0,
    dragging: false,
    place: null,
  };
  let gesture = null;
  let swallowClick = false;
  let animating = false;

  function viewportHeight() {
    return Math.round(window.visualViewport ? window.visualViewport.height : window.innerHeight);
  }

  function measurePeek() {
    const handle = root.querySelector(".sheet-handle").offsetHeight;
    return handle + title.offsetHeight + area.offsetHeight + category.offsetHeight + 12;
  }

  function layout() {
    const height = viewportHeight();
    const safeTop = parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--sat")) || 0;
    sheet.fullH = Math.round(height - Math.max(56, safeTop + 36));
    root.style.height = `${sheet.fullH}px`;
    const peek = Math.max(132, measurePeek());
    const halfWanted = Math.max(peek + 168, Math.round(height * 0.56));
    const half = Math.min(halfWanted, sheet.fullH - 28);
    sheet.snaps.full = 0;
    sheet.snaps.half = sheet.fullH - half;
    sheet.snaps.peek = sheet.fullH - Math.min(peek, half - 48);
    sheet.snaps.closed = sheet.fullH + 8;
    if (!sheet.dragging && sheet.mode !== "closed") setY(sheet.snaps[sheet.mode], false);
    if (sheet.mode === "closed") setY(sheet.snaps.closed, false);
  }

  function visibleFor(y) {
    return Math.max(0, Math.min(sheet.fullH, sheet.fullH - y));
  }

  function publish(y) {
    document.documentElement.style.setProperty("--sheet-visible", `${visibleFor(y)}px`);
  }

  function readY() {
    const matrix = new DOMMatrix(getComputedStyle(root).transform);
    return matrix.m42 || 0;
  }

  function track(until) {
    const started = performance.now();
    const step = () => {
      publish(readY());
      if (animating && performance.now() - started < until + 40) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }

  function syncChrome() {
    document.body.dataset.sheet = sheet.dragging ? "dragging" : sheet.mode;
    root.dataset.mode = sheet.mode;
    root.classList.toggle("is-closed", sheet.mode === "closed");
    root.classList.toggle("is-full", sheet.mode === "full");
    root.classList.toggle("is-dragging", sheet.dragging);
    root.classList.toggle("is-ready", true);
    const closed = sheet.mode === "closed";
    root.setAttribute("aria-hidden", closed ? "true" : "false");
    root.inert = closed;
    const showSimilar = !closed && sheet.mode !== "full" && sheet.place;
    pill.hidden = !showSimilar;
    if (!showSimilar) tray.hidden = true;
  }

  function setY(y, animate, duration = 340) {
    sheet.y = y;
    const motion = animate && !reduced();
    root.style.transition = motion ? `transform ${duration}ms cubic-bezier(.17,.84,.32,1)` : "none";
    root.style.transform = `translate3d(0, ${y}px, 0)`;
    if (motion) {
      animating = true;
      track(duration);
      const done = () => {
        animating = false;
        root.removeEventListener("transitionend", done);
        publish(sheet.y);
      };
      root.addEventListener("transitionend", done);
    } else {
      publish(y);
    }
  }

  function release(y, velocity) {
    const points = [
      ["full", sheet.snaps.full],
      ["half", sheet.snaps.half],
      ["peek", sheet.snaps.peek],
    ];
    const projected = y + Math.max(-1.4, Math.min(1.4, velocity)) * 140;
    const pastPeek = y > sheet.snaps.peek + 28;
    const flickOffPeek = velocity > 0.65 && y > sheet.snaps.peek - 20;
    if (pastPeek || flickOffPeek) {
      go("closed", 260);
      return;
    }
    let best = points[0];
    for (const point of points) {
      if (Math.abs(point[1] - projected) < Math.abs(best[1] - projected)) best = point;
    }
    if (velocity < -1.15) {
      const higher = points.filter((point) => point[1] < best[1] - 8).sort((a, b) => b[1] - a[1])[0];
      if (higher) best = higher;
    }
    go(best[0], Math.min(460, Math.max(190, 210 + Math.abs(best[1] - y) * 0.22)));
  }

  function go(mode, duration = 340) {
    const was = sheet.mode;
    sheet.mode = mode;
    sheet.dragging = false;
    syncChrome();
    setY(sheet.snaps[mode], true, duration);
    if (mode === "closed" && was !== "closed") deps.onClosed?.();
  }

  function distance(a, b) {
    return Math.hypot((a.x || 0) - (b.x || 0), (a.y || 0) - (b.y || 0));
  }

  function nearest(place, predicate, limit) {
    return deps.places()
      .filter((item) => item.id !== place.id && predicate(item))
      .map((item) => ({ item, d: distance(place, item) }))
      .sort((a, b) => a.d - b.d)
      .slice(0, limit);
  }

  function paintSaved() {
    const on = sheet.place ? deps.isSaved(sheet.place) : false;
    for (const button of saveButtons) {
      button.classList.toggle("is-on", on);
      button.setAttribute("aria-pressed", on ? "true" : "false");
    }
    document.querySelector("#act-save span").textContent = on ? "Saved" : "Save";
    document.getElementById("sheet-save").setAttribute("aria-label", on ? "Saved" : "Save");
  }

  function renderPhotos(list) {
    photos.hidden = !list.length;
    photos.innerHTML = "";
    if (!list.length) return;
    if (list.length === 1) {
      const img = document.createElement("img");
      img.className = "photo-single";
      img.src = list[0];
      img.alt = "";
      photos.append(img);
      return;
    }
    const mosaic = document.createElement("div");
    mosaic.className = "photo-mosaic";
    list.slice(0, 3).forEach((src) => {
      const img = document.createElement("img");
      img.src = src;
      img.alt = "";
      mosaic.append(img);
    });
    photos.append(mosaic);
  }

  function render(place) {
    title.textContent = place.name;
    area.textContent = place.area || "";
    area.hidden = !place.area;
    category.textContent = place.category || "";
    const images = Array.isArray(place.photos) ? place.photos.filter(Boolean) : [];
    renderPhotos(images);
    const about = place.description
      ? `<section class="info-card"><h3>About</h3><p>${linkify(place.description)}</p></section>`
      : `<p class="empty">No description has been published for this place.</p>`;
    const where = place.area
      ? `<section class="info-card"><h3>In this area</h3><p>${escapeHtml(place.area)}</p></section>`
      : "";
    const links = Array.isArray(place.links) && place.links.length
      ? `<section class="info-card"><h3>Links</h3>${place.links.map((link) => `<p><a href="${escapeHtml(link.href)}" rel="noopener noreferrer" target="_blank">${escapeHtml(link.label || link.href)}</a></p>`).join("")}</section>`
      : "";
    panels.overview.innerHTML = about + where + links + `<p class="empty">Map and location data: GTAVIMap by jeanropke</p>`;
    panels.photos.innerHTML = images.length
      ? `<div class="photo-grid">${images.map((src) => `<img src="${escapeHtml(src)}" alt="">`).join("")}</div>`
      : `<p class="empty">No photos for this place.</p>`;
    const nearby = nearest(place, () => true, 12);
    panels.nearby.innerHTML = nearby.length
      ? nearby.map(({ item, d }) => `<button type="button" class="nearby-row" data-id="${escapeHtml(item.id)}"><span class="dot" style="background:${deps.color(item.chip)}"></span><span><strong>${escapeHtml(item.name)}</strong><span>${escapeHtml(item.category)} · ${formatDistance(d)}</span></span></button>`).join("")
      : `<p class="empty">Nothing else nearby.</p>`;
    paintSaved();
    showTab("overview");
    const similar = nearest(place, (item) => item.categoryKey === place.categoryKey, 8);
    const extra = similar.length >= 3 ? similar : nearest(place, (item) => item.chip === place.chip, 8);
    tray.innerHTML = extra.map(({ item, d }) => `<button type="button" data-id="${escapeHtml(item.id)}"><strong>${escapeHtml(item.name)}</strong><span>${escapeHtml(item.area || item.category)} · ${formatDistance(d)}</span></button>`).join("");
    tray.hidden = true;
  }

  function showTab(name) {
    for (const tab of tabs) {
      const on = tab.id === `tab-${name}`;
      tab.classList.toggle("is-on", on);
      tab.setAttribute("aria-selected", on ? "true" : "false");
    }
    for (const [key, panel] of Object.entries(panels)) panel.hidden = key !== name;
  }

  function open(place) {
    sheet.place = place;
    render(place);
    layout();
    scroller.scrollTop = 0;
    const destination = sheet.mode === "full" ? "full" : "half";
    if (sheet.mode === "closed") {
      sheet.mode = destination;
      syncChrome();
      setY(sheet.snaps.closed, false);
      requestAnimationFrame(() => setY(sheet.snaps[destination], true, 420));
    } else {
      sheet.mode = destination;
      syncChrome();
      setY(sheet.snaps[destination], true, 280);
    }
    return visibleFor(sheet.snaps[destination]);
  }

  function close() {
    tray.hidden = true;
    pill.hidden = true;
    go("closed", 280);
  }

  function collapse() {
    if (sheet.mode === "full" || sheet.mode === "half") go("peek");
  }

  root.addEventListener("click", (event) => {
    if (!swallowClick) return;
    event.preventDefault();
    event.stopPropagation();
    swallowClick = false;
  }, true);

  root.addEventListener("pointerdown", (event) => {
    if (event.button !== undefined && event.button !== 0) return;
    if (event.target.closest(".hscroll") && event.pointerType === "mouse") return;
    gesture = {
      id: event.pointerId,
      x: event.clientX,
      y: event.clientY,
      startSheet: sheet.y,
      startScroll: scroller.scrollTop,
      mode: null,
      samples: [{ y: event.clientY, t: performance.now() }],
      captured: false,
    };
  });

  root.addEventListener("pointermove", (event) => {
    if (!gesture || event.pointerId !== gesture.id) return;
    const dx = event.clientX - gesture.x;
    const dy = event.clientY - gesture.y;
    if (!gesture.mode) {
      if (Math.hypot(dx, dy) < 7) return;
      if (Math.abs(dx) > Math.abs(dy) && event.target.closest(".hscroll")) {
        gesture.mode = "x";
        return;
      }
      const full = sheet.mode === "full";
      if (full && gesture.startScroll > 1 && dy > 0) gesture.mode = "scroll";
      else if (full && gesture.startScroll <= 1 && dy < 0) gesture.mode = "scroll";
      else if (full && gesture.startScroll > 1) gesture.mode = "scroll";
      else gesture.mode = "sheet";
    }
    if (gesture.mode === "x") return;
    if (!gesture.captured) {
      root.setPointerCapture(event.pointerId);
      gesture.captured = true;
      sheet.dragging = true;
      root.classList.add("is-dragging");
      document.body.dataset.sheet = "dragging";
    }
    gesture.samples.push({ y: event.clientY, t: performance.now() });
    if (gesture.samples.length > 8) gesture.samples.shift();
    if (gesture.mode === "scroll") {
      const next = gesture.startScroll - (event.clientY - gesture.y);
      if (next <= 0) {
        scroller.scrollTop = 0;
        gesture.mode = "sheet";
        gesture.y = event.clientY;
        gesture.startSheet = sheet.y;
      } else {
        scroller.scrollTop = next;
      }
      return;
    }
    let y = gesture.startSheet + (event.clientY - gesture.y);
    if (y < sheet.snaps.full) {
      const over = sheet.snaps.full - y;
      y = sheet.snaps.full - (1 - Math.exp(-over / 180)) * 56;
    } else if (y > sheet.snaps.closed) {
      const over = y - sheet.snaps.closed;
      y = sheet.snaps.closed + (1 - Math.exp(-over / 180)) * 42;
    }
    setY(y, false);
  });

  function endGesture(event) {
    if (!gesture || (event && event.pointerId !== gesture.id)) return;
    const moved = gesture.samples.length > 1 && Math.hypot(event.clientX - gesture.x, event.clientY - gesture.y) > 8;
    if (moved && gesture.mode === "sheet") swallowClick = true;
    sheet.dragging = false;
    if (gesture.mode === "sheet") {
      const last = gesture.samples[gesture.samples.length - 1];
      const prev = [...gesture.samples].reverse().find((sample) => last.t - sample.t > 36) || gesture.samples[0];
      const velocity = (last.y - prev.y) / Math.max(1, last.t - prev.t);
      release(sheet.y, velocity);
    } else if (gesture.mode === "scroll") {
      const last = gesture.samples[gesture.samples.length - 1];
      const prev = gesture.samples[Math.max(0, gesture.samples.length - 3)];
      let velocity = (prev.y - last.y) / Math.max(1, last.t - prev.t);
      const glide = () => {
        if (Math.abs(velocity) < 0.02) return;
        scroller.scrollTop += velocity * 16;
        velocity *= 0.92;
        if (scroller.scrollTop <= 0 || scroller.scrollTop + scroller.clientHeight >= scroller.scrollHeight - 1) return;
        requestAnimationFrame(glide);
      };
      if (!reduced()) requestAnimationFrame(glide);
      syncChrome();
    } else {
      syncChrome();
    }
    gesture = null;
  }

  root.addEventListener("pointerup", endGesture);
  root.addEventListener("pointercancel", endGesture);

  document.getElementById("sheet-close").addEventListener("click", close);
  document.getElementById("act-go").addEventListener("click", () => {
    if (sheet.place) deps.onGoTo?.(sheet.place, visibleFor(sheet.y));
  });
  document.getElementById("act-share").addEventListener("click", () => sheet.place && deps.onShare?.(sheet.place));
  document.getElementById("sheet-share").addEventListener("click", () => sheet.place && deps.onShare?.(sheet.place));
  for (const button of saveButtons) {
    button.addEventListener("click", () => {
      if (!sheet.place) return;
      deps.onToggleSave?.(sheet.place);
      paintSaved();
    });
  }
  document.getElementById("act-nearby").addEventListener("click", () => {
    showTab("nearby");
    if (sheet.mode !== "full") go("full");
  });
  tabs.forEach((tab) => {
    tab.addEventListener("click", () => {
      const name = tab.id.replace("tab-", "");
      showTab(name);
      if (sheet.mode !== "full") go("full");
    });
  });
  panels.nearby.addEventListener("click", (event) => {
    const row = event.target.closest("[data-id]");
    if (!row) return;
    deps.onPlace?.(row.dataset.id);
  });
  pill.addEventListener("click", () => {
    tray.hidden = !tray.hidden;
    pill.hidden = !tray.hidden;
  });
  tray.addEventListener("click", (event) => {
    const row = event.target.closest("[data-id]");
    if (!row) return;
    deps.onPlace?.(row.dataset.id);
  });

  window.addEventListener("resize", () => layout());
  window.visualViewport?.addEventListener("resize", () => layout());
  document.fonts?.ready?.then(() => { if (sheet.place) layout(); });

  layout();
  syncChrome();

  return {
    open,
    close,
    collapse,
    mode: () => sheet.mode,
    visible: () => visibleFor(sheet.dragging ? readY() : sheet.y),
    snapHeight: (mode) => visibleFor(sheet.snaps[mode] ?? sheet.snaps.half),
    snaps: () => ({ ...sheet.snaps, fullH: sheet.fullH }),
    place: () => sheet.place,
  };
}
