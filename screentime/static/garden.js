// The quests on Today, and the garden with a plant for each day.

import { $, clock, color, dayName, duration, element, explore, formatDay, mark, moveDay, showTip, swatch } from "./common.js";

const STAGES = ["Sprout", "Leaves", "Bud", "In flower"];
const shortTime = { hour: "numeric", minute: "2-digit" };

function shape(tag, attributes, fill) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  if (fill) node.style.fill = fill;
  return node;
}

const leaf = (y, side, size) => shape("path", {
  class: "leaf",
  d: `M0 ${y}q${side * 4 * size} ${-8 * size} ${side * 12 * size} ${-7 * size}q${side * -2 * size} ${8 * size} ${side * -12 * size} ${7 * size}z`,
});

function drawPlant(stage, slot) {
  const svg = shape("svg", { viewBox: "-32 -50 64 51", class: "plant", "aria-hidden": "true" });
  svg.append(shape("line", { class: "ground", x1: -30, x2: 30, y1: 0, y2: 0 }));
  if (stage === null) return svg;
  const height = [10, 22, 32, 36][stage];
  svg.append(shape("line", { class: "stem", x1: 0, x2: 0, y1: 0, y2: -height }));
  if (stage === 0) svg.append(leaf(-8, 1, 0.6), leaf(-8, -1, 0.6));
  else svg.append(leaf(-7, 1, 1), leaf(-13, -1, 1));
  if (stage > 1) svg.append(leaf(-20, 1, 0.8));
  if (stage === 2) svg.append(shape("ellipse", { cx: 0, cy: -height - 3, rx: 3.6, ry: 5.4 }, color(slot)));
  if (stage === 3) {
    for (const turn of [0, 72, 144, 216, 288]) {
      svg.append(shape("ellipse", {
        cx: 0, cy: -height - 6.5, rx: 4.2, ry: 6, transform: `rotate(${turn} 0 ${-height})`,
      }, color(slot)));
    }
    svg.append(shape("circle", { class: "heart", cx: 0, cy: -height, r: 2.8 }));
  }
  return svg;
}

function questName({ kind, count, seconds, category }) {
  if (kind === "focus") {
    const minutes = `${seconds / 60}-minute focus session`;
    return count === 1 ? `Finish a ${minutes}` : `Finish two ${minutes}s`;
  }
  if (kind === "break") {
    const length = `${seconds / 60} minutes or more`;
    return count === 1 ? `Take a break of ${length}` : `Take two breaks of ${length}`;
  }
  return `Keep ${category || "all distracting time"} under ${duration(seconds)}`;
}

function questState(quest, isToday) {
  if (quest.done !== null) return quest.kind === "balance" ? "Done" : `Done at ${clock(quest.done, shortTime)}`;
  if (!isToday) return "Not this time";
  const soFar = `${quest.progress} of ${quest.count}`;
  if (quest.kind === "focus") return `${soFar} finished. At least half of it has to be productive.`;
  if (quest.kind === "break") return `${soFar} taken. A break counts once you are back.`;
  return quest.progress < quest.seconds
    ? `On track: ${duration(quest.progress)} so far. Decided when the day ends.`
    : `Over the goal: ${duration(quest.progress)} so far`;
}

function plantNote({ stage, category }, isToday) {
  if (stage === null) return "Sprouts after 30 minutes of screen time";
  if (!isToday || stage === 3) return `${STAGES[stage]}, ${category.name}`;
  return `${["Three quests", "Two quests", "One quest"][stage]} from flowering`;
}

let drawn = "";

export function drawQuests(data, swap) {
  const garden = data.garden;
  $("quests-card").hidden = !garden;
  const text = JSON.stringify([garden, data.today]);
  if (!garden || text === drawn) return; // keeps the place of the keyboard
  drawn = text;
  const isToday = data.day === data.today;
  $("quests-done").textContent = `${garden.quests.filter((q) => q.done !== null).length} of 3 done`;
  $("day-plant").replaceChildren(drawPlant(garden.stage, garden.category?.slot),
    element("p", "quiet", plantNote(garden, isToday)));
  $("quests").replaceChildren(...garden.quests.map((quest) => {
    const row = element("li");
    const words = element("div");
    const name = questName(quest);
    words.append(element("p", "", name), element("p", "quiet", questState(quest, isToday)));
    const tick = shape("svg", { viewBox: "0 0 20 20", class: "tick", "aria-hidden": "true" });
    tick.append(shape("circle", { cx: 10, cy: 10, r: 8.5 }));
    if (quest.done !== null) tick.append(shape("path", { d: "M6 10l3 3l5 -6" }));
    row.classList.toggle("done", quest.done !== null);
    row.append(tick, words);
    if (quest.swap) {
      const button = element("button", "", "Swap");
      button.setAttribute("aria-label", `Swap: ${name}`);
      button.title = "Change this quest for another of its kind. You can swap one a day.";
      button.onclick = () => swap(quest.kind);
      row.append(button);
    }
    if (isToday && quest.kind === "balance" && quest.done === null) {
      const bar = element("div", "progress");
      bar.setAttribute("aria-hidden", "true");
      bar.append(element("i"));
      bar.firstChild.style.width = `${Math.min(quest.progress / quest.seconds, 1) * 100}%`;
      words.append(bar);
    }
    return row;
  }));
}

let plants = new Map();
let today = "";

const replaceDays = explore($("garden"), (node) => {
  const plant = plants.get(node.dataset.day);
  showTip(node, plantNote(plant, false), dayName(plant.day, today),
    ...plant.quests.map((quest) => `${quest.done !== null ? "✓" : "–"} ${questName(quest)}`));
});

export default {
  url: (day) => `/api/garden${day ? `?date=${day}` : ""}`,

  period: (data) => ({
    name: formatDay(data.first, { month: "long", year: "numeric" }),
    unit: "month",
    previous: data.first > data.first_day && moveDay(data.first, -1),
    next: data.last < data.today && moveDay(data.last, 1),
  }),

  draw(data) {
    today = data.today;
    plants = new Map(data.plants.map((plant) => [plant.day, plant]));
    $("garden-card").hidden = !data.on;
    $("garden-off").hidden = data.on;
    const flowers = data.plants.filter((p) => p.stage === 3).length;
    $("garden-count").textContent = data.plants.length
      ? `${data.plants.length} ${data.plants.length === 1 ? "plant" : "plants"}, ${flowers} in flower`
      : "Nothing has grown this month yet.";
    $("garden-week").replaceChildren(...Array.from({ length: 7 }, (_, day) =>
      element("span", "", formatDay(moveDay("2024-01-01", day), { weekday: "short" })))); // a Monday
    const cells = [];
    for (let day = data.first; day <= data.last; day = moveDay(day, 1)) {
      const plant = plants.get(day);
      const cell = element("div", "plot");
      if (plant) {
        const done = plant.quests.filter((q) => q.done !== null).length;
        mark(cell, `${dayName(day, today)}: ${plantNote(plant, false)}, ${done} of 3 quests done`);
      }
      cell.dataset.day = day;
      cell.classList.toggle("today", day === today);
      cell.classList.toggle("later", day > today);
      cell.append(drawPlant(plant ? plant.stage : null, plant?.category.slot), element("span", "", Number(day.slice(8))));
      cells.push(cell);
    }
    cells[0].style.gridColumnStart = (new Date(`${data.first}T00:00Z`).getUTCDay() + 6) % 7 + 1;
    replaceDays(cells);
    const used = new Map(data.plants.filter((p) => p.stage > 1).map((p) => [p.category.name, p.category.slot]));
    $("garden-key").replaceChildren(...[...used].map(([name, slot]) => {
      const item = element("li");
      item.append(swatch(slot), element("span", "", name));
      return item;
    }));
    $("garden-key-note").hidden = !used.size;
  },
};
