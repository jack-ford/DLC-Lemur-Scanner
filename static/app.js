"use strict";

const PANEL = { CAMERA: 0, SCAN: 1, HISTORY: 2 };
const POLL_BUSY_MS = 400;
const POLL_IDLE_MS = 2000;
const STREAM_URL = "/stream.mjpg";
const BLANK_IMAGE = "data:image/gif;base64,R0lGODlhAQABAAAAACw=";

const pager = document.getElementById("pager");
const tabs = [...document.querySelectorAll("nav button")];
const feed = document.getElementById("feed");
const codeEl = document.getElementById("code");
const codeTimeEl = document.getElementById("code-time");
const statusEl = document.getElementById("status");
const scanButton = document.getElementById("scan-button");
const historyList = document.getElementById("history");
const historyEmpty = document.getElementById("history-empty");
const clearHistoryButton = document.getElementById("clear-history");
const debugToggle = document.getElementById("debug-toggle");
const debugEl = document.getElementById("debug");

const DEBUG_STORAGE_KEY = "debug";

let currentPanel = -1;
let historyVersion = null;
let debugScanId = null;
let pollTimer = null;
let busy = false;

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
  codeEl.textContent = state.current ? state.current.code : "—";
  codeTimeEl.textContent = state.current ? formatTime(state.current.time) : "";
}

function renderHistory(entries) {
  historyList.replaceChildren(...entries.map((entry) => {
    const item = document.createElement("li");
    const code = document.createElement("span");
    code.className = "history-code";
    code.textContent = entry.code;
    const time = document.createElement("time");
    time.dateTime = entry.time;
    time.textContent = formatTime(entry.time);
    item.append(code, time);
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
requestAnimationFrame(() => showPanel(PANEL.SCAN, false));
refresh();
