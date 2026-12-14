import { $, RATINGS, clock, confirmed, duration, element } from "./common.js";

const PARTS = { ...RATINGS, away: "Away", untracked: "Untracked" };
const shortTime = { hour: "numeric", minute: "2-digit" };
let running = null;
let drawn = "";
let reload = null;
let send = null;

// Untracked time, such as while paused, says nothing about how the session went.
function productiveShare(split) {
  const tracked = Object.values(split).reduce((a, b) => a + b, 0) - split.untracked;
  return tracked >= 1 ? `${Math.round((split.productive / tracked) * 100)}% productive` : "";
}

function splitBar(split) {
  const bar = element("div", "split");
  bar.setAttribute("aria-hidden", "true");
  const total = Object.values(split).reduce((a, b) => a + b, 0);
  for (const [part, seconds] of Object.entries(split)) {
    if (seconds < 1) continue;
    const piece = element("i");
    piece.dataset.rating = part;
    piece.style.flexGrow = seconds / total;
    bar.append(piece);
  }
  return bar;
}

const splitText = (split) => Object.entries(split).filter(([, seconds]) => seconds >= 1)
  .map(([part, seconds]) => `${PARTS[part]} ${duration(seconds)}`).join(" · ");

function when(start) {
  const date = new Date(start * 1000);
  const options = { weekday: "short", day: "numeric", month: "short" };
  const day = date.toDateString() === new Date().toDateString() ? "Today" : date.toLocaleDateString([], options);
  return `${day}, ${clock(start, shortTime)}`;
}

function sessionRow(session) {
  const row = element("li");
  const name = session.task || "Focus session";
  const head = element("div", "session-head");
  const remove = element("button", "small", "Delete");
  confirmed(remove, `Delete ${name}`, "Really delete?", () => change("/api/focus/delete", { id: session.id }));
  head.append(element("strong", "name", name),
    element("span", "quiet", productiveShare(session.split)), remove);
  const length = session.end - session.start;
  const early = session.planned - length >= 60 ? ` of ${duration(session.planned)} planned` : "";
  row.append(head,
    element("p", "quiet", `${when(session.start)} · ${duration(length)}${early}`),
    splitBar(session.split), element("p", "quiet", splitText(session.split)));
  return row;
}

function tick() {
  if (!running) return;
  const left = Math.max(0, Math.ceil(running.start + running.planned - Date.now() / 1000));
  const two = (n) => String(n).padStart(2, "0");
  const hours = Math.floor(left / 3600);
  $("focus-left").textContent =
    `${hours ? `${hours}:${two(Math.floor(left / 60) % 60)}` : Math.floor(left / 60)}:${two(left % 60)}`;
  $("focus-progress").style.width = `${(1 - left / running.planned) * 100}%`;
  if (!left) {
    running = null;
    reload();
  }
}

function draw(data) {
  running = data.running;
  $("focus-form").hidden = Boolean(running);
  $("focus-running").hidden = !running;
  if (running) {
    $("focus-task").textContent = running.task || "Focus session";
    $("focus-until").textContent = `Ends at ${clock(running.start + running.planned, shortTime)}`;
    $("focus-so-far").textContent = splitText(running.split);
    tick();
  }
  const text = JSON.stringify(data.sessions);
  if (text === drawn) return; // leaves a half-finished click alone
  drawn = text;
  $("sessions").replaceChildren(...data.sessions.map(sessionRow));
  $("no-sessions").hidden = data.sessions.length > 0;
}

async function change(path, body) {
  const data = await send(path, body);
  if (data) draw(data);
  return data;
}

export default {
  url: () => "/api/focus",
  draw,

  start(load, sender) {
    reload = load;
    send = sender;
    $("focus-form").onsubmit = async (event) => {
      event.preventDefault();
      const body = { task: $("focus-name").value, minutes: Number($("focus-minutes").value) };
      if (await change("/api/focus/start", body)) {
        $("focus-name").value = "";
        $("focus-stop").focus();
      }
    };
    for (const button of $("focus-lengths").children) {
      button.onclick = () => { $("focus-minutes").value = button.value; };
    }
    $("focus-stop").onclick = () => change("/api/focus/stop");
    setInterval(tick, 1000);
  },
};
