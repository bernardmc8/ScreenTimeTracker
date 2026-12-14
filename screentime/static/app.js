import { $, clock, hideTip } from "./common.js";
import categories from "./categories.js";
import focus from "./focus.js";
import garden from "./garden.js";
import settings from "./settings.js";
import timeline from "./timeline.js";
import today from "./today.js";
import trends from "./trends.js";

const REFRESH_MS = 10_000;
const pages = { today, trends, timeline, focus, garden, categories, settings };

let page = null;
let selected = null; // null follows today, even when a new day starts
let shown = null;
let request = 0;

// A failed change stays on screen until the next one works; other problems clear by themselves.
let refused = "";

function showProblem(text) {
  $("problem").textContent = text;
  $("problem").hidden = !text;
}

function drawStatus(status) {
  const until = status.paused_until;
  $("status").dataset.state = status.state;
  $("status").textContent = {
    tracking: "Tracking",
    paused: until > 0 ? `Paused until ${clock(until, { hour: "numeric", minute: "2-digit" })}` : "Paused",
    error: "Not recording",
  }[status.state];
  $("resume").hidden = status.state !== "paused";
  $("pause").hidden = $("pause-15").hidden = status.state !== "tracking";
  showProblem(status.state === "error"
    ? "The tracker has stopped recording. Quit it from the tray icon and start it again. Details are in data\\tracker.log."
    : refused);
}

function drawPeriod(data) {
  const period = page.period?.(data);
  $("period").hidden = !period;
  if (!period) return;
  $("day").textContent = period.name;
  for (const way of ["previous", "next"]) {
    $(way).disabled = !period[way];
    $(way).setAttribute("aria-label", `${way === "next" ? "Next" : "Previous"} ${period.unit}`);
    $(way).onclick = () => go(period[way] >= data.today ? null : period[way]);
  }
  $("go-today").hidden = !period.next;
}

async function load() {
  const mine = ++request;
  const loading = page;
  let response, data;
  try {
    response = await fetch(loading.url(selected));
    data = await response.json();
  } catch {
    if (mine !== request) return;
    drawStatus({ state: "error", paused_until: 0 });
    showProblem("The tracker is not running, so this page cannot update. Start it, then this page will reconnect.");
    return;
  }
  if (mine !== request) return; // a newer request is on its way
  if (!response.ok) return showProblem(data.error);
  drawStatus(data.status);
  drawPeriod(data);
  $(`page-${name(loading)}`).hidden = false; // before drawing, so that text can be measured
  loading.draw(data);
  shown = loading;
}
// Returns the answer, or null if nothing was changed.
async function send(path, body = {}) {
  try {
    const response = await fetch(path, { method: "POST", body: JSON.stringify(body) });
    const data = await response.json();
    refused = response.ok ? "" : data.error;
    showProblem(refused);
    return response.ok ? data : null;
  } catch {
    showProblem("The tracker did not respond, so nothing was changed.");
    return null;
  }
}

const name = (wanted) => Object.keys(pages).find((key) => pages[key] === wanted);

function go(day) {
  selected = day;
  hideTip();
  load();
}

function open() {
  const wanted = location.hash.slice(1);
  page = pages[Object.hasOwn(pages, wanted) ? wanted : "today"];
  refused = "";
  for (const key of Object.keys(pages)) {
    $(`page-${key}`).hidden = true;
    const tab = $(`tab-${key}`); // the garden has none
    if (pages[key] === page) tab?.setAttribute("aria-current", "page");
    else tab?.removeAttribute("aria-current");
  }
  shown = null;
  go(selected);
}

async function setPause(path, body) {
  const status = await send(path, body);
  if (status) drawStatus(status);
}

function refresh() {
  if (document.hidden) return;
  if (!(page.once && shown === page)) return load();
  // Keep the status current without disturbing what is being edited.
  fetch("/api/status").then((r) => r.json()).then(drawStatus, () => load());
}

$("go-today").onclick = () => go(null);
$("pause").onclick = () => setPause("/api/pause");
$("pause-15").onclick = () => setPause("/api/pause", { minutes: 15 });
$("resume").onclick = () => setPause("/api/resume");
for (const each of Object.values(pages)) each.start?.(load, send);

addEventListener("scroll", hideTip, { passive: true });
addEventListener("hashchange", open);
setInterval(refresh, REFRESH_MS);
document.addEventListener("visibilitychange", refresh);
open();
