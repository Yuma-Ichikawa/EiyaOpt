import { button, chip, h, icon, iconButton, segmented, sheet, toast } from "./dom.js";
import { call } from "./api.js";
import { hasRegion, progressChart, regionChart } from "./charts.js";
import { hasSurface, isGround, landscape } from "./surface.js";
import { format, said, t } from "./i18n.js";
import { change, isCurved, isSmall, persist, state } from "./store.js";
import { countTo, gauge, seal } from "./brand.js";
import * as stage from "./stage.js";
import { grids, matrix } from "./grid.js";
import { pictureOf } from "./pictures.js";
import { pin, pinned, questions, whyNot } from "./questions.js";

const TONES = {
  optimal: ["good", "check"], feasible: ["warn", "info"], infeasible: ["bad", "warning"],
  unbounded: ["bad", "warning"], infeasible_or_unbounded: ["bad", "warning"],
  limit: ["warn", "warning"], error: ["bad", "error"],
};
const large = (x, className = "") => {
  const brief = value => format(value, Math.abs(x) >= 1000 ? 2 : 4); // the sentence below has all digits
  return countTo(h("p", { class: `hero-value ${brief(x).length > 11 ? "long" : brief(x).length > 7 ? "wide" : ""} ${className}` }), x, brief);
};
// Stamp a proof once, not on every repaint of the same result.
let stamped = null;
function certainty(r) {
  if (r.status === "optimal") {
    const fresh = stamped !== r;
    stamped = r;
    return seal(t("proven"), fresh ? "fresh" : "");
  }
  return r.gap != null && r.gap < 1 ? gauge(1 - r.gap, t("certain", format(100 * r.gap, 2))) : null;
}
export const statusName = s => t(s === "limit" ? "limitStatus" : s);
export const statusChip = s => chip(TONES[s][0], statusName(s), TONES[s][1]);

export function results(hooks) {
  const { run, result } = state;
  const card = h("section", { class: "card stack", "aria-label": t("result"), "aria-busy": String(Boolean(run)) });
  if (run) card.append(running(hooks));
  else if (!result && state.soon) card.append(h("div", { class: "row spread" }, h("h2", null, t("result")), h("span", { class: "chip" }, icon("busy", "busy"), t("solving"))));
  else if (!result) card.append(h("h2", null, t("result")), h("div", { class: "empty" }, icon("play"),
    h("p", { class: "strong" }, t("noResult")), h("p", { class: "footnote" }, t("noResultText")),
    button(t("solve"), hooks.solve, { class: "primary" })));
  else card.append(...finished(result, hooks));
  return card;
}

function running(hooks) {
  const last = state.run.trace.at(-1);
  // Draw up to this moment, so a flat line shows that the search is still going.
  const now = (performance.now() - state.run.started) / 1000;
  const trace = last && now > last.t ? [...state.run.trace, { ...last, t: +now.toFixed(2) }] : state.run.trace;
  return h("div", { class: "stack" },
    h("div", { class: "row spread" }, h("h2", null, t("result")),
      h("span", { class: "chip" }, icon("busy", "busy"), t("solving"))),
    h("div", { class: "verdict" }, large(last?.objective ?? null), last?.gap != null && last.gap < 1 && gauge(1 - last.gap, t("certain", format(100 * last.gap, 2)))),
    h("p", { class: "secondary footnote" }, last?.gap != null ? `${t("gap")} ${format(100 * last.gap, 2)}%` : t("bestSoFar")),
    picture(() => trace.length > 1 && progressChart(trace)),
    h("div", { class: "row row-wrap" }, button(t("stop"), hooks.stop, { icon: "stop" }),
      now > 5 && hooks.canNotify() && button(t("notifyMe"), hooks.notify, { icon: "bell" }),
      h("span", { class: "footnote secondary" }, t("stopHint"))));
}

// The same search as a 3D scene or as a chart, with a button to change over.
function picture(chart) {
  if (stage.wanted()) return stage.due() && stage.element();
  const plain = chart();
  return plain && h("div", { class: "stack-tight" }, plain, h("div", { class: "row" }, button(t("as3d"), () => {
    state.settings.picture = "3d"; persist(); document.dispatchEvent(new CustomEvent("refresh-result"));
  }, { icon: "sparkle" })));
}

function finished(r, hooks) {
  const story = r.explanation;
  const model = r.model;
  // What a picture shows needs no words. The names of its lines would only hide the rest.
  const drawing = !state.stale && pictureOf(r.picture);
  const points = drawing ? story.points.filter(p => !["drivers", "bottleneck"].includes(p.kind)) : story.points;
  const head = [
    h("div", { class: "row spread" }, h("h2", null, t("result")), !state.stale && statusChip(r.status)),
    state.stale && h("div", { class: "notice warn" }, h("div", null, t(state.sourceError ? "brokenSource" : "stale")),
      !state.sourceError && button(t("solve"), hooks.solve, { class: "plain" })),
    Number.isFinite(r.objective) && h("div", { class: "verdict" }, large(r.objective, state.stale ? "stale" : ""), !state.stale && certainty(r)),
    // Two decisions: the ground itself says more than the tree that searched it.
    isGround(model) && r.values && !state.stale && stage.wanted() ? landscape(model, r)
      : state.watched && !state.stale && stage.wanted() && stage.element(),
    h("p", { class: state.stale ? "secondary" : "strong" }, story.headline),
    drawing,
    points.length && !state.stale ? h("ul", { class: "points" }, points.map(p =>
      h("li", null, icon("info"), h("span", null, p.text)))) : null,
    r.advice?.length > 0 && !state.stale && h("ul", { class: "points", "aria-label": t("advice") }, r.advice.map(a =>
      h("li", { class: a.serious ? "strong" : "" }, icon(a.serious ? "warning" : "help"), h("span", null, a.text)))),
    r.status === "infeasible" && relaxation(model, hooks),
  ];
  const has = Object.keys(r.values).length > 0;
  if (!has) return [...head, r.status === "error" ? details(r) : null].filter(Boolean);
  const tabs = [["answer", t("answer")], ["conditions", t("conditions")], ["graph", t("graph")], ["details", t("details")]];
  const body = { answer: () => answer(r, model, hooks), conditions: () => conditions(r), graph: () => graph(r, model), details: () => details(r) };
  return [...head,
    h("div", { class: "row row-wrap" },
      button(t("usePlan"), () => { pin(r, model); hooks.refreshResult(); }, { icon: "pin", disabled: state.stale }),
      button(t("saveScenario"), () => keep(r, model, hooks), { icon: "camera" }),
      iconButton("share", t("exportMenu"), event => hooks.exportMenu(event.currentTarget), { class: "compact-hide" })),
    !state.stale && pinned(r, model, hooks),
    segmented(t("resultView"), tabs, state.tab, value => { state.tab = value; hooks.refreshResult(); }),
    body[state.tab](),
    whatIf(r, model, hooks),
    !state.stale && questions(r, model, hooks),
  ].filter(Boolean);
}

const signed = x => `${x > 0 ? "+" : ""}${format(x)}`;

// Sliders for the limits that shape the result. They solve a copy, never the model itself.
function whatIf(r, model, hooks) {
  const tight = r.constraints.filter(q => q.binding && q.op !== "==" && q.rhs !== 0).slice(0, 3);
  if (!tight.length || state.stale || !isSmall(model)) return null;
  const out = h("output", { class: "strong", "aria-live": "polite" }, t("same"));
  const use = button(t("useThis"), () => {
    const next = structuredClone(state.current);
    for (const [name, x] of moved) next.constraints.find(c => c.name === name).rhs = x;
    change(next); hooks.refresh(); hooks.solve();
  }, { disabled: true });
  const moved = new Map();
  let ticket = 0, busy = false, again = false;
  async function run() {
    if (busy) { again = true; return; }
    busy = true;
    const mine = ++ticket;
    const next = structuredClone(model);
    for (const [name, x] of moved) next.constraints.find(c => c.name === name).rhs = x;
    try {
      const q = await call("/api/solve", { model: next, time_limit: 5 });
      if (mine === ticket) {
        out.replaceChildren(Number.isFinite(q.objective)
          ? Math.abs(q.objective - r.objective) < 1e-9 ? t("same") : t("change", format(q.objective), signed(q.objective - r.objective))
          : statusName(q.status));
      }
    } catch (error) { toast(error.message); }
    busy = false;
    if (again) { again = false; run(); }
  }
  const rows = tight.map(q => {
    const [low, high] = [0.5 * q.rhs, 1.5 * q.rhs].sort((a, b) => a - b);
    const whole = Number.isInteger(q.rhs) && Math.abs(q.rhs) >= 10;
    const label = h("output", { class: "number strong" }, format(q.rhs));
    const slider = h("input", {
      type: "range", min: low, max: high, step: whole ? Math.max(1, Math.round((high - low) / 100)) : (high - low) / 100, value: q.rhs,
      "aria-label": t("limitOf", q.name),
      oninput: () => {
        const x = whole ? Math.round(slider.valueAsNumber) : +slider.valueAsNumber.toPrecision(6);
        label.textContent = format(x);
        slider.setAttribute("aria-valuetext", format(x));
        if (x === q.rhs) moved.delete(q.name); else moved.set(q.name, x);
        use.disabled = !moved.size;
        run();
      },
    });
    return h("div", { class: "slider" }, h("span", null, q.name), slider, label);
  });
  return h("details", { class: "what-if", open: Boolean(state.whatIf), ontoggle: event => { state.whatIf = event.currentTarget.open; } },
    h("summary", { class: "strong" }, t("whatIf")),
    h("div", { class: "stack-tight" }, h("p", { class: "footnote secondary" }, t("whatIfText")), rows,
      h("div", { class: "row spread" }, h("span", { class: "row" }, t("value"), out), use)));
}

function answer(r, m, hooks) {
  const names = Object.keys(r.values);
  const { found, rest } = grids(names, r.values);
  const ask = name => whyNot(name, r, m, hooks);
  if (r.picture && !state.stale) return list(names, r, m, ask);
  if (!found.length || state.asList) {
    return h("div", { class: "stack-tight" }, found.length > 0 && listing(true), list(names, r, m, ask));
  }
  return h("div", { class: "stack" }, listing(false), found.map(g => h("div", { class: "stack-tight" },
    g.title && found.length > 1 && h("h3", null, g.title), matrix(g.cells, { ask }))),
  rest.length > 0 && list(rest, r, m, ask));
}

const listing = asList => h("div", { class: "row" }, button(t(asList ? "asGrid" : "asList"), () => {
  state.asList = !asList;
  document.dispatchEvent(new CustomEvent("refresh-result"));
}, { icon: asList ? "table" : "model", class: "plain" }));

function list(names, r, m, ask) {
  const entries = names.map(k => [k, r.values[k]]);
  const zeros = entries.filter(([, x]) => Math.abs(x) < 1e-9).length;
  const shown = entries.filter(([, x]) => state.showZero || zeros === entries.length || Math.abs(x) >= 1e-9);
  const kinds = new Map(m.variables.map(v => [v.name, v.kind]));
  const largest = Math.max(1e-12, ...shown.filter(([k]) => kinds.get(k) !== "binary").map(([, x]) => Math.abs(x)));
  const counted = shown.some(([k]) => kinds.get(k) !== "binary"); // a bar says nothing about yes or no
  const straight = !isCurved(m) && !m.quadratic?.length; // only then every decision has a share
  return h("div", { class: "stack-tight" },
    h("div", { class: `scroller ${r.picture ? "short" : ""}` }, h("table", null,
      h("thead", null, h("tr", null, h("th", { scope: "col" }, t("name")), h("th", { scope: "col", class: "number" }, t("value")),
        counted && h("th", { scope: "col" }, h("span", { class: "visually-hidden" }, t("graph"))),
        straight && h("th", { scope: "col", class: "number" }, t("contribution")))),
      h("tbody", null, shown.slice(0, 300).map(([k, x]) => h("tr", null,
        h("th", { scope: "row" }, h("button", { type: "button", class: "why", title: t("whyTitle", k), onclick: () => ask(k) }, k)),
        h("td", { class: "number strong" }, kinds.get(k) === "binary" ? yesNo(x) : format(x)),
        counted && h("td", null, kinds.get(k) !== "binary" && meter(Math.abs(x) / largest)),
        straight && h("td", { class: "number secondary" }, format((m.objective[k] || 0) * x)))))) ),
    shown.length > 300 && h("p", { class: "footnote secondary" }, t("andMore", shown.length - 300)),
    h("div", { class: "row spread row-wrap footnote" }, zeros > 0 && zeros < entries.length && h("label", { class: "row" }, h("input", {
      type: "checkbox", checked: Boolean(state.showZero),
      onchange: event => { state.showZero = event.target.checked; document.dispatchEvent(new CustomEvent("refresh-result")); },
    }), t("showZero")), h("span", { class: "secondary" }, t("whyHint"))));
}

const yesNo = x => h("span", { class: "row yes-no", title: format(x) }, x > 0.5 ? [icon("check"), t("yes")] : t("notDone"));

function meter(share) {
  const bar = h("i");
  bar.style.width = `${100 * Math.max(0, Math.min(1, share))}%`;
  return h("div", { class: "meter", "aria-hidden": "true" }, bar);
}

function conditions(r) {
  const rows = [...r.constraints].sort((a, b) => Number(b.binding) - Number(a.binding));
  const op = { "<=": "≤", ">=": "≥", "==": "=" };
  return h("div", { class: "stack-tight" }, h("div", { class: "scroller" }, h("table", null,
    h("thead", null, h("tr", null, h("th", { scope: "col" }, t("name")), h("th", { scope: "col", class: "number" }, t("used")),
      h("th", { scope: "col", class: "number" }, t("limit")), h("th", { scope: "col" }, t("usage")), h("th", { scope: "col", class: "number" }, t("room")))),
    h("tbody", null, rows.slice(0, 300).map(q => h("tr", null, h("th", { scope: "row" }, q.name),
      h("td", { class: "number" }, format(q.activity)), h("td", { class: "number" }, `${op[q.op]} ${format(q.rhs)}`),
      h("td", null, q.usage === null ? "—" : h("div", { title: `${format(100 * q.usage, 1)}%` }, meter(q.usage))),
      h("td", { class: "number" }, q.binding ? chip("warn", t("tight")) : format(q.slack))))))),
  rows.length > 300 && h("p", { class: "footnote secondary" }, t("andMore", rows.length - 300)));
}

function graph(r, m) {
  const parts = [];
  if (hasRegion(m)) parts.push(h("h3", null, t("region")), regionChart(m, r));
  if (hasSurface(m) && !state.stale && !isGround(m)) parts.push(landscape(m, r));
  const chart = r.details.trace?.length > 1 && progressChart(r.details.trace);
  if ((!state.watched || isGround(m)) && !state.stale && stage.wanted() && stage.filmed()) parts.push(stage.element());
  if (chart) parts.push(h("h3", null, t("progress")), chart);
  return parts.length ? h("div", { class: "stack" }, parts) : h("p", { class: "secondary footnote" }, t("noGraph"));
}

function details(r) {
  const members = r.details.members;
  const rows = [
    [t("engine"), r.details.method ? `${r.engine} (${r.details.method})` : r.engine],
    [t("elapsed"), `${format(r.elapsed, 3)} ${t("seconds")}`],
    [t("bound"), format(r.bound)],
    [t("gap"), r.gap === null ? "—" : `${format(100 * r.gap, 4)}%`],
    r.details.verified && [t("verified"), t("passed")],
    r.details.nodes > 0 && [t("nodes"), format(r.details.nodes)],
    members && [t("members"), Object.entries(members).map(([k, n]) => (n > 1 ? `${k} × ${n}` : k)).join(", ")],
    r.message && [t("result"), said(r.message)],
  ].filter(Boolean);
  return h("div", { class: "scroller" }, h("table", null, h("tbody", null, rows.map(([k, v]) =>
    h("tr", null, h("th", { scope: "row", class: "secondary" }, k), h("td", { class: "number" }, v))))));
}

function relaxation(model, hooks) {
  const box = h("div", { class: "stack-tight" });
  const ask = button(t("suggest"), async () => {
    ask.disabled = true;
    try {
      const { possible, changes } = await call("/api/relax", { model });
      if (!possible || !changes.length) return box.replaceChildren(h("p", { class: "footnote" }, t("noSuggestion")));
      const apply = list => {
        const next = structuredClone(state.current);
        for (const c of list) {
          const row = next.constraints.find(x => x.name === c.constraint);
          if (row) row.rhs = c.to;
        }
        change(next);
        hooks.refresh();
        hooks.solve();
      };
      box.replaceChildren(h("h3", null, t("suggestTitle")),
        h("ul", { class: "points" }, changes.map(c => h("li", null, icon("check"),
          h("span", null, t("changeFromTo", c.constraint, format(c.from), format(c.to)))))),
        h("p", { class: "footnote secondary" }, t("suggestNote")),
        h("div", { class: "row" }, button(t("applyAll"), () => apply(changes), { class: "primary" })));
    } catch (error) {
      toast(error.message);
      ask.disabled = false;
    }
  }, { icon: "sparkle", class: "primary" });
  box.append(h("div", { class: "row" }, ask));
  return box;
}

export function keep(r, model, hooks) {
  const used = new Set(state.scenarios.map(x => x.name));
  let name = model.name;
  for (let i = 2; used.has(name); i += 1) name = `${model.name} ${i}`;
  state.scenarios = [...state.scenarios, {
    name, model, status: r.status, objective: r.objective, at: Date.now(),
    values: Object.fromEntries(Object.entries(r.values).filter(([, x]) => Math.abs(x) > 1e-9).slice(0, 200)),
  }].slice(-20);
  persist();
  toast(t("scenarioSaved", name), { label: t("view"), run: () => hooks.go("compare") });
}
