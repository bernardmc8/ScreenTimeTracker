import {
  $, REASONS, RATINGS, dayName, drawTotal, duration, element, explore, hourName, mark, moveDay, showTip, swatch,
  tableRow,
} from "./common.js";
import { drawQuests } from "./garden.js";
import { limitText } from "./settings.js";

const TOP = 8;
const showAll = new Set(); // lists shown in full
let hours = [];
let latest;
let swap = null;
let allWindows = localStorage.getItem("windows") !== "active";

for (const button of $("counted").children) {
  button.addEventListener("click", () => {
    allWindows = button.value === "all";
    localStorage.setItem("windows", button.value);
    drawWindows(latest);
  });
}

function drawWindows(data) {
  latest = data;
  const { apps, sites, playing } = data.open;
  for (const button of $("counted").children) {
    button.setAttribute("aria-pressed", String((button.value === "all") === allWindows));
  }
  $("open-card").hidden = !apps.length;
  $("open-key").hidden = $("open-note").hidden = !allWindows;
  const chosen = (items) => (allWindows ? items : items.filter((i) => i.active)
    .map((i) => ({ ...i, seconds: i.active })).sort((a, b) => b.seconds - a.seconds));
  drawBars("apps", chosen(apps).map((a) => ({ ...a, detail: `${a.name} (${a.exe})` })), "apps");
  drawBars("sites", chosen(sites).map((s) => ({ ...s, name: s.host, detail: s.host })), "websites");
  $("playing-card").hidden = !allWindows || !playing.length;
  drawBars("playing", playing.map((p) => ({ ...p, detail: p.name })), "sounds");
}

const replaceHours = explore($("hours"), (column) => {
  const hour = hours[[...$("hours").children].indexOf(column)];
  showTip(column, duration(hour.seconds), `${hourName(hour.start)} to ${hourName(hour.start + 3600)}`);
});

function drawHours(data) {
  hours = data;
  replaceHours(hours.map((hour, index) => {
    const column = mark(element("div", "hour"), `${hourName(hour.start)}: ${duration(hour.seconds)}`);
    const share = Math.min(hour.seconds / 3600, 1);
    column.append(element("i"));
    column.firstChild.style.height = share ? `max(2px, ${share * 100}%)` : "0";
    if (index % 3 === 0) column.append(element("span", "", hourName(hour.start)));
    return column;
  }));
  $("hours-table").replaceChildren(
    ...hours.filter((h) => h.seconds).map((h) => tableRow(hourName(h.start), duration(h.seconds))),
  );
}

function drawRatings(ratings, total) {
  const parts = Object.entries(ratings).filter(([, seconds]) => seconds);
  $("ratings-card").hidden = !total;
  $("ratings").replaceChildren(...parts.map(([rating, seconds]) => {
    const part = element("i");
    part.dataset.rating = rating;
    part.style.flexGrow = seconds / total;
    return part;
  }));
  $("ratings-key").replaceChildren(...Object.entries(ratings).map(([rating, seconds]) => {
    const item = element("li");
    const square = element("i", "swatch");
    square.dataset.rating = rating;
    item.append(square, element("span", "", RATINGS[rating]),
      element("strong", "", duration(seconds)),
      element("span", "quiet", `${Math.round((seconds / total) * 100) || 0}%`));
    return item;
  }));
}

function drawLimits(limits) {
  $("limits-card").hidden = !limits.length;
  $("limits").replaceChildren(...limits.map((limit) => {
    const share = limit.seconds / (limit.minutes * 60);
    const row = element("li");
    const bar = element("div", "bar");
    bar.append(element("i"));
    bar.firstChild.style.width = `${Math.min(share, 1) * 100}%`;
    row.classList.toggle("over", share >= 1);
    const time = element("span", "time");
    time.append(element("span", "quiet", `${duration(limit.seconds)} of ${duration(limit.minutes * 60)} · `),
      element("strong", "", `${share >= 1 ? "⚠ " : ""}${limitText(limit)}`));
    row.append(element("span", "name", limit.name), time, bar);
    return row;
  }));
}

function drawBars(id, items, noun) {
  const longest = items.length ? items[0].seconds : 1;
  const all = showAll.has(id);
  $(id).replaceChildren(...(all ? items : items.slice(0, TOP)).map((item) => {
    const row = element("li");
    const bar = element("div", "bar");
    const active = item.active ?? item.seconds;
    bar.append(element("i"), element("i", "open"));
    bar.firstChild.style.width = `${(active / longest) * 100}%`;
    bar.lastChild.style.width = `${((item.seconds - active) / longest) * 100}%`;
    bar.firstChild.hidden = !active;
    bar.lastChild.hidden = item.seconds - active < 1;
    const name = element("span", "name", item.name);
    name.title = item.detail;
    if (!bar.lastChild.hidden) {
      row.title = `${duration(active)} active, ${duration(item.seconds - active)} also open`;
      bar.append(element("span", "unseen", row.title));
    }
    row.append(name, element("span", "time", duration(item.seconds)), bar);
    return row;
  }));
  const empty = $(`no-${id}`);
  if (empty) empty.hidden = items.length > 0;
  const button = $(`all-${id}`);
  button.hidden = items.length <= TOP;
  button.textContent = all ? "Show fewer" : `Show all ${items.length} ${noun}`;
  button.onclick = () => {
    if (!showAll.delete(id)) showAll.add(id);
    drawBars(id, items, noun);
  };
}

function drawExtension({ folder, seen }) {
  const names = { chrome: "Chrome", edge: "Edge" };
  const connected = Object.entries(seen).filter(([, time]) => time);
  if ($("folder").textContent !== folder) {
    $("folder").textContent = folder;
    $("setup").open = !connected.length; // only decided once, so it stays as you leave it
  }
  $("seen").textContent = connected.map(([browser, time]) => {
    const recent = Date.now() / 1000 - time < 150;
    const when = new Date(time * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
    return `${names[browser]} extension: ${recent ? "connected" : `last connected ${when}`}`;
  }).join(" · ");
}

export default {
  start(load, send) {
    swap = async (kind) => {
      if (await send("/api/quests/swap", { kind })) load();
    };
  },

  url: (day) => `/api/day${day ? `?date=${day}` : ""}`,

  period: (data) => ({
    name: dayName(data.day, data.today),
    unit: "day",
    previous: data.day > data.first_day && moveDay(data.day, -1),
    next: data.day < data.today && moveDay(data.day, 1),
  }),

  draw(data) {
    drawTotal("total", data.total);
    $("categories-card").hidden = !data.total;
    const busiest = data.hours.reduce((a, b) => (b.seconds > a.seconds ? b : a));
    $("busiest").textContent = busiest.seconds ? `Busiest hour: ${hourName(busiest.start)}` : "";
    drawLimits(data.limits);
    drawQuests(data, swap);
    drawHours(data.hours);
    drawRatings(data.ratings, data.total);
    $("day-categories").replaceChildren(...data.categories.map((category) => {
      const row = element("li");
      row.append(swatch(category.slot), element("span", "name", category.name),
        element("span", "time", duration(category.seconds)));
      return row;
    }));
    drawWindows(data);
    drawExtension(data.extension);
    const gaps = Object.entries(data.gaps);
    $("gaps-card").hidden = !gaps.length;
    $("gaps").replaceChildren(...gaps.flatMap(([state, seconds]) => [
      element("dt", "", REASONS[state] || state), element("dd", "", duration(seconds)),
    ]));
  },
};
