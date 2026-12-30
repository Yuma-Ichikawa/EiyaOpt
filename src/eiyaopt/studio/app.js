"use strict";

const $ = id => document.getElementById(id);
const esc = value => String(value).replaceAll("&", "&amp;").replaceAll("<", "&lt;")
  .replaceAll(">", "&gt;").replaceAll('"', "&quot;").replaceAll("'", "&#39;");
const paths = {
  play: "M6 4L20 12L6 20Z",
  history: "M3 4v6h6M4 9a9 9 0 1 1 0 7M12 7v5l3 2",
  help: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M9 9a3 3 0 1 1 5 2.3c-1 .7-2 1-2 2.7M12 17h.01",
  info: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 11v5M12 7h.01",
  upload: "M12 16V3M6 9l6-6 6 6M3 15v4a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-4",
  download: "M12 3v13M6 10l6 6 6-6M3 15v4a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-4",
  settings: "M3 7h5m4 0h9M3 17h10m4 0h4M12 7a2 2 0 1 1-4 0 2 2 0 1 1 4 0M17 17a2 2 0 1 1-4 0 2 2 0 1 1 4 0",
  layers: "M12 3l10 5-10 5L2 8ZM2 12l10 5 10-5M2 16l10 5 10-5",
  down: "M6 9l6 6 6-6",
  edit: "M3 21l5-1L21 7l-4-4L4 16ZM14 6l4 4",
  cube: "M12 2l9 5v10l-9 5-9-5V7ZM3 7l9 5 9-5M12 12v10M8 4l9 5",
  chart: "M3 3v18h18M6 14l5-5 4 3 6-7M16 5h5v5",
  table: "M3 4h18v16H3ZM3 9h18M3 14h18M10 9v11",
  code: "M7 7l-5 5 5 5M17 7l5 5-5 5M14 4l-4 16",
  plus: "M5 12h14M12 5v14",
  x: "M6 6l12 12M6 18L18 6",
  clock: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 6v6l4 2"
};
function icon(name) {
  return `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true" fill="${name === "play" ? "currentColor" : "none"}" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[name]}"/></svg>`;
}
document.querySelectorAll("[data-icon]").forEach(el => { el.outerHTML = icon(el.dataset.icon); });
if (/Mac/.test(navigator.platform)) $("shortcut").textContent = "⌘ ↵";

const examples = [
  {
    name: "生産計画の最適化", sense: "max",
    variables: ["製品A", "製品B"].map(name => ({name, kind: "continuous", lb: 0})),
    objective: {製品A: 45, 製品B: 55},
    constraints: [
      {name: "原材料", terms: {製品A: 2, 製品B: 1}, op: "<=", rhs: 160},
      {name: "加工時間", terms: {製品A: 1, 製品B: 2}, op: "<=", rhs: 140},
      {name: "需要上限", terms: {製品A: 1}, op: "<=", rhs: 75}
    ]
  },
  {
    name: "積荷の選択", sense: "max",
    variables: ["カメラ", "テント", "寝袋", "ランタン", "食料"].map(name => ({name, kind: "binary"})),
    objective: {カメラ: 11, テント: 25, 寝袋: 20, ランタン: 9, 食料: 18},
    constraints: [
      {name: "重量", terms: {カメラ: 2, テント: 6, 寝袋: 4, ランタン: 2, 食料: 5}, op: "<=", rhs: 11}
    ]
  },
  {
    name: "人員の割り当て", sense: "min",
    variables: ["A朝", "A夜", "B朝", "B夜"].map(name => ({name, kind: "binary"})),
    objective: {A朝: 3, A夜: 6, B朝: 5, B夜: 4},
    constraints: [
      {name: "担当A", terms: {A朝: 1, A夜: 1}, op: "==", rhs: 1},
      {name: "担当B", terms: {B朝: 1, B夜: 1}, op: "==", rhs: 1},
      {name: "朝の人数", terms: {A朝: 1, B朝: 1}, op: "==", rhs: 1},
      {name: "夜の人数", terms: {A夜: 1, B夜: 1}, op: "==", rhs: 1}
    ]
  },
  {
    name: "新規モデル", sense: "max", variables: [{name: "x1", kind: "continuous", lb: 0}],
    objective: {x1: 1}, constraints: [{name: "c1", terms: {x1: 1}, op: "<=", rhs: 10}]
  }
];
const kinds = {continuous: "連続", integer: "整数", binary: "0 / 1"};
const symbols = {"<=": "≤", ">=": "≥", "==": "="};
const engines = {auto: "自動選択", highs: "HiGHS", knapsack: "Knapsack", assignment: "Assignment", interval: "Interval", balance: "Balance", parity: "Parity"};
const states = {
  optimal: ["最適解", "success"], feasible: ["実行可能解", "warning"],
  infeasible: ["実行不可能", "warning"], unbounded: ["非有界", "warning"],
  infeasible_or_unbounded: ["実行不可能または非有界", "warning"],
  limit: ["制限到達", "warning"], error: ["エラー", "failure"]
};
const pretty = obj => JSON.stringify(obj, null, 2);
const hasOwn = (obj, key) => Object.prototype.hasOwnProperty.call(obj, key);
const coeff = (terms, name) => hasOwn(terms, name) ? terms[name] : 0;
const fmt = n => n == null ? "—" : n !== 0 && (Math.abs(n) < 1e-5 || Math.abs(n) >= 1e10)
  ? n.toExponential(4) : n.toLocaleString("ja-JP", {maximumFractionDigits: 6});

let model = examples[0];
let settings = {engine: "auto", time_limit: 10, relative_gap: 0, seed: 0};
let token = "";
let jsonMode = false;
let result = null;
let selectedTab = "solution";
let busy = false;
let revision = 0;
let dirty = false;
let timer;
const historyList = [];

function notice(message) {
  clearTimeout(timer);
  $("notice").textContent = message;
  $("notice").hidden = false;
  timer = setTimeout(() => { $("notice").hidden = true; }, 3000);
}
function alertUser(message = "") {
  $("alert").textContent = message;
  $("alert").hidden = !message;
}
function attempt(action) {
  try {
    alertUser();
    return action();
  } catch (error) {
    alertUser(error.message);
    return null;
  }
}
function assert(test, message) {
  if (!test) throw new Error(message);
}
function parse(text) {
  // JSON.parse alone silently discards earlier duplicate keys, including coefficients.
  const obj = JSON.parse(text);
  const stack = [];
  for (const token of text.matchAll(/"(?:\\.|[^"\\])*"\s*:?|[{}]/g)) {
    if (token[0] === "{") stack.push(new Set());
    else if (token[0] === "}") stack.pop();
    else if (token[0].endsWith(":")) {
      const key = JSON.parse(token[0].slice(0, -1));
      assert(!stack[stack.length-1].has(key), `JSON キーが重複しています（${key}）`);
      stack[stack.length-1].add(key);
    }
  }
  return obj;
}
function validate(m) {
  const obj = a => a !== null && typeof a === "object" && !Array.isArray(a);
  const allowed = (a, keys) => obj(a) && Object.keys(a).every(k => keys.includes(k));
  const validName = a => typeof a === "string" && a.length && a.trim() === a && !/[\x00-\x1f]/.test(a);
  assert(allowed(m, ["name", "sense", "variables", "constraints", "objective", "offset"]), "モデルの項目を確認してください。");
  if (!hasOwn(m, "name")) m.name = "EiyaOpt";
  if (!hasOwn(m, "constraints")) m.constraints = [];
  assert(validName(m.name), "モデル名を入力してください。");
  assert(["max", "min"].includes(m.sense), "sense は max または min です。");
  assert(Array.isArray(m.variables) && m.variables.length, "変数を 1 つ以上指定してください。");
  assert(Array.isArray(m.constraints), "constraints には配列を指定してください。");
  assert(m.offset === undefined || Number.isFinite(m.offset), "定数項には数値を指定してください。");
  const vars = new Set();
  const rows = new Set();
  for (const v of m.variables) {
    assert(allowed(v, ["name", "kind", "lb", "ub"]) && validName(v.name), "変数の名前と項目を確認してください。");
    assert(!vars.has(v.name), `変数名が重複しています（${v.name}）`);
    vars.add(v.name);
    if (!hasOwn(v, "kind")) v.kind = "continuous";
    if (!hasOwn(v, "lb")) v.lb = 0;
    assert(typeof v.kind === "string" && hasOwn(kinds, v.kind), `${v.name} の種類を確認してください。`);
    if (v.kind === "binary") {
      v.ub ??= 1;
      assert([0, 1].includes(v.lb) && [0, 1].includes(v.ub), `${v.name} の上下限は 0 または 1 です。`);
    }
    assert([v.lb, v.ub].every(n => n == null || Number.isFinite(n)), `${v.name} の上下限には数値を指定してください。`);
    assert(v.lb == null || v.ub == null || v.lb <= v.ub, `${v.name} の下限が上限を超えています。`);
  }
  function checkTerms(terms, label) {
    assert(obj(terms), `${label} の係数を指定してください。`);
    for (const [key, value] of Object.entries(terms)) {
      assert(vars.has(key), `${label} に未定義の変数があります（${key}）`);
      assert(Number.isFinite(value), `${label} の係数には数値を指定してください。`);
    }
  }
  checkTerms(m.objective, "目的関数");
  for (const c of m.constraints) {
    assert(allowed(c, ["name", "terms", "op", "rhs"]) && validName(c.name), "制約の名前と項目を確認してください。");
    assert(!rows.has(c.name), `制約名が重複しています（${c.name}）`);
    rows.add(c.name);
    assert(typeof c.op === "string" && hasOwn(symbols, c.op) && Number.isFinite(c.rhs), `${c.name} の不等号と右辺を確認してください。`);
    checkTerms(c.terms, c.name);
  }
  return m;
}

function options(labels, value) {
  return Object.entries(labels).map(([key, label]) =>
    `<option value="${esc(key)}" ${key === value ? "selected" : ""}>${esc(label)}</option>`).join("");
}
function cell(name, value, label, attrs = "") {
  const type = name === "name" ? 'type="text" maxlength="256"' : 'type="number" step="any"';
  return `<input ${type} name="${name}" value="${esc(value ?? "")}" aria-label="${esc(label)}" ${attrs}>`;
}
function removeButton(name, disabled) {
  return `<button class="icon-only remove" aria-label="${esc(name)} を削除" title="削除" ${disabled ? "disabled" : ""}>${icon("x")}</button>`;
}
function table(head, body, id) {
  return `<div class="scroller"><table><thead><tr>${head.map(h => `<th scope="col">${h}</th>`).join("")}</tr></thead><tbody id="${id}">${body}</tbody></table></div>`;
}
const tooLarge = m => m.variables.length * (m.constraints.length + 5) + 4*m.constraints.length > 8000;
function header() {
  $("title").textContent = model.name;
  const type = model.variables.every(v => v.kind === "continuous") ? "線形計画" :
    model.variables.every(v => v.kind === "binary") ? "0-1 整数計画" : "混合整数計画";
  $("summary").textContent = `${type}  ·  ${model.variables.length} 変数  ·  ${model.constraints.length} 制約`;
  $("engine-info").innerHTML = `${icon("settings")} エンジン　${esc(engines[settings.engine])}　／　上限 ${fmt(settings.time_limit)} 秒`;
}
function renderEditor() {
  header();
  const large = tooLarge(model);
  jsonMode ||= large;
  $("table-view").disabled = large;
  $("table-view").title = large ? "大きなモデルは JSON 表示を使用します。" : "";
  $("json-view").setAttribute("aria-pressed", jsonMode);
  $("table-view").setAttribute("aria-pressed", !jsonMode);
  $("json-block").hidden = !jsonMode;
  $("editor").hidden = jsonMode;
  if (jsonMode) {
    $("source").value = pretty(model);
    return;
  }
  const rows = model.variables.map(v => `<tr>
    <td>${cell("name", v.name, `変数名 ${v.name}`, "required")}</td>
    <td><select name="kind" aria-label="${esc(v.name)} の種類">${options(kinds, v.kind)}</select></td>
    <td>${cell("lb", v.lb, `${v.name} の下限`, 'placeholder="−∞"')}</td>
    <td>${cell("ub", v.ub, `${v.name} の上限`, 'placeholder="∞"')}</td>
    <td class="ink">${cell("objective", coeff(model.objective, v.name), `${v.name} の目的係数`, "required")}</td>
    <td>${removeButton(v.name, model.variables.length === 1)}</td></tr>`).join("");
  const constraints = model.constraints.map(c => `<tr>
    <td>${cell("name", c.name, `制約名 ${c.name}`, "required")}</td>
    ${model.variables.map(v => `<td>${cell("coefficient", coeff(c.terms, v.name), `${c.name} の ${v.name} 係数`, "required")}</td>`).join("")}
    <td><select name="op" aria-label="${esc(c.name)} の比較">${options(symbols, c.op)}</select></td>
    <td class="ink">${cell("rhs", c.rhs, `${c.name} の右辺`, "required")}</td>
    <td>${removeButton(c.name)}</td></tr>`).join("");
  $("editor").innerHTML = `
    <h3>目的関数</h3>
    <div class="equation"><select id="sense" aria-label="目的関数の方向">${options({max:"最大化",min:"最小化"}, model.sense)}</select><div id="formula"></div></div>
    <div class="section-line"><h3>決定変数</h3><button id="add-var">${icon("plus")}変数を追加</button></div>
    ${table(["変数名", "種類", "下限", "上限", "目的係数", ""], rows, "variables")}
    <div class="section-line"><h3>制約条件</h3><button id="add-row">${icon("plus")}制約を追加</button></div>
    ${table(["制約名", ...model.variables.map(v => esc(v.name)), "関係", "右辺", ""], constraints, "constraints")}
    <p class="tips">${icon("info")}セルをクリックして編集できます。上限・下限の空欄は制限なしを表します。</p>`;
  updateFormula();
}
const rowsOf = id => Array.from($(id).rows);
function updateFormula() {
  const headers = $("constraints").closest("table").tHead.rows[0].cells;
  let html = "";
  function term(n, name) {
    if (!n) return;
    html += n < 0 ? " − " : html ? " + " : "";
    html += `${Math.abs(n)}${name ? ` <em>${esc(name)}</em>` : ""}`;
  }
  rowsOf("variables").forEach((row, i) => {
    const name = row.querySelector("[name=name]").value;
    headers[i+1].textContent = name;
    headers[i+1].className = "var";
    term(row.querySelector("[name=objective]").valueAsNumber, name);
  });
  term(model.offset);
  $("formula").innerHTML = html || "0";
}
function fromEditor() {
  if (jsonMode) return validate(parse($("source").value));
  const invalid = $("editor").querySelector(":invalid");
  assert(!invalid, `入力内容を確認してください（${invalid?.getAttribute("aria-label")}）`);
  const value = (row, key) => row.querySelector(`[name=${key}]`).value;
  const bound = (row, key) => value(row, key) === "" ? null : Number(value(row, key));
  const rows = rowsOf("variables");
  const variables = rows.map(r => ({name: value(r, "name"), kind: value(r, "kind"), lb: bound(r, "lb"), ub: bound(r, "ub")}));
  const terms = fn => Object.fromEntries(variables.map((v, i) => [v.name, fn(i)]).filter(([, n]) => n !== 0));
  return validate({
    name: model.name, sense: $("sense").value, variables, offset: model.offset ?? 0,
    objective: terms(i => Number(value(rows[i], "objective"))),
    constraints: rowsOf("constraints").map(r => {
      const cells = r.querySelectorAll("[name=coefficient]");
      return {name: value(r, "name"), terms: terms(i => cells[i].valueAsNumber), op: value(r, "op"), rhs: Number(value(r, "rhs"))};
    })
  });
}
function edit() {
  revision++;
  dirty = true;
  alertUser();
  if (result || $("status").textContent !== "未実行") idle();
}
$("source").oninput = edit;
$("editor").onkeydown = e => {
  if (e.key !== "Enter" || e.ctrlKey || e.metaKey || !e.target.matches("td input")) return;
  const cell = e.target.closest("td"), row = cell.parentElement;
  const next = e.shiftKey ? row.previousElementSibling : row.nextElementSibling;
  const input = next?.cells[cell.cellIndex].querySelector("input");
  if (input) {
    e.preventDefault();
    input.focus();
  }
};
$("editor").oninput = e => {
  if (e.target.name === "kind" && e.target.value === "binary") {
    e.target.closest("tr").querySelector("[name=lb]").value = "0";
    e.target.closest("tr").querySelector("[name=ub]").value = "1";
  }
  edit();
  updateFormula();
};
$("editor").onclick = e => {
  const button = e.target.closest("button");
  if (!button) return;
  attempt(() => {
    model = fromEditor();
    const adding = button.id.startsWith("add");
    const row = button.closest("tr");
    const isVar = adding ? button.id === "add-var" : row.parentElement.id === "variables";
    const list = isVar ? model.variables : model.constraints;
    if (adding) {
      let n = list.length + 1;
      const prefix = isVar ? "x" : "c";
      while (list.some(item => item.name === prefix + n)) n++;
      list.push(isVar ? {name: prefix+n, lb: 0, kind: "continuous"} : {name: prefix+n, terms: {}, op: "<=", rhs: 0});
    } else {
      const [item] = list.splice(row.sectionRowIndex, 1);
      if (isVar) {
        delete model.objective[item.name];
        for (const c of model.constraints) delete c.terms[item.name];
      }
    }
    edit();
    renderEditor();
    if (adding && !jsonMode) $(isVar ? "variables" : "constraints").lastElementChild.querySelector("input").focus();
  });
};
function switchTo(json) {
  attempt(() => {
    model = fromEditor();
    jsonMode = json;
    renderEditor();
  });
}
$("table-view").onclick = () => switchTo(false);
$("json-view").onclick = $("format").onclick = () => switchTo(true);

// Clip a convex polygon to the half-plane a*x+b*y <= c.
function clip(points, [a, b, c]) {
  const distance = ([x, y]) => a*x + b*y - c;
  const out = [];
  points.forEach((p, i) => {
    const q = points[(i + 1) % points.length];
    const u = distance(p), v = distance(q);
    if (u <= 0) out.push(p);
    if ((u <= 0) !== (v <= 0)) out.push(p.map((n, j) => n + (q[j] - n)*u/(u-v)));
  });
  return out;
}
function chart() {
  if (model.variables.length !== 2 || model.constraints.length > 50 ||
      model.variables.some(v => v.kind !== "continuous" || v.lb == null || v.lb < 0 || v.name.length > 7) ||
      model.constraints.some(c => c.op === "==")) return "";
  const [x, y] = model.variables;
  const lines = model.constraints.map(c => {
    const sign = c.op === "<=" ? 1 : -1;
    return [sign*coeff(c.terms, x.name), sign*coeff(c.terms, y.name), sign*c.rhs];
  });
  if (x.lb) lines.push([-1, 0, -x.lb]);
  if (y.lb) lines.push([0, -1, -y.lb]);
  if (x.ub != null) lines.push([1, 0, x.ub]);
  if (y.ub != null) lines.push([0, 1, y.ub]);
  const maxX = Math.min(...lines.map(([a,b,c]) => a > 0 && b >= 0 ? c/a : Infinity));
  const maxY = Math.min(...lines.map(([a,b,c]) => b > 0 && a >= 0 ? c/b : Infinity));
  if (![maxX, maxY].every(n => n >= .1 && n <= 10000)) return "";
  const polygon = lines.reduce(clip, [[0,0], [maxX,0], [maxX,maxY], [0,maxY]]);
  if (polygon.length < 3) return "";
  const ticks = max => {
    if (max <= 0) return 0;
    const magnitude = 10 ** Math.floor(Math.log10(max/4));
    const step = [1, 1.25, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10].find(n => n*magnitude >= max/4);
    return 4*step*magnitude;
  };
  const xmax = ticks(Math.max(...polygon.map(p => p[0]))), ymax = ticks(Math.max(...polygon.map(p => p[1])));
  if (!(xmax > 0 && ymax > 0)) return "";
  const X = n => 44 + n/xmax*438, Y = n => 216 - n/ymax*192;
  const xx = result.values[x.name], yy = result.values[y.name];
  const px = X(xx), py = Y(yy);
  const label = `(${fmt(xx)}, ${fmt(yy)})`, width = 17 + label.length*8;
  const tx = Math.min(px + 12, 510 - width), ty = py > 57 ? py-33 : py+14;
  const ruler = (a, b, c, attrs) => {
    if (b) return `<line x1="${X(0)}" y1="${Y(c/b)}" x2="${X(xmax)}" y2="${Y((c-a*xmax)/b)}" ${attrs}/>`;
    if (a) return `<line x1="${X(c/a)}" y1="${Y(0)}" x2="${X(c/a)}" y2="${Y(ymax)}" ${attrs}/>`;
    return "";
  };
  const obj = ruler(coeff(model.objective, x.name), coeff(model.objective, y.name), result.objective-(model.offset || 0),
    'stroke="#008c7f" stroke-width="2" stroke-dasharray="6 5"');
  const grid = [0,1,2,3,4].map(i => {
    const u = i*xmax/4, v = i*ymax/4;
    return `<path d="M${X(u)} 24V216 M44 ${Y(v)}H482" fill="none" stroke="#e6ebf4"/>
      <text x="${X(u)}" y="235" text-anchor="middle">${fmt(u)}</text>
      <text x="36" y="${Y(v)+4}" text-anchor="end">${fmt(v)}</text>`;
  }).join("");
  return `<svg class="chart" viewBox="0 0 530 261" role="img" aria-label="${esc(x.name)} と ${esc(y.name)} の実行可能領域と解 ${label}">
    <title>図の上を移動、またはタップすると、任意の点での目的関数値を確認できます。</title>
    <defs>
      <linearGradient id="area" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#7a76ff" stop-opacity=".34"/><stop offset="1" stop-color="#7b8dff" stop-opacity=".09"/></linearGradient>
      <clipPath id="plot"><rect x="44" y="24" width="438" height="192"/></clipPath>
    </defs>
    ${grid}
    <text class="axis" x="44" y="14">${esc(y.name)}</text>
    <text class="axis" x="482" y="254" text-anchor="end">${esc(x.name)}</text>
    <g clip-path="url(#plot)">
      ${lines.map(([a,b,c]) => ruler(a,b,c,'stroke="#adb5eb" stroke-width="1.3"')).join("")}
      <polygon points="${polygon.map(([u,v])=>`${X(u)},${Y(v)}`).join(" ")}" fill="url(#area)" stroke="#5959ef" stroke-width="2.5"/>
      <path d="M44 ${py}H${px}V216" fill="none" stroke="#6466cc" stroke-dasharray="3 4"/>
      ${obj}
    </g>
    <path d="M44 24V216H482" fill="none" stroke="#a8b3c6"/>
    <circle cx="${px}" cy="${py}" r="12" fill="#4949eb" opacity=".16"/>
    <circle cx="${px}" cy="${py}" r="6" fill="#4949eb" stroke="white" stroke-width="2"/>
    <rect x="${tx}" y="${ty}" width="${width}" height="26" rx="6" fill="#3637c3"/>
    <text class="tag" x="${tx+width/2}" y="${ty+18}" text-anchor="middle">${label}</text>
    <g id="probe" visibility="hidden">
      <circle r="5" fill="#172139" stroke="#fff" stroke-width="2"/>
      <g id="probe-box">
        <rect width="216" height="51" rx="7" fill="#172139" opacity=".95"/>
        <text class="tag" x="10" y="20" id="probe-position"></text>
        <text class="tag" x="10" y="40" id="probe-value"></text>
      </g>
    </g>
    <rect id="probe-zone" data-x="${xmax}" data-y="${ymax}" x="44" y="24" width="438" height="192" fill="transparent" style="cursor:crosshair"/>
  </svg>
  <div class="legend"><span><b></b>実行可能領域</span>${obj ? '<span><b class="line"></b>目的関数</span>' : ""}<span><b class="dot"></b>${states[result.status][0]}</span></div>`;
}
function enableProbe() {
  const zone = $("probe-zone");
  if (!zone) return;
  const [x, y] = model.variables;
  const calculate = (t, a, b) => a*coeff(t,x.name) + b*coeff(t,y.name);
  zone.onpointermove = zone.onpointerdown = e => {
    const pos = new DOMPoint(e.clientX, e.clientY).matrixTransform(zone.getScreenCTM().inverse());
    const u = Math.max(44, Math.min(482, pos.x)), v = Math.max(24, Math.min(216, pos.y));
    const a = Number(((u - 44)/438*zone.dataset.x).toPrecision(4));
    const b = Number(((216 - v)/192*zone.dataset.y).toPrecision(4));
    const valid = a >= x.lb && b >= y.lb && a <= (x.ub ?? Infinity) && b <= (y.ub ?? Infinity) &&
      model.constraints.every(c => {
        const lhs = calculate(c.terms, a, b);
        return c.op === "<=" ? lhs <= c.rhs : lhs >= c.rhs;
      });
    const value = calculate(model.objective, a, b) + (model.offset || 0);
    $("probe-position").textContent = `(${fmt(a)}, ${fmt(b)})　${valid ? "実行可能" : "制約外"}`;
    $("probe-value").textContent = `目的関数値　${fmt(+value.toPrecision(6))}`;
    $("probe").setAttribute("transform", `translate(${u}, ${v})`);
    $("probe-box").setAttribute("transform", `translate(${u > 270 ? -227 : 11}, ${v > 80 ? -60 : 11})`);
    $("probe").setAttribute("visibility", "visible");
  };
  zone.onpointerleave = e => {
    if (e.pointerType !== "touch") $("probe").setAttribute("visibility", "hidden");
  };
}
function solution() {
  const rows = model.variables.map(v => {
    const n = result.values[v.name];
    return `<tr class="${n === 0 ? "inactive" : ""}"><td>${esc(v.name)}</td><td><strong class="numeric">${fmt(n)}</strong></td><td>${fmt(n*coeff(model.objective,v.name))}</td></tr>`;
  });
  if (model.offset) rows.push(`<tr><td>定数項</td><td>—</td><td>${fmt(model.offset)}</td></tr>`);
  return chart() + table(["変数", "値", "目的関数への寄与"], rows.join(""), "solution-table");
}
function usage() {
  if (!model.constraints.length) return '<p class="muted">制約条件はありません。</p>';
  return model.constraints.map(c => {
    const lhs = Object.entries(c.terms).reduce((sum, [k, a]) => sum + a*result.values[k], 0);
    const slack = c.op === "<=" ? c.rhs-lhs : lhs-c.rhs;
    const percent = c.rhs > 0 && lhs >= 0 ? 100*lhs/c.rhs : null;
    const label = c.op === "<=" ? "余裕" : "右辺との差";
    return `<div class="resource">
      <div class="split"><strong>${esc(c.name)}</strong><span class="numeric">${fmt(lhs)} ${symbols[c.op]} ${fmt(c.rhs)}</span></div>
      ${percent == null ? "<br>" : `<div class="meter"><div style="width:${Math.min(percent,100)}%"></div></div>`}
      <div class="split muted"><span>${label}　${fmt(slack)}</span><span>${percent == null ? "" : `右辺比 ${fmt(+percent.toFixed(2))}%`}</span></div>
    </div>`;
  }).join("") + '<p class="tips">バーは左辺と右辺の比率を 100% まで表示します。左辺が負、または右辺が 0 以下のときは差のみを表示します。</p>';
}
function setStatus(text, css) {
  $("status").textContent = text;
  $("status").className = css;
}
function idle(message = "モデルや設定を変更したら、もう一度実行してください。", status = "未実行") {
  result = null;
  $("download-result").disabled = $("tabs").hidden = true;
  $("metrics").innerHTML = $("run-info").innerHTML = "";
  setStatus(status, status === "実行中" ? "busy" : "");
  $("output").innerHTML = `<div class="empty"><p>${esc(message)}</p></div>`;
}
function showResult() {
  setStatus(...states[result.status]);
  $("download-result").disabled = $("tabs").hidden = false;
  const gap = result.gap == null ? "—" : `${fmt(100*result.gap)} <small>%</small>`;
  const duration = result.elapsed < 1 ? `${fmt(+(result.elapsed*1000).toPrecision(3))} <small>ms</small>`
    : `${fmt(+result.elapsed.toPrecision(4))} <small>s</small>`;
  $("metrics").innerHTML = `<div class="stat">目的関数値<strong>${fmt(result.objective)}</strong></div>
    <div class="stat">相対ギャップ<strong>${gap}</strong></div><div class="stat">求解時間<strong>${duration}</strong></div>`;
  $("run-info").innerHTML = `${icon("chart")} ${esc(result.engine)}　／　${model.sense === "max" ? "上界" : "下界"} ${fmt(result.bound)}`;
  document.querySelectorAll("[data-tab]").forEach(b => b.setAttribute("aria-pressed", b.dataset.tab === selectedTab));
  if (selectedTab === "raw") $("output").innerHTML = `<pre>${esc(pretty(result))}</pre>`;
  else if (result.objective == null) {
    const note = {
      infeasible: "すべての制約を同時に満たす解がありません。制約の右辺と変数の上下限を確認してください。",
      unbounded: "目的関数を限りなく改善できます。変数の上下限や制約の向きを確認してください。",
      limit: "制限内に解を得られませんでした。時間制限を調整してください。",
      infeasible_or_unbounded: "実行不可能と非有界を区別できませんでした。"
    };
    $("output").innerHTML = `<div class="empty"><h3>${note[result.status] || "解が得られませんでした。"}</h3><p>${esc(result.message)}</p></div>`;
  } else {
    $("output").innerHTML = selectedTab === "solution" ? solution() : usage();
    enableProbe();
  }
}
$("tabs").onclick = e => {
  if (e.target.dataset.tab && result) {
    selectedTab = e.target.dataset.tab;
    showResult();
  }
};

function dialog(title, body) {
  $("dialog-title").textContent = title;
  $("dialog-body").innerHTML = body;
  $("modal").showModal();
}
function closeDialog() {
  $("modal").close();
  $("dialog-body").replaceChildren();
}
$("close").onclick = closeDialog;
$("modal").onclose = () => $("dialog-body").replaceChildren();
function configure() {
  dialog("実行設定", `<form id="config">
    <label>エンジン<select name="engine">${options(engines,settings.engine)}</select></label>
    <label>制限時間（秒、最大 60）<input type="number" min="0.001" max="60" step="any" name="time_limit" value="${settings.time_limit}" required></label>
    <label>許容する相対ギャップ（%）<input type="number" min="0" max="100" step="any" name="gap" value="${100*settings.relative_gap}" required></label>
    <label>乱数シード<input type="number" min="0" max="2147483647" name="seed" value="${settings.seed}" required></label>
    <label>API トークン（認証が必要な場合のみ）<input name="token" type="password" autocomplete="off" spellcheck="false"></label>
    <p>トークンはこのページを開いている間のみ保持します。モデルや履歴のファイルには含まれません。</p>
    <button class="primary">適用</button></form>`);
  $("config").elements.token.value = token;
  $("config").onsubmit = e => {
    e.preventDefault();
    const fields = e.target.elements;
    const next = {engine: fields.engine.value, time_limit: fields.time_limit.valueAsNumber,
      relative_gap: fields.gap.valueAsNumber/100, seed: fields.seed.valueAsNumber};
    token = fields.token.value.trim();
    closeDialog();
    alertUser();
    if (pretty(settings) !== pretty(next)) {
      settings = next;
      revision++;
      idle();
      header();
    }
    notice("実行設定を適用しました");
  };
}
$("settings").onclick = configure;
$("rename").onclick = () => attempt(() => {
  model = fromEditor();
  dialog("モデル名を変更", `<form id="rename-model"><label>モデル名<input name="newname" required maxlength="256" value="${esc(model.name)}"></label><button class="primary">変更</button></form>`);
  $("rename-model").elements.newname.focus();
  $("rename-model").onsubmit = e => {
    e.preventDefault();
    const name = e.target.elements.newname.value.trim();
    if (!name) return;
    model.name = name;
    edit();
    renderEditor();
    closeDialog();
  };
});
function loadModel(m) {
  model = validate(JSON.parse(JSON.stringify(m)));
  revision++;
  dirty = false;
  jsonMode = false;
  selectedTab = "solution";
  alertUser();
  renderEditor();
  idle("「最適化を実行」を押すと結果を表示します。");
}
function mayReplace() {
  return !dirty || window.confirm("現在の編集内容を置き換えます。続行しますか？");
}
$("examples").onclick = () => {
  const captions = [
    "2 種類の製品の生産量を決めて利益を最大化します。",
    "重量制限のもとで荷物の価値を最大化します。",
    "2 名を朝・夜に割り当てて総コストを最小化します。",
    "変数と制約を 1 つずつ用意したモデルから始めます。"
  ];
  dialog("サンプルを選択", examples.map((m,i) =>
    `<button class="choice" data-index="${i}"><strong>${m.name}</strong>${captions[i]}</button>`).join(""));
  document.querySelectorAll(".choice").forEach(button => button.onclick = () => {
    if (!mayReplace()) return;
    closeDialog();
    loadModel(examples[button.dataset.index]);
  });
};
$("history").onclick = () => {
  const items = historyList.map(({model:m, result:r, time},i) =>
    `<button class="choice" data-index="${i}"><strong>${esc(m.name)}　${fmt(r.objective)}</strong>${time}　${esc(r.engine)}　${states[r.status][0]}</button>`).join("");
  dialog("実行履歴", `${items}<p>このページでの直近 10 件を保持します。選択すると、モデルと実行設定、結果を復元します。</p>`);
  document.querySelectorAll(".choice").forEach(button => button.onclick = () => {
    if (!mayReplace()) return;
    const item = historyList[button.dataset.index];
    closeDialog();
    settings = {...item.settings};
    loadModel(item.model);
    result = item.result;
    showResult();
  });
};
$("help").onclick = () => dialog("使い方", `
  <h3>1　モデルを作成</h3>
  <p>サンプルを選ぶか「読込」でモデル JSON を開きます。目的係数は各変数が 1 増えたときに変化する目的関数値です。0 / 1 の変数で「選ぶ・選ばない」を表せます。</p>
  <h3>2　制約を設定</h3>
  <p>変数ごとの係数と、関係、右辺を入力します。生産計画の原材料の行は、製品Aを 1 単位作ると 2、製品Bなら 1 を消費し、合計で 160 まで使えるという意味です。</p>
  <h3>3　最適化を実行</h3>
  <p>Ctrl + Enter または ⌘ + Enter でも実行できます。設定は通常「自動選択」のまま使えます。相対ギャップは得られた解と最適値の限界との相対的な差を表します。</p>
  <h3>4　結果を確認して保存</h3>
  <p>「制約の充足状況」で余裕を確認できます。一部の 2 変数の線形計画では青紫の領域が制約を満たす範囲です。上の「保存」でモデル、実行結果の矢印で解を保存します。ページを閉じると履歴や編集内容は消えます。</p>
  <h3>データの送信</h3>
  <p>起動時は認証不要の場合のみ生産計画のサンプルを実行します。編集したモデルは実行時にこのサイトの API へ送信します。</p>`);
function download(obj, name) {
  const url = URL.createObjectURL(new Blob([pretty(obj)], {type:"application/json"}));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}
$("download-result").onclick = () => result && download(result, "eiyaopt-result.json");
$("save-file").onclick = () => attempt(() => {
  model = fromEditor();
  download(model, "eiyaopt-model.json");
  dirty = false;
});
$("open-file").onclick = () => $("file").click();
$("file").onchange = async e => {
  const file = e.target.files[0];
  if (!file) return;
  e.target.value = "";
  try {
    assert(file.size <= 5_000_000, "Studio のファイル読込上限は 5 MB です。");
    const m = validate(parse(await file.text()));
    if (mayReplace()) loadModel(m);
  } catch (error) { alertUser(`読込に失敗しました。${error.message}`); }
};

async function run(initial = false) {
  if (busy || $("modal").open) return;
  const m = attempt(fromEditor);
  if (!m) return;
  model = m;
  header();
  const start = revision;
  const request = {model: m, ...settings};
  const headers = {"Content-Type": "application/json"};
  if (token) headers.Authorization = `Bearer ${token}`;
  busy = $("run").disabled = true;
  idle("最適化を実行しています…", "実行中");
  try {
    const response = await fetch("/api/solve", {
      method: "POST", body: JSON.stringify(request), headers, redirect: "error",
      signal: AbortSignal.timeout?.(Math.ceil((settings.time_limit + 30)*1000))
    });
    if (response.status === 401) {
      throw new Error("「設定」で API トークンを入力してから実行してください。");
    }
    const data = await response.json();
    assert(response.ok, typeof data.detail === "string" ? data.detail : `実行できません（HTTP ${response.status}）`);
    assert(hasOwn(states,data.status), "サーバーの応答形式を確認してください。");
    historyList.unshift({model: m, result: data, time: new Date().toLocaleTimeString("ja-JP"), settings: {
      engine: request.engine, time_limit: request.time_limit, relative_gap: request.relative_gap, seed: request.seed
    }});
    if (historyList.length > 10) historyList.pop();
    if (revision !== start) {
      notice("変更前の結果を実行履歴に保存しました");
      return;
    }
    result = data;
    selectedTab = "solution";
    showResult();
    if (!initial && window.matchMedia("(max-width: 925px)").matches) $("result").scrollIntoView({block:"start"});
  } catch (error) {
    if (revision !== start) return;
    const message = error.name === "TimeoutError" ? "応答がありません。実行履歴とサーバーの状態を確認してください。" :
      error instanceof TypeError ? "API に接続できません。サーバーと接続設定を確認してください。" : error.message;
    idle(message, "実行失敗");
    alertUser(message);
  } finally {
    busy = $("run").disabled = false;
  }
}
$("run").onclick = () => run();
document.addEventListener("keydown", e => {
  if (!e.repeat && (e.ctrlKey || e.metaKey) && e.key === "Enter") {
    e.preventDefault();
    run();
  }
});
loadModel(examples[0]);
async function start() {
  const initial = revision;
  try {
    const health = await fetch("/healthz", {signal: AbortSignal.timeout?.(5000)});
    const info = await health.json();
    if (revision !== initial || busy || result || $("modal").open) return;
    if (info.auth_required) idle("「設定」で API トークンを入力してから実行してください。", "認証待ち");
    else run(true);
  } catch {
    if (revision === initial && !busy && !result) idle("API の接続状態を確認できません。実行ボタンで再試行してください。");
  }
}
start();
