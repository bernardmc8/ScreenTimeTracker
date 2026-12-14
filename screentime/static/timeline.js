import {
  $, REASONS, RATINGS, clock, dayName, duration, element, explore, hourName, mark, moveDay, showTip,
  tableRow,
} from "./common.js";

const exact = { hour: "numeric", minute: "2-digit", second: "2-digit" };
let shown = null;

const what = (block) => block.site || block.name || REASONS[block.state] || block.state;
const length = (block) =>
  block.seconds < 60 ? `${Math.max(1, Math.round(block.seconds))}s` : duration(block.seconds);
const times = (block) => `${clock(block.start, exact)} to ${clock(block.end, exact)}`;
const kind = (block) =>
  block.state === "active" ? `${block.category} · ${RATINGS[block.rating]}` : "Not counted";

const replaceRows = explore($("rows"), (node) => {
  const block = shown.blocks[node.dataset.block];
  const lines = [times(block), kind(block)];
  if (block.site) lines.splice(1, 0, `in ${block.name}`);
  showTip(node, `${what(block)}, ${length(block)}`, ...lines);
});

function drawRows(data) {
  const pieces = Array.from({ length: data.hours }, () => []);
  data.blocks.forEach((block, index) => {
    const first = Math.floor((block.start - data.start) / 3600);
    for (let hour = first; hour < data.hours; hour++) {
      const start = data.start + hour * 3600;
      const from = Math.max(block.start, start);
      const to = Math.min(block.end, start + 3600);
      if (to <= from) break;
      const piece = mark(element("i"), `${what(block)}, ${length(block)}, ${times(block)}, ${kind(block)}`);
      piece.dataset.block = index;
      piece.dataset.rating = block.rating || "none";
      piece.style.left = `${((from - start) / 3600) * 100}%`;
      piece.style.width = `max(1px, ${((to - from) / 3600) * 100}% - 1px)`;
      if (to - from >= 120) piece.append(element("span", "", what(block)));
      pieces[hour].push(piece);
    }
  });
  // Hours before the first use and after the last are left out.
  const used = data.blocks.filter((b) => b.state === "active");
  const hourOf = (time) => Math.floor((time - data.start) / 3600);
  const from = used.length ? hourOf(used[0].start) : 0;
  const to = used.length ? hourOf(used[used.length - 1].end - 0.001) : -1;
  const rows = [];
  for (let hour = from; hour <= to; hour++) {
    const row = element("div", "row");
    const track = element("div", "track");
    track.append(...pieces[hour]);
    row.append(element("span", "", hourName(data.start + hour * 3600)), track);
    rows.push(row);
  }
  replaceRows(rows);
  fitLabels();
}

// A name is shown only where all of it fits.
function fitLabels() {
  const labels = [...$("rows").querySelectorAll(".track span")];
  const fits = labels.map((label) => label.offsetWidth + 10 <= label.parentElement.offsetWidth);
  labels.forEach((label, index) => { label.style.visibility = fits[index] ? "" : "hidden"; });
}

function drawTable() {
  if (!shown || !$("timeline-details").open) return; // can be long, so only when it is open
  $("timeline-table").replaceChildren(...shown.blocks.map((block) => tableRow(
    clock(block.start, exact), clock(block.end, exact), length(block),
    block.site ? `${block.site} (${block.name})` : what(block), kind(block),
  )));
}

export default {
  url: (day) => `/api/timeline${day ? `?date=${day}` : ""}`,

  period: (data) => ({
    name: dayName(data.day, data.today),
    unit: "day",
    previous: data.day > data.first_day && moveDay(data.day, -1),
    next: data.day < data.today && moveDay(data.day, 1),
  }),

  draw(data) {
    shown = data;
    $("timeline-total").textContent = duration(data.total);
    $("timeline-switches").textContent = data.total
      ? `${data.switches} ${data.switches === 1 ? "switch" : "switches"} between apps or websites · Longest without one: ${duration(data.longest)}`
      : "";
    $("timeline-card").hidden = !data.total;
    $("no-timeline").hidden = data.total > 0;
    drawRows(data);
    drawTable();
  },

  start() {
    $("timeline-details").addEventListener("toggle", drawTable);
    addEventListener("resize", fitLabels);
  },
};
