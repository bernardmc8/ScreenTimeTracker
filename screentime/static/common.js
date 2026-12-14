// Helpers shared by every page.

export const $ = (id) => document.getElementById(id);

export const REASONS = {
  away: "Away",
  locked: "Locked or asleep",
  paused: "Paused",
  excluded: "Excluded apps",
  not_running: "Tracker not running",
};
export const RATINGS = { productive: "Productive", neutral: "Neutral", distracting: "Distracting" };

export function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text; // app names are never treated as HTML
  return node;
}

export function duration(seconds) {
  if (seconds > 0 && seconds < 60) return "under 1m";
  const minutes = Math.floor(seconds / 60);
  return minutes >= 60 ? `${Math.floor(minutes / 60)}h ${minutes % 60}m` : `${minutes}m`;
}

// The large number at the top of a page, with small units.
export function drawTotal(id, seconds) {
  const parts = duration(seconds).match(/[\d]+|[^\d]+/g);
  $(id).replaceChildren(...parts.map((part) => (/\d/.test(part) ? part : element("small", "", part.trim()))));
  $(id).setAttribute("aria-label", duration(seconds));
}

export const clock = (seconds, options) => new Date(seconds * 1000).toLocaleTimeString([], options);
export const hourName = (start) => clock(start, { hour: "numeric" });

export function moveDay(day, by) {
  const [year, month, date] = day.split("-").map(Number);
  return new Date(Date.UTC(year, month - 1, date + by)).toISOString().slice(0, 10);
}

export const formatDay = (day, options) =>
  new Date(day + "T00:00Z").toLocaleDateString([], { ...options, timeZone: "UTC" });

export function dayName(day, today) {
  if (day === today) return "Today";
  if (day === moveDay(today, -1)) return "Yesterday";
  const options = { weekday: "long", day: "numeric", month: "long" };
  if (day.slice(0, 4) !== today.slice(0, 4)) options.year = "numeric";
  return formatDay(day, options);
}

// A square in the category's colour, or gray if it has none.
export function swatch(slot) {
  const node = element("i", "swatch");
  node.style.background = color(slot);
  return node;
}
export const color = (slot) => (slot ? `var(--s${slot})` : "var(--gray)");

export function tableRow(...cells) {
  const row = element("tr");
  row.append(...cells.map((cell) => element("td", "", cell)));
  return row;
}

// One tooltip for every chart: a bold value with lines of detail below it.
export function showTip(target, value, ...lines) {
  const tip = $("tip");
  tip.replaceChildren(element("strong", "", value), ...lines.map((line) =>
    typeof line === "string" ? element("span", "", line) : line));
  tip.hidden = false;
  const box = target.getBoundingClientRect();
  const left = box.left + box.width / 2 - tip.offsetWidth / 2;
  const above = box.top - tip.offsetHeight - 8;
  tip.style.left = `${Math.max(8, Math.min(left, document.documentElement.clientWidth - tip.offsetWidth - 8))}px`;
  tip.style.top = `${above >= 8 ? above : box.bottom + 8}px`;
}

export const hideTip = () => { $("tip").hidden = true; };

// Marks in a chart show details on hover and focus. The chart is one Tab stop; arrows move inside it.
export function explore(chart, describe) {
  const marks = () => [...chart.querySelectorAll("[data-mark]")];
  const tell = (event) => {
    const mark = event.target.closest("[data-mark]");
    if (mark) describe(mark);
    else hideTip();
  };
  chart.addEventListener("pointerover", tell);
  chart.addEventListener("pointerleave", hideTip);
  chart.addEventListener("focusin", tell);
  chart.addEventListener("focusout", hideTip);
  chart.addEventListener("keydown", (event) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
    if (event.key === "Escape") hideTip();
    if (!step) return;
    const all = marks();
    const next = all[all.indexOf(document.activeElement) + step];
    if (!next) return;
    event.preventDefault();
    all.forEach((mark) => { mark.tabIndex = -1; });
    next.tabIndex = 0;
    next.focus();
  });
  // Replaces the marks and keeps the reader's place.
  return (nodes) => {
    const place = Math.max(marks().findIndex((mark) => mark.tabIndex === 0), 0);
    const focused = chart.contains(document.activeElement);
    chart.replaceChildren(...nodes);
    const all = marks();
    const current = all[Math.min(place, all.length - 1)];
    if (!current) return;
    current.tabIndex = 0;
    if (focused) current.focus({ preventScroll: true });
  };
}

export function mark(node, label) {
  node.dataset.mark = "";
  node.tabIndex = -1;
  node.setAttribute("role", "img");
  node.setAttribute("aria-label", label);
  return node;
}

// The first click asks, the second one acts. Moving away cancels.
export function confirmed(button, label, question, action) {
  const text = button.textContent;
  const reset = () => {
    delete button.dataset.sure;
    button.textContent = text;
    if (label) button.setAttribute("aria-label", label);
  };
  reset();
  button.onclick = () => {
    if (button.dataset.sure) {
      reset();
      return action();
    }
    button.dataset.sure = "yes";
    button.textContent = question;
    button.removeAttribute("aria-label");
  };
  button.onblur = reset;
}
