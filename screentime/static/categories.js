import { $, RATINGS, confirmed, duration, element, swatch } from "./common.js";

const LIMIT = 100; // rows per list; the search finds the rest
let shown = null;
let send = null;

function options(select, choices, value) {
  select.replaceChildren(...choices.map(([id, text]) => new Option(text, id)));
  select.value = value;
  return select;
}
const ratingChoices = Object.entries(RATINGS);

// Saves, then draws the answer. After an error the old values come back.
async function save(path, body) {
  const data = await send(path, body);
  if (data) shown = data;
  const focused = document.activeElement.id;
  draw();
  if (focused) $(focused)?.focus();
  return Boolean(data);
}

function categoryRow(category) {
  const row = element("li");
  const name = element("input");
  name.id = `name-${category.id}`;
  name.value = category.name;
  name.maxLength = 40;
  name.setAttribute("aria-label", `Name of ${category.name}`);
  const rating = options(element("select"), ratingChoices, category.rating);
  rating.id = `rating-${category.id}`;
  rating.setAttribute("aria-label", `Rating of ${category.name}`);
  name.onchange = rating.onchange = () =>
    save("/api/category", { id: category.id, name: name.value, rating: rating.value });
  const remove = element("button", "", "Delete");
  confirmed(remove, `Delete ${category.name}`, "Really delete?",
    () => save("/api/category/delete", { id: category.id }));
  row.append(swatch(category.slot), name, rating, remove);
  return row;
}

function drawList(kind, items) {
  const search = $("search").value.trim().toLowerCase();
  const unsorted = $("unsorted").checked;
  const found = items.filter((item) =>
    (item.name.toLowerCase().includes(search) || item.key.includes(search))
    && !(unsorted && (item.category || item.parent)));
  $(`sort-${kind}s`).replaceChildren(...found.slice(0, LIMIT).map((item) => {
    const row = element("li");
    const name = element("span", "name", item.name);
    name.title = item.key;
    const none = item.parent ? `${item.parent_category} (from ${item.parent})`
      : kind === "site" ? "Same as the browser" : "Uncategorized";
    const select = options(element("select"),
      [["", none], ...shown.categories.map((c) => [c.id, c.name])], item.category ?? "");
    select.id = `${kind}-${item.key}`;
    select.setAttribute("aria-label", `Category of ${item.name}`);
    select.onchange = () => save("/api/assign",
      { kind, key: item.key, category: select.value ? Number(select.value) : null });
    row.append(name, element("span", "time quiet", duration(item.seconds)), select);
    return row;
  }));
  const note = $(`sort-${kind}s-note`);
  const noun = kind === "app" ? "apps" : "websites";
  note.hidden = found.length > 0 && found.length <= LIMIT;
  note.textContent = found.length
    ? `Showing the ${LIMIT} most used of ${found.length}. Search to find the others.`
    : items.length ? `No ${noun} match.` : `No ${noun} have been recorded yet.`;
}

function draw() {
  $("category-list").replaceChildren(...shown.categories.map(categoryRow));
  drawList("app", shown.apps);
  drawList("site", shown.sites);
}

export default {
  url: () => "/api/categories",
  once: true, // not refreshed while you work on it

  draw(data) {
    shown = data;
    draw();
  },

  start(_, sender) {
    send = sender;
    options($("new-rating"), ratingChoices, "neutral");
    $("search").oninput = $("unsorted").onchange = () => {
      if (!shown) return;
      drawList("app", shown.apps);
      drawList("site", shown.sites);
    };
    $("new-category").onsubmit = async (event) => {
      event.preventDefault();
      const added = await save("/api/category",
        { name: $("new-name").value, rating: $("new-rating").value });
      if (added) $("new-name").value = "";
    };
  },
};
