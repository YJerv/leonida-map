// TEMPORARY. Delete this file and its one import in app.js to remove the
// Original map comparison control.

const STORAGE_KEY = "leonida-original-map";
const STEPS = [0.5, 0.75, 1];

function readState() {
  try {
    const stored = JSON.parse(localStorage.getItem(STORAGE_KEY) || "null");
    const opacity = STEPS.includes(stored?.opacity) ? stored.opacity : 0.75;
    return { on: !!stored?.on, opacity };
  } catch (error) {
    return { on: false, opacity: 0.75 };
  }
}

function label(opacity) {
  return `${Math.round(opacity * 100)}%`;
}

export function installOriginalToggle(mapApi) {
  const style = document.createElement("style");
  style.textContent = `
    .original-compare {
      position: absolute;
      z-index: 5;
      right: 62px;
      bottom: calc(var(--nav) + max(var(--sheet-visible), var(--loc-visible, 0px)) + 12px + var(--sab));
      display: flex;
      flex-direction: column;
      align-items: flex-end;
      gap: 8px;
      pointer-events: none;
    }
    .original-compare button {
      pointer-events: auto;
      min-height: 48px;
      border: 2px solid #202124;
      border-radius: 999px;
      background: #ffffff;
      color: #202124;
      font: 700 1.05rem/1.2 "Open Sans", sans-serif;
      padding: 0 16px;
      box-shadow: 0 1px 4px rgba(0, 0, 0, 0.35);
    }
    .original-compare .original-on {
      background: #1a73e8;
      color: #ffffff;
      border-color: #174ea6;
    }
    .original-steps { display: flex; gap: 6px; }
    .original-steps button[aria-pressed="true"] {
      background: #1a73e8;
      color: #ffffff;
      border-color: #174ea6;
    }
    @media (prefers-color-scheme: dark) {
      .original-compare button {
        background: #202124;
        color: #ffffff;
        border-color: #ffffff;
      }
      .original-compare .original-on,
      .original-steps button[aria-pressed="true"] {
        background: #8ab4f8;
        color: #202124;
        border-color: #ffffff;
      }
    }
    body.original-on .credit {
      z-index: 6;
      font-size: 0.85rem;
      font-weight: 700;
      color: #202124;
      background: #ffffff;
      border: 2px solid #202124;
      max-width: min(70vw, 280px);
    }
    @media (prefers-color-scheme: dark) {
      body.original-on .credit {
        color: #ffffff;
        background: #202124;
        border-color: #ffffff;
      }
    }
    body[data-tab="you"] .original-compare,
    body[data-tab="filters"] .original-compare,
    body[data-sheet="full"] .original-compare { display: none; }
  `;
  document.head.appendChild(style);

  const root = document.createElement("div");
  root.className = "original-compare";
  root.innerHTML = `
    <div class="original-steps" role="group" aria-label="Original map opacity" hidden>
      ${STEPS.map((step) => `<button type="button" data-opacity="${step}">${label(step)}</button>`).join("")}
    </div>
    <button type="button" class="original-main" aria-pressed="false">Original map</button>
  `;
  document.body.appendChild(root);

  const main = root.querySelector(".original-main");
  const steps = root.querySelector(".original-steps");
  let state = readState();

  function paint() {
    main.classList.toggle("original-on", state.on);
    main.setAttribute("aria-pressed", state.on ? "true" : "false");
    steps.hidden = !state.on;
    for (const button of steps.querySelectorAll("button")) {
      button.setAttribute("aria-pressed", Number(button.dataset.opacity) === state.opacity ? "true" : "false");
    }
    document.body.classList.toggle("original-on", state.on);
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
    mapApi.setOriginal(state);
  }

  main.addEventListener("click", () => {
    state = { ...state, on: !state.on };
    paint();
  });
  steps.addEventListener("click", (event) => {
    const button = event.target.closest("[data-opacity]");
    if (!button) return;
    state = { ...state, opacity: Number(button.dataset.opacity) };
    paint();
  });
  paint();
}
