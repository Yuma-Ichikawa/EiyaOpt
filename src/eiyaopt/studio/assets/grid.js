// A plan as people read it: a grid for two keys such as people and days, bars for one.
import { h, icon } from "./dom.js";
import { format, t } from "./i18n.js";

export function bar(label, value, share, tone, text) {
  const fill = h("i", { class: tone });
  fill.style.width = `${100 * Math.max(0.004, Math.min(1, share))}%`;
  return h("div", { class: "bar" }, h("span", { class: "footnote" }, label), h("span", { class: "track", "aria-hidden": "true" }, fill), h("span", { class: "number strong" }, text));
}

const isOn = x => Math.abs(x ?? 0) > 1e-7;
const split = c => [c.keys[0], c.keys.slice(1).join(" · ")];
const YES = 1;

// cells: [{ keys, x, name }]. ask(name) opens the question why a cell is as it is.
export function matrix(cells, { columns, ask } = {}) {
  const used = cells.filter(c => isOn(c.x));
  const yes = used.every(c => c.x === YES);
  const largest = Math.max(...used.map(c => Math.abs(c.x)), 1e-9);
  const rows = [...new Set(cells.map(c => c.keys[0]))];
  const heads = columns || [...new Set(cells.map(c => split(c)[1]))];
  const at = new Map(cells.map(c => [split(c).join("\n"), c]));
  const inside = (c, on) => [on ? (yes ? icon("check") : format(c.x, 2)) : "",
    on && yes && h("span", { class: "visually-hidden" }, t("yes"))];
  return h("div", { class: "scroller" }, h("table", { class: "matrix" },
    h("thead", null, h("tr", null, h("td"), heads.map(c => h("th", { scope: "col" }, c)))),
    h("tbody", null, rows.map(row => h("tr", null, h("th", { scope: "row" }, row), heads.map(column => {
      const c = at.get(`${row}\n${column}`);
      const on = isOn(c?.x);
      const label = `${row}, ${column}: ${on ? format(c.x) : t("no")}`;
      const cell = h("td", { class: on ? "on" : "", title: on ? label : null },
        c && ask ? h("button", { type: "button", class: "cell", "aria-label": label, onclick: () => ask(c.name) }, inside(c, on)) : inside(c, on));
      if (on && !yes) cell.style.setProperty("--share", (0.25 + 0.75 * Math.abs(c.x) / largest).toFixed(3));
      return cell;
    }))))));
}

// The same grid as rows of text, for a spreadsheet.
export function sheetOf(cells) {
  const heads = [...new Set(cells.map(c => split(c)[1]))];
  const at = new Map(cells.map(c => [split(c).join("\n"), c.x]));
  return [["", ...heads], ...[...new Set(cells.map(c => c.keys[0]))].map(row => [row, ...heads.map(k => at.get(`${row}\n${k}`) ?? "")])];
}

// One group of decisions on the page of a plan. Zeros stay out of the way.
export function plan(g, values, numbers) {
  const cells = g.names.map((name, i) => ({ name, keys: g.keys[i], x: values[name] ?? 0 }));
  const used = cells.filter(c => isOn(c.x));
  const yes = g.kind === "binary" || used.every(c => c.x === YES);
  const card = (...body) => h("section", { class: "card stack" }, h("h2", null, g.name), body);
  if (!used.length) return card(h("p", { class: "secondary" }, t("nothingChosen")));
  const rows = new Set(cells.map(c => c.keys[0]));
  // Assistants loop over all columns of a table. The ones that hold numbers are no choice.
  const busy = new Set(used.map(c => split(c)[1]));
  const columns = [...new Set(cells.map(c => split(c)[1]))].filter(c => busy.has(c) || !numbers.has(c));
  if (cells[0].keys.length > 1 && rows.size <= 80 && columns.length <= 40) return card(matrix(cells, { columns }));
  if (yes) return card(h("ul", { class: "row row-wrap" }, used.slice(0, 200).map(c => h("li", { class: "chip picked" }, icon("check"), c.keys.join(" · ") || g.name))),
    used.length < cells.length && h("p", { class: "footnote secondary" }, t("notChosen", cells.length - used.length)));
  const largest = Math.max(...used.map(c => Math.abs(c.x)));
  const shown = [...used].sort((a, b) => Math.abs(b.x) - Math.abs(a.x)).slice(0, 40);
  return card(h("div", { class: "bars" }, shown.map(c => bar(c.keys.join(" · ") || g.name, c.x, Math.abs(c.x) / largest, "after", format(c.x, 2)))),
    used.length > shown.length && h("p", { class: "footnote secondary" }, t("andMore", used.length - shown.length)));
}

// Names such as x[Anna,Mon], Anna·Mon or ship_Tokyo_Osaka hold keys.
function keysOf(name) {
  const call = name.match(/^(.+?)\[(.+)\]$/);
  if (call) return [call[1], call[2].split(/\s*,\s*/)];
  const dots = name.split(/[・·]/);
  return dots.length > 1 ? ["", dots] : ["", name.split("_")];
}

// The groups of decisions that fill a grid of at least two by two, and the names left over.
export function grids(names, values) {
  const groups = new Map();
  const rest = [];
  for (const name of names) {
    const [base, keys] = keysOf(name);
    const id = `${base}\n${keys.length}`;
    if (keys.length < 2 || keys.length > 3) rest.push(name);
    else groups.set(id, [...(groups.get(id) || []), { name, keys, x: values[name] ?? 0 }]);
  }
  const found = [];
  for (const [id, cells] of groups) {
    const rows = new Set(cells.map(c => c.keys[0])).size;
    const columns = new Set(cells.map(c => split(c)[1])).size;
    const good = rows > 1 && columns > 1 && rows <= 80 && columns <= 40 && cells.length >= 0.6 * rows * columns;
    if (good) found.push({ title: id.split("\n")[0], cells }); else rest.push(...cells.map(c => c.name));
  }
  return { found, rest };
}
