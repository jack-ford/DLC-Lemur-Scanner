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

let currentPanel = -1;
let historyVersion = null;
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

document.addEventListener("visibilitychange", () => {
  updateFeed();
  if (!document.hidden) refresh();
});

// ---- Start --------------------------------------------------------------

requestAnimationFrame(() => showPanel(PANEL.SCAN, false));
refresh();
