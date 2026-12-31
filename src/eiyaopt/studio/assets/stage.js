// The stage around the 3D scene: title, numbers, legend, replay and a full-window view.
// Everything it shows arrives from the solver. Replaying repeats the recorded messages.
import { h, iconButton } from "./dom.js";
import { Scene, supported } from "./scene.js";
import { seal } from "./brand.js";
import { format, t } from "./i18n.js";
import { persist, state } from "./store.js";

let power = null; // "fast", "slow" or "", found out when it matters for the first time
const PATIENCE = 900; // milliseconds a solve has to last before a picture is worth its start
const NAMES = { highs: "HiGHS", cpsat: "CP-SAT", scip: "SCIP", eiya: "Eiya", neighborhood: "Neighborhood", jump: "Jump", cuopt: "cuOpt", qqa: "QQA", "refined-start": "QQA", tabu: "QQA", annealing: "QQA", recombination: "QQA" };
let scene = null, parts = null, film = [], model = null, began = 0, timers = [], tally = {}, dialog = null;

export const wanted = () => {
  power ??= supported();
  return state.settings.picture === "3d" ? Boolean(power) : state.settings.picture === "auto" && power === "fast";
};
export const due = () => model !== null && performance.now() - began > PATIENCE;
export const filmed = () => film.some(x => x.kind === "view" && (x.data.nodes?.length > 2 || x.data.x)) || film.filter(x => x.kind === "progress").length > 2;

function build() {
  const canvas = h("canvas", { tabindex: 0, role: "img" });
  parts = {
    canvas, title: h("p", { class: "stage-title" }), text: h("p", { class: "stage-text" }),
    value: h("p", { class: "stage-value" }), gap: h("p", { class: "stage-text" }), seal: h("div", { class: "stage-seal" }),
    legend: h("ul", { class: "stage-legend" }), numbers: h("p", { class: "stage-numbers" }),
    replay: iconButton("redo", t("replay"), () => replay()), wide: iconButton("expand", t("expand"), () => expand()),
  };
  parts.box = h("div", { class: "stage" }, canvas,
    h("div", { class: "stage-head" }, h("div", { class: "grow" }, parts.title, parts.value, parts.gap), parts.seal,
      h("div", { class: "stage-tools" }, parts.replay, parts.wide,
        iconButton("chart", t("asChart"), () => { state.settings.picture = "chart"; persist(); dialog?.close(); document.dispatchEvent(new CustomEvent("refresh-result")); }))),
    h("div", { class: "stage-foot" }, parts.text, parts.legend, parts.numbers));
  scene = new Scene(canvas, () => {
    if (state.settings.picture === "3d") return false; // the person asked for it
    power = "";
    dialog?.close();
    document.dispatchEvent(new CustomEvent("refresh-result"));
    return true;
  });
  if (model) { clear(); film.forEach(play); }
}

export function element() {
  if (!parts) build();
  if (!dialog) queueMicrotask(() => { if (parts.box.isConnected) scene.wake(); });
  return parts.box;
}

export function begin(next) {
  timers.forEach(clearTimeout);
  timers = [];
  film = [];
  model = next;
  began = performance.now();
  if (parts) clear();
}

function clear() {
  tally = {};
  scene.reset(model, model.sense === "min" ? 1 : -1);
  parts.value.textContent = "";
  parts.gap.textContent = "";
  parts.numbers.textContent = "";
  parts.seal.replaceChildren();
  parts.replay.hidden = true;
  describe();
}

export function record(kind, data) {
  if (!model) return;
  if (film.length < 6000) film.push({ at: performance.now() - began, kind, data });
  if (parts) play({ kind, data });
}

function play({ kind, data }) {
  if (kind === "progress") {
    scene.progress(data);
    if (data.objective !== null) parts.value.textContent = format(data.objective);
    parts.gap.textContent = data.gap === null ? "" : `${t("gap")} ${format(100 * data.gap, 2)}%`;
    if (data.source !== tally.last && data.objective !== null) tally.last = data.source;
    if (data.objective !== null && data.objective !== tally.value) {
      tally.value = data.objective;
      const name = NAMES[data.source] || data.source;
      tally.members = { ...tally.members, [name]: (tally.members?.[name] || 0) + 1 };
    }
  } else if (kind === "view") {
    scene.view(data);
    tally.view = data;
  } else {
    scene.finish(data.status);
    if (Number.isFinite(data.objective)) parts.value.textContent = format(data.objective);
    parts.gap.textContent = "";
    parts.replay.hidden = !filmed();
    if (data.status === "optimal") parts.seal.replaceChildren(seal(t("proven"), "fresh"));
  }
  describe();
}

const key = (color, text) => h("li", null, h("i", { class: `stage-key ${color}` }), text);
let described = "";
function describe() {
  const { kind } = scene;
  const view = tally.view || {};
  if (described !== kind + document.documentElement.lang) {
    described = kind + document.documentElement.lang;
    const [title, text] = { tree: ["sceneTree", "sceneTreeText"], population: ["scenePopulation", "scenePopulationText"], race: ["sceneRace", "sceneRaceText"] }[kind];
    parts.title.textContent = t(title);
    parts.text.textContent = t(text);
    parts.canvas.setAttribute("aria-label", `${t(title)}. ${t(text)} ${t("sceneHelp")}`);
    parts.legend.replaceChildren(...(kind === "population"
      ? [key("limit", "1"), key("light", t("undecided")), key("plan", "0"), key("open", t("replicas"))]
      : [key("plan", t("bestSoFar")), key("limit", t("bound")), ...(kind === "tree" ? [key("open", t("openBranch")), key("dim", t("cutOff"))] : [])]));
  }
  const members = Object.entries(tally.members || {}).map(([k, n]) => `${k} ${n}`).join(" · ");
  const counts = kind === "tree" ? [[t("nodes"), view.total], [t("openBranches"), view.open], [t("cuts"), view.cuts]]
    : kind === "population" && view.replicas ? [[t("variables"), view.x.length], [t("replicas"), view.replicas.length]] : [];
  parts.numbers.textContent = [...counts.filter(([, n]) => n).map(([k, n]) => `${k} ${format(n)}`), members].filter(Boolean).join("   ");
}

// Repeat the film in at most twelve seconds.
export function replay() {
  if (!film.length) return;
  timers.forEach(clearTimeout);
  clear();
  parts.replay.hidden = true;
  const length = film.at(-1).at || 1, speed = length > 12000 ? length / 12000 : Math.min(1, length / 3000);
  timers = film.map(x => setTimeout(() => play(x), x.at / speed));
}

function expand() {
  if (dialog) { dialog.close(); return; }
  const mark = document.createComment("stage");
  parts.box.replaceWith(mark);
  dialog = h("dialog", { class: "theater", "aria-label": parts.title.textContent }, parts.box);
  dialog.addEventListener("close", () => {
    // The card may have been drawn again in the meantime. Then it already asked for the stage.
    if (mark.isConnected) mark.replaceWith(parts.box);
    dialog.remove();
    dialog = null;
    document.dispatchEvent(new CustomEvent("refresh-result"));
    scene.wake();
  });
  document.body.append(dialog);
  dialog.showModal();
  scene.wake();
}
export const inTheater = () => dialog !== null;
export const current = () => scene; // for the browser test
