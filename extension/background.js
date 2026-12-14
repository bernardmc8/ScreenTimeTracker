// Tells the Screen Time Tracker on this PC which website is in front.
// Only the host name is sent, such as "youtube.com": never the page, its title or its
// address. Nothing is sent anywhere else, and private windows are not visible here.

const PORTS = [48620, 48621, 48622];
const APP_ID = "screentime-tracker";
const RETRY_MS = 10_000;

const browser = navigator.userAgentData?.brands.some((b) => b.brand === "Microsoft Edge")
  ? "edge" : "chrome";
let front; // false after focus moved to another app or a private window
let port = null;
let lastFailure = 0;
let sending = false;
let again = false;

async function profileId() {
  let { profile } = await chrome.storage.session.get("profile");
  if (!profile) {
    profile = crypto.randomUUID();
    await chrome.storage.session.set({ profile });
  }
  return profile;
}

async function currentSite() {
  // Two independent checks that a window this extension may see is in front. When a
  // private window is, the last focus event said "none".
  front ??= (await chrome.storage.session.get("front")).front;
  if (front === false) return null;
  const [tab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  if (!tab?.url || tab.incognito) return null;
  const window = await chrome.windows.get(tab.windowId);
  if (!window.focused) return null;
  const url = new URL(tab.url);
  return /^https?:$/.test(url.protocol) ? url.hostname : null;
}

// Make sure it is the tracker that is listening before telling it anything.
async function findTracker() {
  for (const candidate of PORTS) {
    try {
      const response = await fetch(`http://127.0.0.1:${candidate}/api/status`, {
        signal: AbortSignal.timeout(2000),
      });
      if ((await response.json()).app === APP_ID) return candidate;
    } catch {
      // Nothing there, or another program.
    }
  }
  return null;
}

async function send() {
  if (!port) {
    if (Date.now() - lastFailure < RETRY_MS) return;
    port = await findTracker();
    if (!port) {
      lastFailure = Date.now();
      return;
    }
  }
  const profile = await profileId();
  const site = await currentSite(); // read last, so it is as fresh as possible
  try {
    const response = await fetch(`http://127.0.0.1:${port}/api/site`, {
      method: "POST",
      body: JSON.stringify({ profile, browser, site }),
      signal: AbortSignal.timeout(2000),
    });
    if (!response.ok) port = null;
  } catch {
    port = null; // the tracker stopped; look for it again next time
  }
}

async function report() {
  again = true;
  if (sending) return; // the loop below picks up the newest state
  sending = true;
  try {
    while (again) {
      again = false;
      await send();
    }
  } catch (error) {
    console.warn("Could not report the site:", error);
  } finally {
    sending = false;
  }
}

chrome.tabs.onActivated.addListener(report);
chrome.tabs.onRemoved.addListener(report);
chrome.tabs.onUpdated.addListener((_id, change, tab) => {
  if (tab.active && (change.url || change.status === "complete")) report();
});
chrome.windows.onFocusChanged.addListener((id) => {
  front = id !== chrome.windows.WINDOW_ID_NONE;
  chrome.storage.session.set({ front });
  report();
  setTimeout(report, 1000); // in case Windows had not finished switching
});

chrome.alarms.onAlarm.addListener(report);
chrome.alarms.create("check-in", { periodInMinutes: 0.5 });
chrome.runtime.onInstalled.addListener(report);
chrome.runtime.onStartup.addListener(report);
report();
