"use strict";

const PANEL = { CAMERA: 0, SCAN: 1, HISTORY: 2 };
const POLL_BUSY_MS = 400;
const POLL_IDLE_MS = 2000;
const STREAM_URL = "/stream.mjpg";
const BLANK_IMAGE = "data:image/gif;base64,R0lGODlhAQABAAAAACw=";

const pager = document.getElementById("pager");
const tabs = [...document.querySelectorAll("nav button")];
const feed = document.getElementById("feed");
const nameEl = document.getElementById("name");
const nameButton = document.getElementById("name-button");
const nameDialog = document.getElementById("name-dialog");
const nameDialogTitle = document.getElementById("name-dialog-title");
const nameInput = document.getElementById("name-input");
const nameDeleteButton = document.getElementById("name-delete");
const codeEl = document.getElementById("code");
const codeTimeEl = document.getElementById("code-time");
const statusEl = document.getElementById("status");
const scanButton = document.getElementById("scan-button");
const historyList = document.getElementById("history");
const historyEmpty = document.getElementById("history-empty");
const clearHistoryButton = document.getElementById("clear-history");
const debugToggle = document.getElementById("debug-toggle");
const debugEl = document.getElementById("debug");
const namesToggle = document.getElementById("names-toggle");

const DEBUG_STORAGE_KEY = "debug";
const NAMES_STORAGE_KEY = "names";

let currentPanel = -1;
let historyVersion = null;
let debugScanId = null;
let pollTimer = null;
let busy = false;
let current = null;          // the latest scan's detection, or null
let historyEntries = [];
let names = {};              // ID -> name
let namesVersion = null;

// ---- Panels -------------------------------------------------------------

// A smooth scroll updates the current panel through the scroll listener as it lands.
function showPanel(index, smooth) {
  pager.scrollTo({ left: index * pager.clientWidth, behavior: smooth ? "smooth" : "instant" });
  if (!smooth) setCurrentPanel(index);
}

function setCurrentPanel(index) {
  if (index === currentPanel) return;
  currentPanel = index;
  tabs.forEach((tab, i) => tab.setAttribute("aria-current", String(i === index)));
  updateFeed();
}

// Only stream video while the camera panel is on screen, to spare the Pi.
function updateFeed() {
  const watching = currentPanel === PANEL.CAMERA && !document.hidden;
  const src = watching ? STREAM_URL : BLANK_IMAGE;
  if (feed.getAttribute("src") !== src) feed.src = src;
}

pager.addEventListener("scroll", () => {
  setCurrentPanel(Math.round(pager.scrollLeft / pager.clientWidth));
}, { passive: true });

tabs.forEach((tab, i) => tab.addEventListener("click", () => showPanel(i, true)));

window.addEventListener("resize", () => showPanel(currentPanel, false));

// ---- Rendering ----------------------------------------------------------

function formatTime(iso) {
  return new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

function renderState(state) {
  busy = state.busy;
  statusEl.textContent = state.status;
  scanButton.disabled = busy;
  scanButton.textContent = busy ? "Scanning…" : "Scan";
  current = state.current;
  renderCurrent();
}

// ---- Names --------------------------------------------------------------

function showNames() {
  return namesToggle.checked;
}

function nameButtonLabel(code) {
  return names[code] ? "Edit name" : "Add name";
}

function renderCurrent() {
  const name = current && showNames() ? names[current.code] : undefined;
  nameEl.hidden = !name;
  nameEl.textContent = name || "";
  codeEl.textContent = current ? current.code : "—";
  codeEl.classList.toggle("under-name", Boolean(name));
  codeTimeEl.textContent = current ? formatTime(current.time) : "";
  nameButton.hidden = !current || !showNames();
  if (current) nameButton.textContent = nameButtonLabel(current.code);
}

// Ask for a name. Resolves to the new name, "" to delete it, or null if cancelled.
function askName(code) {
  const existing = names[code] || "";
  nameDialogTitle.textContent = existing ? `Edit name for ${code}` : `Name for ${code}`;
  nameInput.value = existing;
  nameDeleteButton.hidden = !existing;
  nameDialog.returnValue = "";
  nameDialog.showModal();
  nameInput.focus();
  nameInput.select();
  return new Promise((resolve) => {
    nameDialog.addEventListener("close", () => {
      const action = nameDialog.returnValue;
      if (action === "save") resolve(nameInput.value.trim());
      else if (action === "delete") resolve("");
      else resolve(null);
    }, { once: true });
  });
}

async function editName(code) {
  const value = await askName(code);
  if (value === null || value === (names[code] || "")) return;  // cancelled or unchanged
  try {
    const result = await getJson("/api/names", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code, name: value }),
    });
    if (result.name) names[code] = result.name;
    else delete names[code];
    namesVersion = result.version;
    renderCurrent();
    renderHistory(historyEntries);
  } catch (error) {
    statusEl.textContent = error.message;
  }
}

nameButton.addEventListener("click", () => {
  if (current) editName(current.code);
});

function setShowNames(on) {
  namesToggle.checked = on;
  localStorage.setItem(NAMES_STORAGE_KEY, on ? "1" : "0");
  renderCurrent();
  renderHistory(historyEntries);
}

namesToggle.addEventListener("change", () => setShowNames(namesToggle.checked));

// ---- History ------------------------------------------------------------

function renderHistory(entries) {
  historyEntries = entries;
  historyList.replaceChildren(...entries.map((entry) => {
    const id = element("div", "history-id");
    const name = showNames() ? names[entry.code] : undefined;
    if (name) id.append(element("span", "history-name", name));
    id.append(element("span", "history-code", entry.code));

    const side = element("div", "history-side");
    const time = element("time", null, formatTime(entry.time));
    time.dateTime = entry.time;
    side.append(time);
    if (showNames()) {
      const button = element("button", "name-button", nameButtonLabel(entry.code));
      button.type = "button";
      button.addEventListener("click", () => editName(entry.code));
      side.append(button);
    }

    const item = element("li");
    item.append(id, side);
    return item;
  }));
  historyEmpty.hidden = entries.length > 0;
  clearHistoryButton.hidden = entries.length === 0;
}

function element(tag, className, text) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== undefined) el.textContent = text;
  return el;
}

function renderDebug(report) {
  const s = report.settings;
  const children = [element("p", "debug-settings",
    `threshold: ${s.threshold_block_px} px block, offset ${s.threshold_offset}` +
    ` · dot join: ${s.dot_join_px} px · char height: ${s.char_height_px[0]}–${s.char_height_px[1]} px` +
    ` · min match: ${s.min_glyph_match}% (margin ${s.min_glyph_margin})` +
    ` · pattern: ${s.code_pattern}` +
    ` · needs ${s.required_matches} matching reads`)];

  if (report.attempts.length === 0) {
    let message = "The last scan didn't reach the reader.";
    if (report.busy) message = "Scan in progress…";
    else if (report.scan_id === 0) message = "Run a scan to see what the reader analyses.";
    children.push(element("p", null, message));
  }

  report.attempts.forEach((attempt, i) => {
    const src = `/api/debug/image?scan=${report.scan_id}&attempt=${i}`;
    const link = element("a");
    link.href = src;
    link.target = "_blank";
    const img = element("img");
    img.src = src;
    img.alt = `Ink mask analysed on read ${i + 1}`;
    img.width = attempt.width;
    img.height = attempt.height;
    link.append(img);

    const figure = element("figure");
    figure.append(link, element("figcaption", null,
      `Read ${i + 1} · ${attempt.width}×${attempt.height} px · tilt ${s.skew[i]}° · ` +
      (attempt.code ? `code “${attempt.code}”` : "no code")));

    if (attempt.lines.length === 0) {
      figure.append(element("p", null, "No characters found."));
    }
    for (const line of attempt.lines) {
      figure.append(element("p", "debug-line", line.text));
      const glyphs = element("ul");
      for (const g of line.glyphs) {
        glyphs.append(element("li", g.accepted ? null : "rejected",
          `${g.char} ${g.match}% (vs ${g.runner_up} +${g.margin})`));
      }
      figure.append(glyphs);
    }
    children.push(figure);
  });

  debugEl.replaceChildren(...children);
}

// ---- Server -------------------------------------------------------------

async function getJson(url, options) {
  const response = await fetch(url, { cache: "no-store", ...options });
  const body = await response.json();
  if (!response.ok && response.status !== 409) throw new Error(body.error || response.statusText);
  return body;
}

async function refresh() {
  clearTimeout(pollTimer);
  try {
    const state = await getJson("/api/state");
    renderState(state);
    if (state.names_version !== namesVersion) {
      const result = await getJson("/api/names");
      namesVersion = result.version;
      names = result.names;
      renderCurrent();
      renderHistory(historyEntries);
    }
    if (state.history_version !== historyVersion) {
      const history = await getJson("/api/history");
      historyVersion = history.version;
      renderHistory(history.entries);
    }
    if (debugToggle.checked && !state.busy && state.scan_id !== debugScanId) {
      const report = await getJson("/api/debug");
      // A scan may have started since the state check; keep fetching until it's done.
      if (!report.busy) debugScanId = report.scan_id;
      renderDebug(report);
    }
  } catch {
    statusEl.textContent = "Can't reach the Pi. Retrying…";
    scanButton.disabled = true;
  }
  if (!document.hidden) {
    pollTimer = setTimeout(refresh, busy ? POLL_BUSY_MS : POLL_IDLE_MS);
  }
}

scanButton.addEventListener("click", async () => {
  scanButton.disabled = true;
  try {
    const result = await getJson("/api/scan", { method: "POST" });
    if (result.error) statusEl.textContent = result.error;
  } catch (error) {
    statusEl.textContent = error.message;
  }
  refresh();
});

clearHistoryButton.addEventListener("click", async () => {
  if (!confirm("Delete all saved codes? This can't be undone.")) return;
  clearHistoryButton.disabled = true;
  try {
    const history = await getJson("/api/history/clear", { method: "POST" });
    historyVersion = history.version;
    renderHistory(history.entries);
  } catch (error) {
    statusEl.textContent = error.message;
  }
  clearHistoryButton.disabled = false;
  refresh();
});

function setDebug(on) {
  debugToggle.checked = on;
  debugEl.hidden = !on;
  debugScanId = null;  // fetch the report fresh on the next refresh
  localStorage.setItem(DEBUG_STORAGE_KEY, on ? "1" : "0");
}

debugToggle.addEventListener("change", () => {
  setDebug(debugToggle.checked);
  refresh();
});

document.addEventListener("visibilitychange", () => {
  updateFeed();
  if (!document.hidden) refresh();
});

// ---- Start --------------------------------------------------------------

setDebug(localStorage.getItem(DEBUG_STORAGE_KEY) === "1");
setShowNames(localStorage.getItem(NAMES_STORAGE_KEY) !== "0");  // on unless turned off
requestAnimationFrame(() => showPanel(PANEL.SCAN, false));
refresh();
