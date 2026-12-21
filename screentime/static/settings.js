import { $, confirmed, dayName, duration, element } from "./common.js";

const LIMIT = 50; // apps shown; the search finds the rest
const KINDS = { category: "Category", app: "App", site: "Website" };
const FLAGS = { never_idle: "Never idle", ignore_mic: "Ignore microphone", ignore_sound: "Ignore sound", excluded: "Exclude" };
let shown = null;
let today = "";
let send = null;

async function save(path, body) {
  const data = await send(path, body);
  if (data) shown = data;
  const focused = document.activeElement.id;
  draw();
  if (focused) $(focused)?.focus();
  return Boolean(data);
}

function limitRow(limit) {
  const row = element("li");
  const name = element("span", "name", limit.name);
  name.append(element("span", "quiet", ` ${KINDS[limit.kind]}`));
  const minutes = element("input");
  minutes.type = "number";
  minutes.id = `limit-${limit.id}`;
  minutes.min = 1;
  minutes.max = 1440;
  minutes.value = limit.minutes;
  minutes.setAttribute("aria-label", `Minutes a day for ${limit.name}`);
  minutes.onchange = () =>
    save("/api/limit", { kind: limit.kind, key: limit.key, minutes: Number(minutes.value) });
  const remove = element("button", "", "Remove");
  remove.setAttribute("aria-label", `Remove the limit for ${limit.name}`);
  remove.onclick = () => save("/api/limit/delete", { id: limit.id });
  row.append(name, minutes, element("span", "quiet", "min a day"), remove);
  return row;
}

function drawTargets() {
  const taken = new Set(shown.limits.map((l) => `${l.kind}:${l.key}`));
  const group = (label, kind, items) => {
    const node = element("optgroup");
    node.label = label;
    node.append(...items.filter(([key]) => !taken.has(`${kind}:${key}`))
      .map(([key, name]) => new Option(name, JSON.stringify([kind, key]))));
    return node;
  };
  const before = $("limit-target").value;
  $("limit-target").replaceChildren(new Option("Choose what to limit", ""),
    group("Categories", "category", shown.categories.map((c) => [c.id, c.name])),
    group("Apps", "app", shown.apps.map((a) => [a.key, a.name])),
    group("Websites", "site", shown.sites.map((s) => [s, s])));
  $("limit-target").value = before;
  if ($("limit-target").selectedIndex < 0) $("limit-target").value = "";
}

function drawApps() {
  const search = $("app-search").value.trim().toLowerCase();
  const found = shown.apps.filter((a) => a.name.toLowerCase().includes(search) || a.key.includes(search));
  $("app-settings").replaceChildren(...found.slice(0, LIMIT).map((app) => {
    const row = element("li", "flags");
    const name = element("span", "name", app.name);
    name.title = app.key;
    row.append(name, ...Object.entries(FLAGS).map(([flag, text]) => {
      const label = element("label");
      const box = element("input");
      box.type = "checkbox";
      box.id = `${flag}-${app.key}`;
      box.checked = app[flag];
      box.setAttribute("aria-label", `${text}: ${app.name}`);
      box.onchange = () => save("/api/app", { key: app.key, flag, on: box.checked });
      label.title = text;
      label.append(box, element("span", "", text));
      return label;
    }));
    return row;
  }));
  $("app-settings-note").hidden = found.length > 0 && found.length <= LIMIT;
  $("app-settings-note").textContent = found.length
    ? `Showing the ${LIMIT} most used of ${found.length}. Search to find the others.`
    : shown.apps.length ? "No apps match." : "No apps have been recorded yet.";
}

function draw() {
  $("limits-list").replaceChildren(...shown.limits.map(limitRow));
  $("no-limits").hidden = shown.limits.length > 0;
  drawTargets();
  $("idle").value = shown.idle_minutes;
  $("cap").value = shown.cap_hours;
  $("day-start").value = shown.day_start_hour;
  $("quests-on").checked = shown.quests;
  drawApps();
  $("excluded-sites").replaceChildren(...shown.excluded_sites.map((host) => {
    const row = element("li");
    const remove = element("button", "", "Remove");
    remove.setAttribute("aria-label", `Record ${host} again`);
    remove.onclick = () => save("/api/exclude-site", { key: host, on: false });
    row.append(element("span", "name", host), remove);
    return row;
  }));
  today = shown.today;
  $("erase-date").min = shown.first_day;
  $("erase-date").max = today;
}

export default {
  url: () => "/api/settings",
  once: true, // not refreshed while you work on it

  draw(data) {
    shown = data;
    $("erase-date").value ||= shown.today;
    draw();
  },

  start(_, sender) {
    send = sender;
    $("new-limit").onsubmit = (event) => {
      event.preventDefault();
      const [kind, key] = JSON.parse($("limit-target").value);
      save("/api/limit", { kind, key, minutes: Number($("limit-minutes").value) });
    };
    $("idle").onchange = () => save("/api/idle", { minutes: Number($("idle").value) });
    $("cap").onchange = () => save("/api/cap", { hours: Number($("cap").value) });
    $("day-start").replaceChildren(...Array.from({ length: 12 }, (_, hour) =>
      new Option(new Date(2000, 0, 1, hour).toLocaleTimeString([], { hour: "numeric" }), hour)));
    $("day-start").onchange = () => save("/api/day-start", { hour: Number($("day-start").value) });
    $("quests-on").onchange = () => save("/api/quests", { on: $("quests-on").checked });
    $("app-search").oninput = () => shown && drawApps();
    $("new-excluded").onsubmit = async (event) => {
      event.preventDefault();
      if (await save("/api/exclude-site", { key: $("excluded-name").value, on: true })) {
        $("excluded-name").value = "";
      }
    };
    const done = (text) => { $("erase-done").textContent = text; };
    confirmed($("erase-day"), "", "Really delete this day?", async () => {
      const date = $("erase-date").value;
      done("");
      if (await save("/api/erase", { date })) done(`${dayName(date, today)} was deleted.`);
    });
    confirmed($("erase-all"), "", "Really delete all history?", async () => {
      done("");
      if (await save("/api/erase", { everything: true })) done("All history was deleted.");
    });
  },
};

export const limitText = (limit) => {
  const over = limit.seconds - limit.minutes * 60;
  return over >= 60 ? `Over by ${duration(over)}` : over >= 0 ? "Limit reached" : `${duration(-over)} left`;
};
