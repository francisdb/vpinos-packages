// VPinOS Remote: mirrors the console menu from /api/events and sends
// presses to vpinos-remote. Everything shown comes from the menu's own
// state (see RemoteSocket in vpinos_menu.py); this page keeps none.
//
// Two modes. "menu": the menu is up, shown here, and the pad drives it
// through its socket. "keys": something else has the screen (a program
// the menu started, the classic menu, the shell), so the pad and the
// key buttons press real keys on the virtual keyboard (/api/keyboard).
"use strict";

const $ = (id) => document.getElementById(id);
let state = null;
let mode = "menu";         // "menu", "keys", or "none" (no keyboard either)
let lastToast = null;      // the last notification number seen
let events = null;
let shownDown = false;

// --- Talking to the server ---------------------------------------------

// Resolves to {ok, data}. A menu reply isn't drawn: it's the state from
// before the press took effect, and could be older than what
// /api/events already sent. The change arrives through /api/events.
async function post(path, body) {
  try {
    const r = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-VPinOS-Remote": "1" },
      body: JSON.stringify(body),
    });
    let data = {};
    try { data = await r.json(); } catch (_) { /* no body */ }
    return { ok: r.ok, data };
  } catch (e) {
    setOnline(false);
    return { ok: false, data: { error: "Can't reach the cabinet." } };
  }
}

async function realKey(body) {
  const { ok, data } = await post("/api/keyboard", body);
  const err = $("keys-error");
  err.hidden = ok;
  if (!ok) err.textContent = data.error || "That didn't work.";
  return ok;
}

function buzz() {
  if (navigator.vibrate) navigator.vibrate(12);
}

// A pad button: the menu's key, or the real key in keys mode.
function padPress(b) {
  buzz();
  if (mode === "keys") realKey({ key: b.dataset.raw });
  else if (mode === "menu") post("/api/key", { key: b.dataset.key });
}

function connect() {
  events = new EventSource("/api/events");
  events.onopen = () => setOnline(true);
  events.onmessage = (e) => {
    setOnline(true);
    try { render(JSON.parse(e.data)); } catch (_) { /* a bad frame: wait for the next */ }
  };
  events.onerror = () => setOnline(false);  // EventSource reconnects by itself
}

function setOnline(on) {
  $("dot").className = "dot " + (on ? "on" : "off");
  $("offline").hidden = on || shownDown;
}

// --- Drawing the state -------------------------------------------------

function render(s) {
  state = s;
  $("connecting").hidden = true;
  $("host").textContent = s.host || "";

  if (s.going_down) return showDown(s.going_down);

  const menu = s.menu !== false;
  const running = menu && s.running;
  const live = menu && !running;
  mode = live ? "menu" : (s.keyboard ? "keys" : "none");
  const updating = running && /update/i.test(s.running);
  $("nomenu").hidden = menu;
  $("running").hidden = !running;
  if (running) $("running-name").textContent = s.running;
  $("update-warning").hidden = !updating;
  for (const id of ["path", "items", "help"]) $(id).hidden = !live;
  $("info").hidden = !live || !s.info;
  $("keys").hidden = mode !== "keys";
  $("nokeyboard").hidden = mode !== "none";
  $("pad").classList.toggle("disabled", mode === "none");
  $("pad").classList.toggle("raw", mode === "keys");
  $("back-label").textContent = mode === "keys" ? "" : "Back";

  // Before Shutdown/Reboot: what would be cut off.
  const warn = $("power-warning");
  warn.hidden = !running;
  if (updating) warn.textContent = "An update is running. Turning the cabinet off before it finishes can leave VPinOS half-updated.";
  else if (running) warn.textContent = s.running + " is running on the cabinet.";

  if (live) {
    renderPath(s.path || []);
    $("info").textContent = s.info || "";
    renderItems(s.items || [], s.highlighted);
    $("help").textContent = s.help || "";
  }
  renderDialog(live ? s.dialog : null);
  renderToast(s.toast);
}

function renderPath(path) {
  const nav = $("path");
  nav.textContent = "";
  path.forEach((part, i) => {
    if (i) {
      const sep = document.createElement("span");
      sep.className = "sep";
      sep.textContent = "›";
      nav.appendChild(sep);
    }
    const span = document.createElement("span");
    span.className = "part";
    span.textContent = part;
    nav.appendChild(span);
  });
}

function renderItems(items, highlighted) {
  const list = $("items");
  list.textContent = "";
  let hlRow = null;
  for (const item of items) {
    const li = document.createElement("li");
    if (item.sep) {
      li.className = "sep";
      li.setAttribute("role", "separator");
      list.appendChild(li);
      continue;
    }
    li.className = "row";
    li.setAttribute("role", "option");
    const isHl = item.id === highlighted;
    li.setAttribute("aria-selected", isHl ? "true" : "false");
    if (isHl) { li.classList.add("hl"); hlRow = li; }

    const k = document.createElement("span");
    k.className = "key";
    k.textContent = item.key || "";
    const label = document.createElement("span");
    label.className = "label";
    if (item.marked !== null && item.marked !== undefined) {
      const mark = document.createElement("span");
      mark.className = "mark";
      mark.textContent = item.marked ? "●" : "○";
      label.appendChild(mark);
    }
    label.appendChild(document.createTextNode(item.label));
    const value = document.createElement("span");
    value.className = "value";
    value.textContent = item.value || "";

    li.append(k, label, value);
    li.addEventListener("click", () => {
      buzz();
      post("/api/select", { id: item.id });
    });
    list.appendChild(li);
  }
  // Keep the cabinet's highlight in view when the D-pad moves it.
  if (hlRow) hlRow.scrollIntoView({ block: "nearest" });
}

function renderDialog(d) {
  const box = $("dialog");
  if (!d) { box.hidden = true; return; }
  box.hidden = false;
  $("dialog-text").textContent = d.text || "";
  $("dialog-spinner").hidden = d.type !== "busy";
  const buttons = $("dialog-buttons");
  // Rebuilt only when the kind changes, so a tap isn't lost to a redraw.
  const kind = d.type + ":" + (d.focus || "");
  if (buttons.dataset.kind === kind) return;
  buttons.dataset.kind = kind;
  buttons.textContent = "";
  const add = (text, cls, fn) => {
    const b = document.createElement("button");
    b.textContent = text;
    b.className = cls;
    b.addEventListener("click", () => { buzz(); fn(); });
    buttons.appendChild(b);
  };
  if (d.type === "confirm") {
    add("Yes", "yes" + (d.focus === "yes" ? " focus" : ""), () => post("/api/answer", { yes: true }));
    add("No", "no" + (d.focus === "no" ? " focus" : ""), () => post("/api/answer", { yes: false }));
  } else if (d.type === "message") {
    add("OK", "focus", () => post("/api/answer", { yes: true }));
  }
}

let toastTimer = null;
function renderToast(t) {
  // What was there when the page opened is old news.
  if (lastToast === null) { lastToast = t ? t.n : 0; return; }
  if (!t || t.n === lastToast) return;
  lastToast = t.n;
  const el = $("toast");
  el.textContent = t.text;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, 5000);
}

function showDown(action) {
  if (shownDown) return;
  shownDown = true;
  if (events) events.close();
  $("power").hidden = true;
  $("dialog").hidden = true;
  $("offline").hidden = true;
  $("down-text").textContent = action === "reboot" ? "The cabinet is rebooting" : "The cabinet is shutting down";
  $("down").hidden = false;
  if (action === "reboot") waitForReboot();
}

// After a reboot, come back by ourselves once the server answers again
// (only if Remote Control is still on, which it is unless changed).
function waitForReboot() {
  let sawItGo = false;
  const timer = setInterval(async () => {
    try {
      const r = await fetch("/api/state", { cache: "no-store" });
      const s = await r.json();
      if (sawItGo && !s.going_down) { clearInterval(timer); location.reload(); }
    } catch (_) {
      sawItGo = true;
    }
  }, 3000);
}

// --- The pad -----------------------------------------------------------

// Up and Down repeat while held, like a held arrow key.
for (const b of document.querySelectorAll(".pad")) {
  const k = b.dataset.key;
  const press = () => padPress(b);
  let delay = null, repeat = null;
  const stop = () => {
    clearTimeout(delay); clearInterval(repeat);
    delay = repeat = null;
    b.classList.remove("pressed");
  };
  b.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    b.classList.add("pressed");
    press();
    if (k === "up" || k === "down") {
      delay = setTimeout(() => { repeat = setInterval(press, 140); }, 400);
    }
  });
  for (const ev of ["pointerup", "pointerleave", "pointercancel"]) b.addEventListener(ev, stop);
  b.addEventListener("contextmenu", (e) => e.preventDefault());
}

// Launch (keys mode only): VPX's Launch Ball key, Enter ("launch" on the server).
{
  const b = $("launch");
  const stop = () => b.classList.remove("pressed");
  b.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    if (mode !== "keys") return;
    b.classList.add("pressed");
    buzz();
    realKey({ key: "launch" });
  });
  for (const ev of ["pointerup", "pointerleave", "pointercancel"]) b.addEventListener(ev, stop);
  b.addEventListener("contextmenu", (e) => e.preventDefault());
}

// The key buttons (keys mode): a named key, or a letter typed as text.
for (const b of document.querySelectorAll(".k")) {
  b.addEventListener("click", () => {
    buzz();
    realKey(b.dataset.k ? { key: b.dataset.k } : { text: b.dataset.t });
  });
}

$("type").addEventListener("submit", async (e) => {
  e.preventDefault();
  const text = $("type-text").value;
  const enter = $("type-enter").checked;
  if (!text && !enter) return;
  buzz();
  if (await realKey({ text, enter })) $("type-text").value = "";
});

// A keyboard works too, on a laptop or tablet -- not while typing in
// the text box, which needs its own Backspace and arrows.
document.addEventListener("keydown", (e) => {
  if (!$("power").hidden) { if (e.key === "Escape") closePower(); return; }
  if (e.target instanceof HTMLInputElement) return;
  if (mode === "keys") {
    const raw = { ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right",
                  Enter: "enter", Escape: "esc", Backspace: "backspace", Tab: "tab", " ": "space",
                  PageUp: "pageup", PageDown: "pagedown" };
    if (raw[e.key]) { e.preventDefault(); buzz(); realKey({ key: raw[e.key] }); }
    else if (e.key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey) {
      e.preventDefault(); realKey({ text: e.key });
    }
    return;
  }
  if (mode !== "menu") return;
  const d = state && state.dialog;
  if (d && d.type === "confirm" && (e.key === "y" || e.key === "n")) {
    post("/api/answer", { yes: e.key === "y" }); e.preventDefault(); return;
  }
  const map = { ArrowUp: "up", ArrowDown: "down", Enter: "select", ArrowRight: "select",
                Escape: "back", Backspace: "back", ArrowLeft: "back" };
  if (map[e.key]) { e.preventDefault(); buzz(); post("/api/key", { key: map[e.key] }); }
});

// --- Power -------------------------------------------------------------

function openPower() { buzz(); $("power").hidden = false; }
function closePower() { $("power").hidden = true; }

$("power-open").addEventListener("click", openPower);
$("power-cancel").addEventListener("click", closePower);
$("power").addEventListener("click", (e) => { if (e.target === $("power")) closePower(); });

// Press and hold for a second, so a phone in a pocket can't do it.
for (const b of document.querySelectorAll(".hold")) {
  let timer = null;
  const cancel = () => { clearTimeout(timer); timer = null; b.classList.remove("holding"); };
  b.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    buzz();
    b.classList.add("holding");
    timer = setTimeout(async () => {
      timer = null;
      if (navigator.vibrate) navigator.vibrate([40, 60, 40]);
      const action = b.dataset.power;
      if ((await post("/api/power", { action })).ok) showDown(action);
      b.classList.remove("holding");
    }, 1000);
  });
  for (const ev of ["pointerup", "pointerleave", "pointercancel"]) b.addEventListener(ev, cancel);
  b.addEventListener("contextmenu", (e) => e.preventDefault());
}

connect();
