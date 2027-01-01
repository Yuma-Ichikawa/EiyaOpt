import { button, h, icon, iconButton, logo, menu, sheet, toast } from "./dom.js";
import * as api from "./api.js";
import { editor, focusCell } from "./editor.js";
import { setLanguage, t } from "./i18n.js";
import { compare, connect, examplesOf, home, modelStart, openEntry, settings, withAI } from "./pages.js";
import { results } from "./results.js";
import { grids, sheetOf } from "./grid.js";
import * as stage from "./stage.js";
import { ACCEPT, attach, planPage } from "./autopilot.js";
import { blank, canRedo, canUndo, change, history as works, initialLanguage, isCurved, isSmall, openFileStore, persist, remember, slim, state, travel } from "./store.js";

const app = document.getElementById("app");
const NAV = ["home", "plan", "model", "compare", "settings"];
const ROUTES = [...NAV, "connect"];
const mac = /Mac|iPhone|iPad/.test(navigator.platform);
const keys = combo => combo.replace("mod+", mac ? "⌘" : "Ctrl+").replace("shift+", mac ? "⇧" : "Shift+").replace("enter", mac ? "↩" : "Enter");
let resultSlot;

let timer, controller = null; // the solve that waits, and the one that runs

const hooks = {
  refresh: render, refreshResult, go, load, open: openFile, solve: press, stop, exportMenu,
  create: () => { load(blank(), { untouched: true }); focusCell("v:0:0"); }, exportDocument, changed: scheduleSolve, applySettings, adopt, notify, canNotify, announce,
};

function applySettings() {
  const { theme } = state.settings;
  if (theme === "system") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = theme;
  setLanguage(initialLanguage());
  document.getElementById("skip").textContent = t("skip");
}

// A model without an answer gets one when it is opened. While it is edited, only small ones
// are solved at once.
function answerSoon() {
  const size = state.route === "model" && !state.result && !controller ? state.current?.variables.length : 0;
  if (!size || size > 3000 || !state.settings.auto) return;
  state.soon = true;
  clearTimeout(timer);
  timer = setTimeout(solve, 0);
}

function go(route) {
  state.route = ROUTES.includes(route) ? route : "home";
  answerSoon();
  if (location.hash !== `#${state.route}`) history.pushState(null, "", `#${state.route}`);
  render();
  document.getElementById("content").focus({ preventScroll: true });
  document.querySelector(".page")?.classList.add("entering");
}

function load(model, { result = null, id = null, untouched = false } = {}) {
  cancelRun();
  change(structuredClone(model), { fresh: true, id, untouched });
  state.view = "table";
  state.tab = "answer";
  if (result) { state.result = result; state.stale = false; remember(outcome(result)); }
  go("model");
}
const outcome = r => ({ status: r.status, objective: r.objective });

function nav() {
  const item = (route, active) => h("button", { type: "button", "aria-current": active ? "page" : null, onclick: () => go(route) },
    icon(route), h("span", null, t(route)));
  return NAV.map(route => item(route, state.route === route || (route === "settings" && state.route === "connect")));
}

function toolbar() {
  const model = state.route === "model" && state.current;
  return h("header", { class: "toolbar" },
    iconButton("sidebar", t("toggleSidebar"), () => { state.collapsed = !state.collapsed; persist(); render(); }, { class: "compact-hide", "aria-pressed": String(!state.collapsed) }),
    model ? h("input", { class: "title", "aria-label": t("modelName"), maxlength: 256, value: model.name, autocomplete: "off",
      onchange: event => {
        const name = event.target.value.trim();
        if (!name) { event.target.value = state.current.name; return; }
        const stale = state.stale;
        change({ ...state.current, name });
        state.stale = stale;
        render();
      } }) : h("span", { class: "grow strong page-title" }, t(state.route)),
    model && h("div", { class: "group glass" },
      iconButton("undo", `${t("undo")} (${keys("mod+Z")})`, () => step(true), { disabled: !canUndo(), "data-undo": true }),
      iconButton("redo", `${t("redo")} (${keys("mod+shift+Z")})`, () => step(false), { disabled: !canRedo(), "data-redo": true, class: "compact-hide" })),
    h("div", { class: "group glass" },
      iconButton("search", `${t("commands")} (${keys("mod+K")})`, palette, { class: model ? "compact-hide" : "" }),
      model && iconButton("share", t("exportMenu"), event => exportMenu(event.currentTarget))),
    model && button(t(state.run ? "stop" : "solve"), () => (state.run ? stop() : press()), {
      icon: state.run ? "stop" : "play", class: state.run ? "" : "primary", id: "solve", title: keys("mod+enter"),
    }));
}

function page() {
  if (state.route === "home") return home(hooks);
  if (state.route === "plan") return planPage(hooks);
  if (state.route === "compare") return compare(hooks);
  if (state.route === "connect") return connect(hooks);
  if (state.route === "settings") return settings(hooks);
  if (!state.current) return modelStart(hooks);
  resultSlot = h("div", { class: "span-result" }, results(hooks));
  const model = h("div", { class: "span-model" }, editor(hooks));
  // A model that is too large for a table leaves the space to its plan.
  const large = !isSmall(state.current) && state.view === "table";
  return h("div", { class: `page grid ${large ? "plan-first" : ""}` }, h("h1", { class: "visually-hidden" }, state.current.name),
    large ? [resultSlot, model] : [model, resultSlot]);
}

function render() {
  const old = document.getElementById("content");
  const keep = old?.dataset.route === state.route;
  const scroll = keep ? old.scrollTop : 0;
  const focus = keep ? document.activeElement?.dataset?.cell : null;
  document.title = state.route === "model" && state.current ? `${state.current.name} · EiyaOpt` : `${t(state.route)} · EiyaOpt`;
  app.className = `shell ${state.collapsed ? "collapsed" : ""}`;
  const other = document.documentElement.lang === "ja" ? ["en", "English"] : ["ja", "日本語"];
  app.replaceChildren(
    h("aside", { class: "sidebar glass" }, h("div", { class: "brand" }, logo(), "EiyaOpt"),
      h("nav", { class: "nav", "aria-label": "EiyaOpt" }, nav()),
      works().length > 0 && h("div", { class: "nav" }, h("h2", { class: "nav-title" }, t("recent")),
        works().slice(0, 8).map(x => h("button", { type: "button", title: x.title, onclick: () => openEntry(x, hooks) }, h("span", null, x.title)))),
      h("div", { class: "nav sidebar-foot" }, h("button", { type: "button", lang: other[0], onclick: () => { state.settings.lang = other[0]; persist(); applySettings(); render(); } }, icon("globe"), h("span", null, other[1])))),
    h("div", { class: "main" }, toolbar(),
      h("main", { class: "content", id: "content", tabindex: -1, "data-route": state.route, onscroll: float }, page()),
      h("nav", { class: "tabbar glass", "aria-label": "EiyaOpt" }, nav())));
  document.getElementById("content").scrollTop = scroll;
  float();
  if (focus) document.querySelector(`[data-cell="${focus}"]`)?.focus();
}

// The toolbar gets its material once something is behind it.
function float() {
  const content = document.getElementById("content");
  content.parentElement.classList.toggle("scrolled", content.scrollTop > 8);
}

function refreshResult() {
  // In the full-window view the stage draws itself. The card follows when it closes.
  if (state.route !== "model" || !resultSlot?.isConnected || stage.inTheater()) return;
  resultSlot.replaceChildren(results(hooks));
  const old = document.querySelector(".toolbar");
  const fresh = toolbar();
  // Whoever is typing the name of the model keeps the cursor.
  if (old.querySelector(".title") === document.activeElement) old.querySelector("#solve").replaceWith(fresh.querySelector("#solve"));
  else old.replaceWith(fresh);
}

function scheduleSolve(delay = 450) {
  clearTimeout(timer);
  refreshResult();
  if (state.settings.auto && isSmall(state.current)) timer = setTimeout(() => solve(true), delay);
}

function cancelRun() {
  clearTimeout(timer);
  controller?.abort();
  controller = null;
  state.run = null;
  state.soon = false;
}

// Pressing “Solve” ends the edit in progress. Solving by itself must not: the person is typing
// the next number by then.
function press() {
  document.activeElement?.blur?.();
  return solve();
}

async function solve(quiet = false) {
  cancelRun();
  if (state.sourceError) return quiet ? undefined : toast(state.sourceError);
  const model = state.current;
  const { engine, time_limit: limit, threads } = state.settings;
  const mine = new AbortController();
  controller = mine;
  const run = { trace: [], id: null, started: performance.now() };
  // Small solves end before a spinner would help. Show progress only if it takes a moment.
  const reveal = setTimeout(() => { state.run = run; refreshResult(); }, quiet ? 500 : 120);
  let painted = 0;
  // Watching costs a little time, so quick solves after an edit do without.
  const watch = stage.wanted() && (!quiet || !isSmall(model));
  stage.begin(model);
  const beat = setInterval(() => { if (state.run === run) refreshResult(); }, 1000);
  state.soon = !state.result;
  try {
    const r = await api.solve({ model, engine, time_limit: limit, threads, watch, lang: document.documentElement.lang }, {
      signal: mine.signal,
      onjob: id => { run.id = id; },
      onprogress: point => {
        run.trace.push(point);
        stage.record("progress", point);
        if (state.run === run && performance.now() - painted > 250) { painted = performance.now(); refreshResult(); }
      },
      onview: data => stage.record("view", data),
    });
    stage.record("finish", { status: r.status, objective: r.objective });
    run.long = performance.now() - run.started > 900;
    state.result = { ...r, model };
    state.watched = run.long && stage.filmed();
    if (run.long) announce(state.result);
    if (state.current === model) remember(outcome(r));
    state.stale = state.current !== model && JSON.stringify(state.current) !== JSON.stringify(model);
    if (run.stopped) toast(t("stopped"));
    // On narrow screens the result sits below the model that was just edited.
    if (!quiet && !state.untouched && innerWidth < 1200) setTimeout(() => resultSlot?.scrollIntoView({ behavior: "smooth", block: "start" }));
  } catch (error) {
    if (error.name === "AbortError") return;
    toast(error.message);
  } finally {
    clearTimeout(reveal);
    clearInterval(beat);
    if (controller === mine) { controller = null; state.run = null; state.soon = false; refreshResult(); }
  }
}

// A plan from one of the questions takes the place of the result. It is checked like any other.
async function adopt(values) {
  const { model, bound } = state.result;
  try {
    const r = await api.call("/api/check", { model, values, bound, lang: document.documentElement.lang });
    state.result = { ...r, model };
    state.watched = false;
    refreshResult();
  } catch (error) { toast(error.message); }
}

// A long search may outlast the patience to watch it.
function canNotify() { return "Notification" in window && Notification.permission === "default"; }
async function notify() {
  if (await Notification.requestPermission() === "granted") toast(t("willNotify"));
  if (state.route === "plan") render(); else refreshResult();
}
function announce(r, title = r.model?.name) {
  if (!document.hidden || !("Notification" in window) || Notification.permission !== "granted") return;
  const note = new Notification(title, { body: r.explanation.headline, tag: "eiyaopt" });
  note.onclick = () => { window.focus(); note.close(); };
}

async function stop() {
  const { run } = state;
  if (!run?.id) return cancelRun();
  run.stopped = true;
  await api.call(`/api/stop/${run.id}`, {}).catch(error => toast(error.message));
}

function step(back) {
  if (!travel(back)) return;
  render();
  scheduleSolve();
}

const safeName = () => state.current.name.replace(/[\\/:*?"<>|\s]+/g, "_").slice(0, 80);
async function exportAs(form, extension) {
  try {
    const { content } = await api.call("/api/export", { model: state.current, target: form });
    await api.save(`${safeName()}.${extension}`, content);
  } catch (error) { toast(error.message); }
}
// What a person wrote as a formula is saved as it stands, with its notes, finished or not.
function saveFile() {
  if (state.source !== null && state.view !== "json") return api.save(`${safeName()}.eiya`, state.source).catch(error => toast(error.message));
  return exportAs("text", "eiya");
}
async function exportDocument(target) {
  try {
    const current = state.result && !state.stale;
    const { content } = await api.call("/api/document", {
      model: state.current, result: current ? slim(state.result) : null, target, lang: document.documentElement.lang,
    });
    if (target === "html") await api.save(`${safeName()}.html`, content, "text/html");
    else if (target === "ics") await api.save(`${safeName()}.ics`, content, "text/calendar");
    else await api.save(`${safeName()}.xlsx`, content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", true);
  } catch (error) { toast(error.message); }
}
async function copyTable() {
  // Tabs and line breaks become cells in Excel, Google Sheets and Numbers.
  const clean = x => String(x).replace(/[\t\n]/g, " ");
  const { found, rest } = grids(Object.keys(state.result.values), state.result.values);
  const list = names => [[t("name"), t("value")], ...names.map(k => [k, state.result.values[k]])];
  const rows = state.asList || !found.length ? list(Object.keys(state.result.values))
    : [...found.flatMap(g => [...sheetOf(g.cells), []]), ...(rest.length ? list(rest) : [])];
  await api.copy(rows.map(r => r.map(clean).join("\t")).join("\n").trimEnd());
  toast(t("copied"));
}
function exportCsv() {
  const cell = x => (/[",\n]/.test(x) || /^[=+@-]/.test(x) && Number.isNaN(Number(x)) ? `"${String(x).replace(/^([=+@-])/, "'$1").replaceAll('"', '""')}"` : x);
  const rows = [[t("name"), t("value")], ...Object.entries(state.result.values)];
  // The byte order mark makes Excel read UTF-8.
  api.save(`${safeName()}.csv`, `\ufeff${rows.map(r => r.map(x => cell(String(x))).join(",")).join("\r\n")}\r\n`, "text/csv");
}
async function copyLink() {
  const data = JSON.stringify(state.current);
  if (data.length > 20000) return toast(t("linkTooLong"));
  const bytes = new TextEncoder().encode(data);
  const code = btoa(String.fromCharCode(...bytes)).replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, "");
  await api.copy(`${location.origin}/#model=${code}`);
  return toast(t("copied"));
}
const exportItems = () => [
  !state.current.quadratic?.length && !isCurved(state.current) && [t("exportExcel"), () => exportDocument("xlsx"), "model"],
  ...(state.result && !state.stale && Object.keys(state.result.values).length ? [
    [t("exportReport"), () => exportDocument("html"), "chart"], [t("copyTable"), copyTable, "copy"],
    ...(state.result.calendar ? [[t("exportCalendar"), () => exportDocument("ics"), "calendar"]] : [])] : []),
  [t("exportText"), () => exportAs("text", "eiya"), "model"],
  [t("exportJson"), () => exportAs("json", "json"), "model"],
  [t("exportLp"), () => exportAs("lp", "lp"), "model"],
  [t("exportMps"), () => exportAs("mps", "mps"), "model"],
  [t("exportPython"), () => exportAs("python", "py"), "model"],
  ...(state.result && Object.keys(state.result.values).length ? [
    [t("exportCsv"), exportCsv, "chart"],
    [t("exportResult"), () => api.save(`${safeName()}-result.json`, JSON.stringify(state.result, null, 2), "application/json"), "chart"],
    [t("print"), () => print(), "chart"]] : []),
  [t("copyLink"), copyLink, "copy"],
].filter(Boolean);
function exportMenu(anchor) { menu(anchor, exportItems()); }

const picker = h("input", { type: "file", accept: ".eiya,.txt,.json,.lp,.mps,.nl,.xlsx", hidden: true,
  onchange: () => { if (picker.files[0]) readFile(picker.files[0]); picker.value = ""; } });
document.body.append(picker);
function openFile() { picker.click(); }
const MODELS = /\.(eiya|lp|mps|nl|json)$/i;
// Model files open as models. Everything else is material for the autopilot.
async function receive(files) {
  if (files.length === 1 && MODELS.test(files[0].name)) return readFile(files[0]);
  if (files.length === 1 && /\.xlsx$/i.test(files[0].name) && await readFile(files[0], true)) return undefined;
  const good = files.filter(f => ACCEPT.split(",").some(x => f.name.toLowerCase().endsWith(x)));
  if (!good.length) return toast(t("unknownFile"));
  return attach(good, hooks);
}
async function readFile(file, quiet = false) {
  if (file.size > 40_000_000) return toast(t("fileTooLarge"));
  if (/\.xlsx$/i.test(file.name)) {
    const bytes = new Uint8Array(await file.arrayBuffer());
    let binary = "";
    for (let i = 0; i < bytes.length; i += 32768) binary += String.fromCharCode(...bytes.subarray(i, i + 32768));
    return openContent(file.name, btoa(binary), quiet);
  }
  return openContent(file.name, await file.text());
}
async function openContent(name, content, quiet = false) {
  const extension = name.split(".").pop().toLowerCase();
  const source = { json: "json", lp: "lp", mps: "mps", nl: "nl", xlsx: "xlsx" }[extension] || "text";
  try {
    const { model } = await api.call("/api/convert", { content, source });
    // A model without a title is called like its file.
    const untitled = source === "text" && !/^\s*(#|\/\/)/.test(content);
    if (untitled || ["lp", "mps", "nl"].includes(source)) model.name = name.replace(/\.[^.]+$/, "");
    load(model);
    return true;
  } catch (error) { if (!quiet) toast(error.message); }
  return false;
}
// Entry points for the desktop window, which can run scripts here but not read values.
window.eiyaopt = { openContent, create: hooks.create, answer: value => { api.call("/api/desktop/answer", { value: value ?? null }); } };

function commands() {
  const model = Boolean(state.current);
  return [
    model && [t("solve"), () => { go("model"); solve(); }, "play", "mod+enter"],
    model && [t("saveFile"), saveFile, "save", "mod+S"],
    [t("newModel"), hooks.create, "plus", ""],
    [t("startAI"), () => withAI(hooks), "sparkle", ""],
    [t("startFile"), openFile, "open", "mod+O"],
    ...ROUTES.map((route, i) => [t(route), () => go(route), route, i < NAV.length ? `mod+${i + 1}` : ""]),
    model && [t("undo"), () => step(true), "undo", "mod+Z"],
    model && [t("redo"), () => step(false), "redo", "mod+shift+Z"],
    ...(model ? exportItems().map(([label, run, name]) => [`${t("exportAs")}: ${label}`, run, name, ""]) : []),
    [t("shortcuts"), shortcuts, "help", "mod+/"],
    ...works().map(x => [x.title, () => openEntry(x, hooks), x.kind, "", t("recent")]),
    ...examplesOf().map(x => [x.title, () => load(x.model), x.symbol, "", t("templates")]),
  ].filter(Boolean);
}

function palette() {
  const all = commands();
  let shown = all, index = 0;
  const list = h("ul", { class: "palette-list", role: "listbox", id: "palette-list", "aria-label": t("commands") });
  const input = h("input", { class: "palette-input", role: "combobox", "aria-expanded": "true", "aria-controls": "palette-list", "aria-label": t("commands"), placeholder: t("searchHint"), autocomplete: "off",
    oninput: () => {
      const words = input.value.normalize("NFKC").toLowerCase().split(/\s+/);
      shown = all.filter(([label, , , , group = ""]) => words.every(w => `${label} ${group}`.toLowerCase().includes(w)));
      index = 0; draw();
    },
    onkeydown: event => {
      const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
      if (step && shown.length) { event.preventDefault(); index = (index + step + shown.length) % shown.length; draw(); }
      if (event.key === "Enter" && !event.isComposing && shown[index]) { event.preventDefault(); pick(shown[index]); }
    } });
  const dialog = h("dialog", { "aria-label": t("commands") }, input, list);
  const pick = ([, run]) => { dialog.close(); run(); };
  function draw() {
    list.replaceChildren(...(shown.length ? shown.map((c, i) => h("li", { role: "option", id: `command-${i}`, "aria-selected": String(i === index), onclick: () => pick(c) },
      icon(c[2]), h("span", { class: "grow" }, c[0]), c[4] && h("span", { class: "caption" }, c[4]), c[3] && h("kbd", null, keys(c[3])))) : [h("li", { class: "secondary" }, t("noResults"))]));
    input.setAttribute("aria-activedescendant", `command-${index}`);
    list.children[index]?.scrollIntoView({ block: "nearest" });
  }
  dialog.addEventListener("close", () => dialog.remove());
  dialog.addEventListener("click", event => { if (event.target === dialog) dialog.close(); });
  document.body.append(dialog);
  dialog.showModal();
  draw();
}

function shortcuts() {
  sheet(t("shortcuts"), h("table", null, h("tbody", null, commands().filter(c => c[3]).concat([[t("commands"), null, null, "mod+K"]]).map(c =>
    h("tr", null, h("th", { scope: "row" }, c[0]), h("td", { class: "number" }, h("kbd", null, keys(c[3]))))))), { closeLabel: t("close") });
}

document.addEventListener("keydown", event => {
  if (!(mac ? event.metaKey : event.ctrlKey) || event.isComposing) return;
  const key = event.key.toLowerCase();
  const typing = /^(INPUT|TEXTAREA)$/.test(document.activeElement?.tagName) && document.activeElement.value !== document.activeElement.defaultValue;
  const modal = document.querySelector("dialog[open]");
  let run = null;
  if (key === "enter" && state.route === "model") run = () => solve();
  else if (key === "k") run = modal ? () => modal.close() : palette;
  else if (key === "o") run = openFile;
  else if (key === "s") run = state.current ? saveFile : () => {};
  else if (key === "/") run = shortcuts;
  else if (key === "z" && !typing && state.route === "model") run = () => step(!event.shiftKey);
  else if (/^[1-5]$/.test(key)) run = () => go(NAV[Number(key) - 1]);
  if (!run || (modal && key !== "k")) return;
  event.preventDefault();
  // Commit the field that is being edited before the command reads the model.
  const cell = document.activeElement?.dataset?.cell;
  if (key === "enter" || (key === "s" && cell)) document.activeElement.blur();
  run();
  if (key === "s" && cell) focusCell(cell);
});
document.addEventListener("refresh-result", refreshResult);
document.addEventListener("load-model", event => load(event.detail));
addEventListener("popstate", () => { state.route = ROUTES.includes(location.hash.slice(1)) ? location.hash.slice(1) : "home"; answerSoon(); render(); });

let depth = 0;
addEventListener("dragenter", event => { if (event.dataTransfer?.types.includes("Files")) { depth += 1; document.body.dataset.drop = t("dropHere"); document.body.classList.add("dropping"); } });
addEventListener("dragleave", () => { depth -= 1; if (depth <= 0) { depth = 0; document.body.classList.remove("dropping"); } });
addEventListener("dragover", event => event.preventDefault());
addEventListener("drop", event => {
  event.preventDefault();
  depth = 0;
  document.body.classList.remove("dropping");
  if (event.dataTransfer.files.length) receive([...event.dataTransfer.files]);
});

api.onTokenNeeded(() => new Promise(resolve => {
  if (document.getElementById("token")) return resolve(false);
  let ok = false;
  const input = h("input", { id: "token", type: "password", autocomplete: "off" });
  const submit = () => { api.setToken(input.value); ok = true; dialog.close(); };
  const dialog = sheet(t("tokenTitle"), h("form", { class: "field", onsubmit: event => { event.preventDefault(); submit(); } },
    h("label", { for: "token" }, t("tokenText")), input),
  { closeLabel: t("close"), actions: [button(t("signIn"), submit, { class: "primary" })], onclose: () => resolve(ok) });
  input.focus();
  return undefined;
}));

// Whoever wants it hears about a new version. Only the number of the latest one is asked for.
async function lookForUpdate() {
  const found = await api.call("/api/update").catch(() => null);
  if (found?.newer) toast(t("updateFound", found.latest), { label: t("download"), run: () => api.visit(found.url) });
}

async function start() {
  const shared = api.readFragment();
  if (api.isDesktop()) await openFileStore();
  applySettings();
  const wanted = location.hash.slice(1);
  state.route = ROUTES.includes(wanted) ? wanted : "home";
  if (!shared) answerSoon();
  render();
  if (shared) {
    try {
      const bytes = Uint8Array.from(atob(shared.replaceAll("-", "+").replaceAll("_", "/")), c => c.charCodeAt(0));
      await openContent("shared.json", new TextDecoder().decode(bytes));
    } catch (error) { toast(error.message); }
  }
  if (state.settings.updates) lookForUpdate();
  state.info = await api.call("/api/info").catch(error => { toast(error.message); return null; });
  if (state.route === "connect" || state.route === "settings") render();
}
start();
