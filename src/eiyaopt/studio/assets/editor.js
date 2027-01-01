// The model as a table, as formulas or as JSON. Each committed edit creates a new model.
import { button, h, iconButton, segmented, toast } from "./dom.js";
import { call } from "./api.js";
import { format, parseNumber, t } from "./i18n.js";
import { change, isCurved, isSmall, state } from "./store.js";

const clone = m => structuredClone(m);
const unique = (base, used) => {
  let i = 1;
  while (used.has(`${base}${i}`)) i += 1;
  return `${base}${i}`;
};
const rekey = (terms, from, to) =>
  Object.fromEntries(Object.entries(terms).map(([k, v]) => [k === from ? to : k, v]));

// Put the cursor into a cell, ready to type over what is there.
export function focusCell(key) {
  const cell = document.querySelector(`[data-cell="${key}"]`);
  cell?.focus();
  cell?.select?.();
  return cell;
}

// Enter and the arrows move through a table as in a spreadsheet. Leaving a cell can draw the
// whole table again, so the next cell is looked up afterwards, also for Tab.
function move(event) {
  const { target, key, shiftKey } = event;
  const at = target.dataset.cell;
  if (!at || event.isComposing || event.altKey || event.ctrlKey || event.metaKey) return;
  if (key === "Tab") {
    const places = () => [...document.getElementById("content").querySelectorAll("button:not(:disabled), input, select, textarea, summary, a[href]")];
    const step = shiftKey ? -1 : 1;
    const here = list => list.findIndex(x => x.dataset.cell === at);
    if (!places()[here(places()) + step]) return;
    event.preventDefault();
    target.blur();
    const list = places();
    const next = list[here(list) + step];
    next.focus();
    return;
  }
  const step = { Enter: shiftKey ? -1 : 1, ArrowDown: 1, ArrowUp: -1 }[key];
  if (!step || target.tagName === "SELECT") return;
  event.preventDefault();
  const [kind, row, column] = at.split(":");
  target.blur();
  if (!focusCell(`${kind}:${Number(row) + step}:${column}`)) focusCell(at);
}

export function editor({ refresh, refreshResult, changed }) {
  const m = state.current;
  const small = isSmall(m);
  const curved = isCurved(m);
  const view = state.view !== "table" ? state.view : curved ? "text" : small ? "table" : "large";
  const switcher = segmented(t("viewAs"), [!curved && ["table", t("table")], ["text", t("formula")], ["json", t("json")]].filter(Boolean),
    curved ? view : state.view, value => {
      const unfinished = state.sourceError && { view, source: state.source };
      const back = state.sourceError;
      state.view = value; state.source = null; state.sourceError = "";
      if (state.result) state.stale = JSON.stringify(state.result.model) !== JSON.stringify(state.current);
      refresh();
      if (unfinished) toast(t("brokenDropped"), { label: t("undo"), run: () => { Object.assign(state, unfinished, { sourceError: back, stale: Boolean(state.result) }); refresh(); } });
    });
  const body = view === "table" ? table(m, { refresh, changed })
    : view === "large" ? overview(m) : source(view, { refreshResult, changed });
  return h("section", { class: "card stack", "aria-label": t("model") },
    h("div", { class: "row spread row-wrap" }, h("h2", null, t("model")), switcher), body);
}

// A large model in a few lines: what kinds of decisions and limits there are, and how many.
function overview(m) {
  // Names such as drive[Depot,Bakery] tell what the keys are. “leave Bakery” then belongs to “leave …”.
  const keys = new Set(m.variables.flatMap(v => v.name.match(/\[(.+)\]$/)?.[1].split(/\s*,\s*/) ?? []));
  const family = name => name.match(/^(.+?)\[/)?.[1]
    ?? name.split(/(\s+|[:→,_·・])/).map(x => (keys.has(x) || /^\d+$/.test(x) ? "…" : x)).join("").replace(/\d+$/, "…");
  const count = (list, kindOf) => {
    const groups = new Map();
    for (const x of list) {
      const id = `${family(x.name) || "…"}\n${kindOf(x)}`;
      const g = groups.get(id) || { first: x.name, count: 0 };
      g.count += 1;
      groups.set(id, g);
    }
    return [...groups].map(([id, g]) => [...id.split("\n"), g]).sort((a, b) => b[2].count - a[2].count);
  };
  const MOST = 12;
  const list = (title, rows) => h("div", { class: "stack-tight" }, h("h3", null, title),
    h("div", { class: "scroller" }, h("table", null, h("tbody", null, rows.slice(0, MOST).map(([name, kind, g]) => h("tr", null,
      h("th", { scope: "row", title: g.first }, g.count > 1 ? name : g.first), h("td", { class: "secondary" }, kind), h("td", { class: "number strong" }, format(g.count))))))),
    rows.length > MOST && h("p", { class: "footnote secondary" }, t("moreChanges", format(rows.length - MOST))));
  const signs = { "<=": "≤", ">=": "≥", "==": "=" };
  return h("div", { class: "stack" }, h("p", { class: "secondary" }, t("largeModel", format(m.variables.length), format(m.constraints.length))),
    h("p", null, h("span", { class: "strong" }, `${t("goal")}: `), t(m.sense === "max" ? "maximize" : "minimize")),
    list(t("decisions"), count(m.variables, v => t(v.kind))), list(t("limits"), count(m.constraints, c => signs[c.op])));
}

function commit(edit, { refresh, changed }, structural = false) {
  const next = clone(state.current);
  edit(next);
  change(next);
  if (structural) refresh();
  changed();
}

function mark(input, message) {
  input.setAttribute("aria-invalid", "true");
  input.title = message;
  toast(message);
}
function clear(input) {
  input.removeAttribute("aria-invalid");
  input.title = "";
}

function numberCell(label, value, apply, { empty = false, key }) {
  const input = h("input", {
    inputmode: "decimal", class: `number ${value === 0 ? "zero" : ""}`, "aria-label": label, autocomplete: "off",
    value: value === null || value === undefined ? "" : String(value),
    placeholder: empty ? t("none") : null, "data-cell": key,
    onfocus: () => input.select(),
    onchange: () => {
      const x = parseNumber(input.value);
      if (Number.isNaN(x) || (x === null && !empty)) return mark(input, t("badNumber"));
      clear(input);
      input.classList.toggle("zero", x === 0);
      input.value = x === null ? "" : String(x);
      const problem = apply(x);
      if (problem) mark(input, problem);
    },
  });
  return h("td", null, input);
}

function nameCell(label, value, used, apply, key) {
  const input = h("input", {
    value, "aria-label": label, maxlength: 256, autocomplete: "off", spellcheck: "false", "data-cell": key,
    onchange: () => {
      const name = input.value.trim();
      if (!name) return mark(input, t("needName"));
      if (name !== value && used.has(name)) return mark(input, t("duplicate", name));
      clear(input);
      if (name !== value) apply(name);
    },
  });
  return h("th", { scope: "row" }, input);
}

const MOST_TERMS = 12;
export function formula(m) {
  const node = h("p", { class: "formula" });
  const terms = [...Object.entries(m.objective).map(([k, c]) => [c, k]),
    ...(m.quadratic || []).map(q => [q.c, q.a === q.b ? `${q.a}²` : `${q.a} × ${q.b}`])].filter(([c]) => c);
  if (m.offset || !terms.length) terms.push([m.offset || 0, ""]);
  terms.slice(0, MOST_TERMS).forEach(([c, name], i) => {
    node.append(i ? (c < 0 ? " − " : " + ") : c < 0 ? "−" : "");
    if (Math.abs(c) !== 1 || !name) node.append(`${format(Math.abs(c), 6)} `);
    if (name) node.append(h("em", null, name));
  });
  if (terms.length > MOST_TERMS) node.append(" + … ", h("span", { class: "secondary" }, t("moreChanges", terms.length - MOST_TERMS)));
  return node;
}

function table(m, hooks) {
  const { refresh } = hooks;
  const names = new Set(m.variables.map(v => v.name));
  const rowNames = new Set(m.constraints.map(c => c.name));
  const preview = h("div", null, formula(m));
  const act = (edit, structural, then) => {
    commit(edit, hooks, structural);
    preview.replaceChildren(formula(state.current));
    if (then) focusCell(then);
  };
  const setTerm = (terms, name, value) => { if (value) terms[name] = value; else delete terms[name]; };

  const rename = (from, to) => act(n => {
    n.variables.find(v => v.name === from).name = to;
    n.objective = rekey(n.objective, from, to);
    n.constraints.forEach(c => { c.terms = rekey(c.terms, from, to); });
    (n.goals || []).forEach(g => { g.objective = rekey(g.objective, from, to); });
    (n.quadratic || []).forEach(q => { if (q.a === from) q.a = to; if (q.b === from) q.b = to; });
  }, true);
  const goals = m.goals || [];

  const boundary = (i, key) => x => {
    const v = state.current.variables[i];
    const next = { ...v, [key]: x };
    if (v.kind === "binary" && x !== 0 && x !== 1) return t("binaryBounds");
    if (next.lb !== null && next.ub !== null && next.lb > next.ub) return t("badBounds");
    act(n => { n.variables[i][key] = x; });
    return null;
  };

  const variables = h("table", { class: "sheet-table", onpaste: event => paste(event, hooks), onkeydown: move },
    h("caption", { class: "visually-hidden" }, t("decisions")),
    h("thead", null, h("tr", null, [t("name"), t("kind"), t("lower"), t("upper"), t("effect"), ...goals.map(g => t("effectOn", g.name))].map((x, i) =>
      h("th", { scope: "col", class: i > 1 ? "number" : "" }, x)), actions())),
    h("tbody", null, m.variables.map((v, i) => h("tr", null,
      nameCell(t("fieldOf", v.name, t("name")), v.name, names, to => rename(v.name, to), `v:${i}:0`),
      h("td", null, h("select", {
        "aria-label": t("fieldOf", v.name, t("kind")), value: v.kind, "data-cell": `v:${i}:1`,
        onchange: event => act(n => {
          const q = n.variables[i];
          if (event.target.value === "binary") { q.lb = 0; q.ub = 1; }
          else if (q.kind === "binary") q.ub = null;
          q.kind = event.target.value;
        }, true),
      }, ["continuous", "integer", "binary"].map(k => h("option", { value: k }, t(k))))),
      numberCell(t("fieldOf", v.name, t("lower")), v.lb, boundary(i, "lb"), { empty: true, key: `v:${i}:2` }),
      numberCell(t("fieldOf", v.name, t("upper")), v.ub, boundary(i, "ub"), { empty: true, key: `v:${i}:3` }),
      numberCell(t("fieldOf", v.name, t("effect")), m.objective[v.name] || 0,
        x => act(n => setTerm(n.objective, n.variables[i].name, x)), { key: `v:${i}:4` }),
      goals.map((g, j) => numberCell(t("coefficient", g.name, v.name), g.objective[v.name] || 0,
        x => act(n => setTerm(n.goals[j].objective, n.variables[i].name, x)), { key: `v:${i}:${5 + j}` })),
      h("td", null, iconButton("trash", t("remove", v.name), () => act(n => {
        n.variables.splice(i, 1);
        delete n.objective[v.name];
        n.constraints.forEach(c => delete c.terms[v.name]);
        (n.goals || []).forEach(g => delete g.objective[v.name]);
        n.quadratic = (n.quadratic || []).filter(q => q.a !== v.name && q.b !== v.name);
      }, true), { disabled: m.variables.length === 1 }))))));

  const limits = h("table", { class: "sheet-table", onpaste: event => paste(event, hooks), onkeydown: move },
    h("caption", { class: "visually-hidden" }, t("limits")),
    h("thead", null, h("tr", null, h("th", { scope: "col" }, t("name")),
      h("th", { scope: "col" }, t("relation")), h("th", { scope: "col", class: "number" }, t("limit")),
      m.variables.map(v => h("th", { scope: "col", class: "number" }, t("per", v.name))), actions())),
    h("tbody", null, m.constraints.map((c, i) => h("tr", null,
      nameCell(t("fieldOf", c.name, t("name")), c.name, rowNames,
        to => act(n => { n.constraints[i].name = to; }, true), `c:${i}:0`),
      h("td", null, h("select", {
        class: "relation", "aria-label": t("fieldOf", c.name, t("relation")), value: c.op, "data-cell": `c:${i}:1`,
        onchange: event => act(n => { n.constraints[i].op = event.target.value; }),
      }, [["<=", "≤"], [">=", "≥"], ["==", "="]].map(([k, x]) => h("option", { value: k }, x)))),
      numberCell(t("fieldOf", c.name, t("limit")), c.rhs,
        x => act(n => { n.constraints[i].rhs = x; }), { key: `c:${i}:2` }),
      m.variables.map((v, j) => numberCell(t("coefficient", c.name, v.name), c.terms[v.name] || 0,
        x => act(n => setTerm(n.constraints[i].terms, n.variables[j].name, x)), { key: `c:${i}:${j + 3}` })),
      h("td", null, iconButton("trash", t("remove", c.name),
        () => act(n => n.constraints.splice(i, 1), true)))))));

  return h("div", { class: "stack-loose" },
    h("div", { class: "stack-tight" },
      h("div", { class: "row spread row-wrap" }, h("h3", null, t("goal")),
        segmented(t("direction"), [["max", t("maximize")], ["min", t("minimize")]], m.sense,
          value => act(n => { n.sense = value; }, true))),
      preview,
      m.quadratic?.length ? h("div", { class: "notice" }, h("div", null, t("quadraticNote")),
        button(t("editFormula"), () => { state.view = "text"; refresh(); }, { class: "plain" })) : null,
      goals.map((g, i) => furtherGoal(g, i, goals, act)),
      h("div", { class: "row" }, button(t(goals.length ? "addGoal" : "addSecondGoal"), () => act(n => {
        n.goals = [...(n.goals || []), { name: unique(t("goalName"), new Set(goals.map(g => g.name))), sense: "min", objective: {}, offset: 0, within: 0.05 }];
      }, true), { icon: "plus", class: "plain" }))),
    group(t("decisions"), t("decisionsHint"), variables, button(t("addVariable"), () => act(n => {
      // Most tables hold one kind of decision, so a new row is like the one above it.
      const { kind } = n.variables.at(-1);
      n.variables.push({ name: unique(t("newItem"), names), kind, lb: 0, ub: kind === "binary" ? 1 : null });
    }, true, `v:${m.variables.length}:0`), { icon: "plus", class: "plain" })),
    group(t("limits"), t("limitsHint"), limits, button(t("addConstraint"), () => act(n => {
      n.constraints.push({ name: unique(t("newLimit"), rowNames), terms: {}, op: n.constraints.at(-1)?.op || "<=", rhs: 0 });
    }, true, `c:${m.constraints.length}:0`), { icon: "plus", class: "plain" })));
}

// Then, among the plans that are good enough so far: another direction, name and allowance.
function furtherGoal(g, i, goals, act) {
  const id = `goal-${i}`;
  const name = h("input", { value: g.name, "aria-label": t("name"), maxlength: 256, autocomplete: "off", onchange: () => {
    const next = name.value.trim();
    if (!next || goals.some((q, j) => j !== i && q.name === next)) return mark(name, t(next ? "duplicate" : "needName", next));
    return act(n => { n.goals[i].name = next; }, true);
  } });
  const allowance = h("input", { id, class: "number", inputmode: "decimal", value: String(+(100 * g.within).toPrecision(6)), autocomplete: "off", onchange: () => {
    const x = parseNumber(allowance.value);
    if (!(x >= 0 && x <= 100)) return mark(allowance, t("badNumber"));
    clear(allowance);
    return act(n => { n.goals[i].within = x / 100; });
  } });
  return h("div", { class: "further" }, h("span", { class: "strong" }, t("then")),
    h("select", { "aria-label": t("direction"), value: g.sense, onchange: event => act(n => { n.goals[i].sense = event.target.value; }) },
      [["min", t("minimize")], ["max", t("maximize")]].map(([k, x]) => h("option", { value: k }, x))), name,
    h("label", { for: id, class: "footnote secondary" }, t("mayGiveUp")), h("div", { class: "row" }, allowance, "%"),
    iconButton("trash", t("remove", g.name), () => act(n => n.goals.splice(i, 1), true)));
}

const actions = () => h("th", { scope: "col" }, h("span", { class: "visually-hidden" }, t("actions")));

const group = (title, hint, content, action) => h("div", { class: "stack-tight" },
  h("div", null, h("h3", null, title), h("p", { class: "footnote secondary" }, hint)),
  h("div", { class: "scroller" }, content), h("div", { class: "row" }, action));

// A block copied from Excel or Sheets fills the cells right and below the focused one.
function paste(event, hooks) {
  const text = event.clipboardData.getData("text/plain").replace(/\r/g, "").replace(/\n$/, "");
  if (!/[\t\n]/.test(text)) return;
  const [kind, row, column] = (event.target.dataset.cell || "").split(":");
  if (!kind) return;
  event.preventDefault();
  const cells = text.split("\n").map(line => line.split("\t"));
  const next = clone(state.current);
  const list = kind === "v" ? next.variables : next.constraints;
  for (const [i, line] of cells.entries()) {
    const at = Number(row) + i;
    while (list.length <= at) {
      const used = new Set(list.map(x => x.name));
      if (kind === "v") list.push({ name: unique(t("newItem"), used), kind: "continuous", lb: 0, ub: null });
      else list.push({ name: unique(t("newLimit"), used), terms: {}, op: "<=", rhs: 0 });
    }
    for (const [j, raw] of line.entries()) {
      const target = Number(column) + j;
      const item = list[at];
      if (target === 0) {
        const name = raw.trim();
        if (!name || list.some((x, k) => k !== at && x.name === name)) return toast(t("duplicate", name));
        if (kind === "v") {
          next.objective = rekey(next.objective, item.name, name);
          next.constraints.forEach(c => { c.terms = rekey(c.terms, item.name, name); });
          (next.goals || []).forEach(g => { g.objective = rekey(g.objective, item.name, name); });
          (next.quadratic || []).forEach(q => { if (q.a === item.name) q.a = name; if (q.b === item.name) q.b = name; });
        }
        item.name = name;
        continue;
      }
      if (kind === "v" && target === 1) continue;
      const relation = { "<=": "<=", "≤": "<=", ">=": ">=", "≥": ">=", "=": "==", "==": "==" }[raw.trim()];
      if (kind === "c" && relation) { item.op = relation; continue; }
      const x = parseNumber(raw);
      if (Number.isNaN(x)) return toast(t("badNumber"));
      if (kind === "v") {
        if (target === 2) item.lb = x;
        else if (target === 3) item.ub = x;
        else {
          const terms = target === 4 ? next.objective : next.goals?.[target - 5]?.objective;
          if (terms) { if (x) terms[item.name] = x; else delete terms[item.name]; }
        }
      } else if (target === 2) {
        item.rhs = x || 0;
      } else if (target - 3 < next.variables.length && target > 2) {
        const { name } = next.variables[target - 3];
        if (x) item.terms[name] = x; else delete item.terms[name];
      }
    }
  }
  change(next);
  toast(t("pasted"));
  hooks.refresh();
  hooks.changed();
}

let timer;
function source(form, hooks) {
  const area = h("textarea", {
    class: "source", spellcheck: "false", autocomplete: "off", autocapitalize: "off",
    "aria-label": t("sourceLabel"), "aria-describedby": "source-message", value: state.source ?? "",
    disabled: state.source === null,
    oninput: () => { state.source = area.value; clearTimeout(timer); timer = setTimeout(apply, 500); },
    onkeydown: event => {
      if (event.key !== "Tab" || event.shiftKey || form !== "json") return;
      event.preventDefault();
      area.setRangeText("  ", area.selectionStart, area.selectionEnd, "end");
    },
  });
  const message = h("div", { id: "source-message", "aria-live": "polite" });
  const show = error => {
    state.sourceError = error;
    area.toggleAttribute("aria-invalid", Boolean(error));
    if (error) area.setAttribute("aria-invalid", "true");
    const line = Number(error.match(/^Line (\d+)|^(\d+) 行目/)?.slice(1).find(Boolean));
    message.replaceChildren(error ? h("div", { class: "notice bad" }, h("div", null, error),
      line > 0 && button(t("goToLine", line), () => select(line), { class: "plain" })) : "");
    // The answer on the screen no longer belongs to what is written here.
    if (error && state.result && !state.stale) { state.stale = true; hooks.refreshResult(); }
  };
  const select = line => {
    const lines = area.value.split("\n");
    const from = lines.slice(0, line - 1).join("\n").length + (line > 1 ? 1 : 0);
    area.focus();
    area.setSelectionRange(from, from + (lines[line - 1] || "").length);
  };
  async function apply() {
    const content = area.value;
    try {
      const { model } = await call("/api/convert", { content, source: form });
      if (area.value !== content || !area.isConnected) return;
      show("");
      if (form === "text" && !/^\s*(#|\/\/)/.test(content)) model.name = state.current.name;
      const text = state.source;
      change(model);
      state.source = text; // keep the person's own formatting
      hooks.changed();
    } catch (error) {
      if (area.value === content) show(error.message);
    }
  }
  if (state.source === null) {
    call("/api/export", { model: state.current, target: form }).then(({ content }) => {
      state.source = content;
      area.value = content;
      area.disabled = false;
    }, error => show(error.message));
  } else if (state.sourceError) {
    show(state.sourceError);
  }
  return h("div", { class: "stack-tight" },
    form === "text" && h("p", { class: "footnote secondary" }, t("formulaHint")), area, message, form === "text" && phrases());
}

// What can be written, by example.
const PHRASES = [["max: 45 chair + 70 desk", "sayGoal"], ["wood: 2 chair + 5 desk <= 100", "sayLimit"], ["0 <= chair <= 40", "sayRange"],
  ["int chair, desk", "sayInt"], ["bin open", "sayBin"], ["desk <= 30 open", "sayIf"], ["bin a, b, c\none: a + b + c = 1", "sayOne"],
  ["max: 9 x - x^2", "sayCurve"], ["then min within 5%: hours = 3 chair + 2 desk", "sayThen"], ["# …", "sayNote"]];
const phrases = () => h("details", null, h("summary", { class: "footnote strong" }, t("phrases")),
  h("div", { class: "scroller" }, h("table", null, h("tbody", null, PHRASES.map(([text, key]) =>
    h("tr", null, h("th", { scope: "row", class: "secondary" }, t(key)), h("td", null, h("code", null, text))))))));
