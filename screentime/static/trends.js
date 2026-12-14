import {
  $, RATINGS, color, duration, element, explore, formatDay, hideTip, mark, moveDay, showTip, swatch,
  tableRow,
} from "./common.js";

const SCALES = [1, 2, 4, 6, 8, 12, 16, 20, 24]; // hours at the top of the chart
let period = "week";
let shown = null;

const longDay = (day) => formatDay(day, { weekday: "long", day: "numeric", month: "long" });

const replaceDays = explore($("days"), (column) => {
  const day = shown.days[[...$("days").children].indexOf(column)];
  showTip(column, duration(day.total), longDay(day.day), ...day.categories.map((category) => {
    const line = element("span", "tip-row");
    line.append(swatch(category.slot), element("span", "", category.name),
      element("span", "time", duration(category.seconds)));
    return line;
  }));
});

function drawDays(data) {
  const longest = Math.max(...data.days.map((d) => d.total)) / 3600;
  const top = SCALES.find((hours) => hours >= longest) || 25;
  $("days-axis").replaceChildren(...[top, top / 2, 0].map((h) => element("span", "", `${h}h`)));
  replaceDays(data.days.map((day) => {
    const column = mark(element("div", "day"), `${longDay(day.day)}: ${duration(day.total)}`);
    const stack = element("div", "stack");
    stack.style.height = `${(day.total / 3600 / top) * 100}%`;
    // Fixed order from the bottom, so the same colour is easy to follow from day to day.
    const parts = new Map();
    for (const category of day.categories) {
      const slot = category.slot || 99; // everything without a colour is one gray part
      parts.set(slot, (parts.get(slot) || 0) + category.seconds);
    }
    stack.append(...[...parts].sort(([a], [b]) => b - a).map(([slot, seconds]) => {
      const part = element("i");
      part.style.flexGrow = seconds / day.total;
      part.style.background = color(slot === 99 ? null : slot);
      return part;
    }));
    const number = Number(day.day.slice(8));
    const name = data.period === "week" ? formatDay(day.day, { weekday: "short" })
      : number % 5 === 1 && number < 31 ? String(number) : "";
    column.append(stack, element("span", "", name));
    return column;
  }));
  $("days").classList.toggle("month", data.period === "month");
}

function change(now, before) {
  const difference = now - before;
  if (Math.abs(difference) < 60) return "no change";
  return `${duration(Math.abs(difference))} ${difference > 0 ? "more" : "less"}`;
}

function drawTable(data) {
  const names = data.categories.filter((c) => c.seconds);
  const head = element("tr");
  head.append(...["Day", "Total", ...names.map((c) => c.name)].map((text) => element("th", "", text)));
  $("trends-head").replaceChildren(head);
  $("trends-table").replaceChildren(...data.days.filter((d) => d.total).map((day) => {
    const seconds = new Map(day.categories.map((c) => [c.id, c.seconds]));
    return tableRow(formatDay(day.day, { weekday: "short", day: "numeric", month: "short" }),
      duration(day.total), ...names.map((c) => duration(seconds.get(c.id) || 0)));
  }));
}

function name(data) {
  if (data.period === "month") return formatDay(data.first, { month: "long", year: "numeric" });
  if (data.under_way) return "This week";
  const options = { day: "numeric", month: "short" };
  return `${formatDay(data.first, options)} – ${formatDay(data.last, { ...options, year: "numeric" })}`;
}

export default {
  url: (day) => `/api/trends?period=${period}${day ? `&date=${day}` : ""}`,

  period: (data) => ({
    name: name(data),
    unit: data.period,
    previous: data.first > data.first_day && moveDay(data.first, -1),
    next: data.last < data.today && moveDay(data.last, 1),
  }),

  draw(data) {
    shown = data;
    $("trends-total").textContent = duration(data.total);
    const before = data.under_way
      ? `the same point last ${data.period}` : `the ${data.period} before`;
    $("trends-change").textContent = data.previous === null
      ? `There is no full ${data.period} before this one to compare with yet.`
      : `${change(data.total, data.previous).replace("no change", "No change")} ${
        Math.abs(data.total - data.previous) < 60 ? "from" : "than"} ${before}`;
    $("trends-average").textContent = data.days_used
      ? `${duration(data.average)} a day on average, over ${data.days_used} ${
        data.days_used === 1 ? "day" : "days"} with screen time`
      : "No screen time was recorded.";
    drawDays(data);
    $("trends-categories").replaceChildren(...data.categories.map((category) => {
      const row = element("li");
      row.append(swatch(category.slot), element("span", "name", category.name),
        element("span", "quiet rating", RATINGS[category.rating]),
        element("span", "quiet change",
          category.previous === null ? "" : change(category.seconds, category.previous)),
        element("span", "time", duration(category.seconds)));
      return row;
    }));
    drawTable(data);
  },

  start(reload) {
    for (const button of $("periods").children) {
      button.onclick = () => {
        period = button.value;
        for (const other of $("periods").children) {
          other.setAttribute("aria-pressed", String(other === button));
        }
        hideTip();
        reload();
      };
    }
  },
};
