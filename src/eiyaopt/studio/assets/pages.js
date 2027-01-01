import { button, h, icon, iconButton, segmented, sheet, toast } from "./dom.js";
import { call, copy, isDesktop, visit } from "./api.js";
import { lineChart } from "./charts.js";
import { ago, format, language, parseNumber, t } from "./i18n.js";
import { decisionsOf, forget, history, persist, state } from "./store.js";
import { keep, statusChip, statusName } from "./results.js";
import { leap, seal } from "./brand.js";
import { chooseAI, composer, examples, renew, repeats, withUnit } from "./autopilot.js";

const tile = (symbol, title, text, onclick, tint = 1) => h("button", { type: "button", class: "tile", onclick },
  h("span", { class: `symbol tint-${tint}` }, icon(symbol)), h("span", { class: "strong" }, title), h("span", { class: "footnote secondary" }, text));
const TINTS = { routes: 4, schedule: 7, shifts: 3, packing: 2, production: 2, budget: 5, assignment: 4, transport: 3, blend: 6, facility: 7, portfolio: 8, pricing: 1 };

// The ready-made models. They are fetched once, so the page does not flicker when it is drawn again.
const catalog = {};
const fetchExamples = () => {
  const lang = language();
  return call(`/api/templates?lang=${lang}`).then(list => { catalog[lang] = list; return list; });
};
export function examplesOf() {
  if (!catalog[language()]) fetchExamples().catch(() => {});
  return catalog[language()] || [];
}
function exampleTiles(hooks) {
  const grid = h("div", { class: "grid" });
  const draw = list => grid.replaceChildren(
    ...list.map(x => h("div", { class: "span-tile" }, tile(x.symbol, x.title, x.summary, () => hooks.load(x.model), TINTS[x.id]))));
  if (catalog[language()]) draw(catalog[language()]);
  else fetchExamples().then(draw, error => grid.replaceChildren(h("div", { class: "notice bad" }, h("div", null, error.message))));
  return h("section", { class: "stack" }, h("h2", null, t("templates")), grid);
}

// Work that was kept. Opening it continues it, with its own place in the list.
export function openEntry(entry, hooks) {
  if (entry.kind === "plan") { state.plan = entry; return hooks.go("plan"); }
  return entry.id === state.currentId ? hooks.go("model") : hooks.load(entry.model, { id: entry.id });
}
const summary = x => [
  x.kind === "plan" ? withUnit(x.out.result.objective, x.out.unit) : x.status && statusName(x.status),
  x.kind === "model" && Number.isFinite(x.objective) && format(x.objective), ago(x.at),
].filter(Boolean).join(" · ");
const FEW = 4;
let everything = false;
export function continued(hooks, kind = null) {
  const list = history().filter(x => !kind || x.kind === kind);
  if (!list.length) return null;
  const row = x => h("li", { class: "entry" },
    h("button", { type: "button", onclick: () => openEntry(x, hooks) }, icon(x.kind),
      h("span", { class: "grow" }, h("span", { class: "strong" }, x.title), h("span", { class: "footnote secondary" }, summary(x)))),
    x.kind === "plan" && iconButton("open", `${t("newData")}: ${x.title}`, () => renew({ ...x.out, goal: x.task.goal }, hooks)),
    iconButton("trash", `${t("delete")}: ${x.title}`, () => {
      const undo = forget(x);
      hooks.refresh();
      toast(t("removed", x.title), { label: t("undo"), run: () => { undo(); hooks.refresh(); } });
    }));
  return h("section", { class: "stack" }, h("h2", null, t("continue")),
    h("ul", { class: "card entries" }, (everything ? list : list.slice(0, FEW)).map(row)),
    list.length > FEW && h("div", { class: "row" }, button(t(everything ? "showLess" : "showAll", list.length), () => { everything = !everything; hooks.refresh(); }, { class: "plain" })));
}

const otherWays = hooks => h("div", { class: "grid" },
  h("div", { class: "span-third" }, tile("help", t("startGuide"), t("startGuideText"), () => guided(hooks))),
  h("div", { class: "span-third" }, tile("open", t("startFile"), t("startFileText"), hooks.open)),
  h("div", { class: "span-third" }, tile("plus", t("startBlank"), t("startBlankText"), hooks.create)));

// The page of the model before there is one.
export const modelStart = hooks => h("div", { class: "page stack-loose" },
  h("div", { class: "stack-tight reading" }, h("h1", null, t("startModel")), h("p", { class: "secondary" }, t("startModelText"))),
  otherWays(hooks), exampleTiles(hooks));

export function home(hooks) {
  return h("div", { class: "page stack-loose" },
    h("section", { class: "welcome" },
      h("div", { class: "stack" }, h("h1", null, t("heroTitle")), h("p", { class: "lead" }, t("heroText")),
        composer(hooks), examples(hooks)), leap()),
    continued(hooks), repeats(hooks),
    h("section", { class: "stack" }, h("h2", null, t("startOther")), otherWays(hooks)),
    exampleTiles(hooks));
}

// Three questions that end in an ordinary model. Lines such as "chair 45" become rows.
export function guided(hooks) {
  const answers = { sense: "max", kind: "integer", items: "", limits: "" };
  let step = 0;
  const parse = text => {
    const rows = [], seen = new Set();
    for (const line of text.split("\n").map(x => x.trim()).filter(Boolean)) {
      const match = line.match(/^(.*?)[\s:：=,、]+([-−+]?[\d０-９.,．，]+)\s*\S{0,6}$/);
      const name = (match ? match[1] : line).trim();
      const value = match ? parseNumber(match[2]) : NaN;
      if (!name || !Number.isFinite(value)) return { error: t("guideLine", line) };
      if (seen.has(name)) return { error: t("duplicate", name) };
      seen.add(name);
      rows.push([name, value]);
    }
    return { rows };
  };
  const body = h("div", { class: "stack" });
  const message = h("div", { "aria-live": "polite" });
  const back = button(t("back"), () => { step -= 1; draw(); });
  const next = button(t("next"), advance, { class: "primary" });
  const dialog = sheet(t("startGuide"), h("div", { class: "stack" }, body, message), { closeLabel: t("close"), actions: [back, next] });
  let items = [], limits = [], cells = [];

  function lines(key, label, hint, placeholder) {
    const area = h("textarea", { class: "prose", rows: 5, id: `guide-${key}`, value: answers[key], placeholder,
      oninput: () => { answers[key] = area.value; } });
    return h("div", { class: "field" }, h("label", { for: `guide-${key}`, class: "strong" }, label),
      h("p", { class: "footnote secondary" }, hint), area);
  }
  function draw() {
    message.replaceChildren();
    back.hidden = step === 0;
    next.querySelector("span").textContent = t(step === 2 ? "solve" : "next");
    const choose = (key, value) => { answers[key] = value; draw(); };
    if (step === 0) {
      body.replaceChildren(h("p", { class: "footnote secondary" }, t("guideStep", 1)),
        h("div", { class: "field" }, h("span", { class: "strong" }, t("guideGoal")),
          h("div", null, segmented(t("guideGoal"), [["max", t("guideMax")], ["min", t("guideMin")]], answers.sense, v => choose("sense", v)))),
        lines("items", t("guideItems"), t(answers.sense === "max" ? "guideItemsMax" : "guideItemsMin"), t("guideItemsExample")),
        h("div", { class: "field" }, h("span", { class: "strong" }, t("guideKind")),
          h("div", null, segmented(t("guideKind"), [["integer", t("integer")], ["continuous", t("continuous")], ["binary", t("binary")]], answers.kind, v => choose("kind", v)))));
    } else if (step === 1) {
      body.replaceChildren(h("p", { class: "footnote secondary" }, t("guideStep", 2)),
        lines("limits", t(answers.sense === "max" ? "guideLimits" : "guideNeeds"), t("guideLimitsText"), t("guideLimitsExample")));
    } else {
      cells = limits.map(() => items.map(() => h("input", { inputmode: "decimal", class: "number", value: "0", onfocus: event => event.target.select() })));
      limits.forEach(([limit], i) => items.forEach(([item], j) => cells[i][j].setAttribute("aria-label", t("coefficient", limit, item))));
      body.replaceChildren(h("p", { class: "footnote secondary" }, t("guideStep", 3)),
        h("p", { class: "strong" }, t("guideUse")),
        h("div", { class: "scroller" }, h("table", { class: "sheet-table" },
          h("thead", null, h("tr", null, h("th", { scope: "col" }, t("name")), items.map(([k]) => h("th", { scope: "col", class: "number" }, t("per", k))))),
          h("tbody", null, limits.map(([k, x], i) => h("tr", null, h("th", { scope: "row" }, `${k} (${format(x)})`), cells[i].map(c => h("td", null, c))))))));
    }
    body.querySelector("textarea, input")?.focus();
  }
  const fail = text => message.replaceChildren(h("div", { class: "notice bad" }, h("div", null, text)));
  function advance() {
    if (step < 2) {
      const { rows, error } = parse(answers[step ? "limits" : "items"]);
      if (error || !rows.length) return fail(error || t("guideEmpty"));
      if (step) limits = rows; else items = rows;
      step += 1;
      return draw();
    }
    const numbers = cells.map(row => row.map(c => parseNumber(c.value) ?? 0));
    if (numbers.flat().some(Number.isNaN)) return fail(t("badNumber"));
    const op = answers.sense === "max" ? "<=" : ">=";
    const model = {
      name: t("untitled"), sense: answers.sense, offset: 0, quadratic: [],
      objective: Object.fromEntries(items.filter(([, x]) => x)),
      variables: items.map(([name]) => ({ name, kind: answers.kind, lb: 0, ub: answers.kind === "binary" ? 1 : null })),
      constraints: limits.map(([name, rhs], i) => ({ name, op, rhs, terms: Object.fromEntries(items.map(([k], j) => [k, numbers[i][j]]).filter(([, x]) => x)) })),
    };
    dialog.close();
    return hooks.load(model);
  }
  draw();
}

// The request can go to any assistant. Nothing is sent from here.
export function withAI(hooks) {
  const situation = h("textarea", { class: "prose", rows: 4, id: "ai-situation", placeholder: t("aiPlaceholder") });
  const reply = h("textarea", { rows: 5, id: "ai-reply", placeholder: t("aiPaste") });
  const message = h("div", { "aria-live": "polite" });
  const request = async () => {
    const response = await fetch("/llms.txt");
    const guide = await response.text();
    const rules = guide.slice(guide.indexOf("## Write"), guide.indexOf("## Read"));
    return `${t("aiStep1")}:\n${situation.value.trim()}\n\n---\nTurn the situation above into an optimization model in the EiyaOpt text format. If a number is missing, ask me first. Otherwise answer with one code block that contains only the model, using names in my language.\n\n${rules}`;
  };
  const dialog = sheet(t("aiTitle"), h("div", { class: "stack-loose" },
    h("div", { class: "field" }, h("label", { for: "ai-situation", class: "strong" }, `1. ${t("aiStep1")}`), situation),
    h("div", { class: "stack-tight" }, h("p", { class: "strong" }, `2. ${t("aiStep2")}`),
      h("div", { class: "row row-wrap" }, button(t("aiCopy"), async () => { await copy(await request()); toast(t("copied")); }, { icon: "copy" }),
        h("span", { class: "footnote secondary" }, t("aiPrivacy")))),
    h("div", { class: "field" }, h("label", { for: "ai-reply", class: "strong" }, `3. ${t("aiStep3")}`), reply), message), {
    closeLabel: t("close"),
    actions: [button(t("cancel"), () => dialog.close()), button(t("aiImport"), async () => {
      const blocks = [...reply.value.matchAll(/```[^\n]*\n([\s\S]*?)```/g)].map(x => x[1]);
      const content = (blocks.find(x => /max|min|最大|最小|"variables"/i.test(x)) || reply.value).trim();
      try {
        const { model } = await call("/api/convert", { content, source: content.startsWith("{") ? "json" : "text" });
        dialog.close();
        hooks.load(model);
      } catch (error) {
        message.replaceChildren(h("div", { class: "notice bad" }, h("div", null, error.message)));
      }
    }, { class: "primary" })],
  });
  situation.focus();
}

let sweepState = null;
export function compare(hooks) {
  const names = [...new Set(state.scenarios.flatMap(x => Object.keys(x.values)))].slice(0, 100);
  const saved = !state.scenarios.length
    ? h("div", { class: "empty" }, icon("compare"), h("p", { class: "strong" }, t("noScenarios")), h("p", { class: "footnote" }, t("noScenariosText")),
      state.result && !state.stale && Object.keys(state.result.values).length > 0
        ? button(t("saveCurrent"), () => { keep(state.result, state.result.model, hooks); hooks.refresh(); }, { icon: "camera" })
        : button(t("openModel"), () => hooks.go("model"), { icon: "model" }))
    : h("div", { class: "scroller" }, h("table", null,
      h("thead", null, h("tr", null, h("th", { scope: "col" }, t("name")), state.scenarios.map((x, i) =>
        h("th", { scope: "col", class: "number" }, h("div", { class: "row" }, h("span", { class: "grow" }, x.name),
          iconButton("open", `${t("restore")}: ${x.name}`, () => hooks.load(x.model)),
          iconButton("trash", `${t("delete")}: ${x.name}`, () => {
            const before = state.scenarios;
            state.scenarios = before.filter((_, k) => k !== i);
            persist(); hooks.refresh();
            toast(t("cleared"), { label: t("undo"), run: () => { state.scenarios = before; persist(); hooks.refresh(); } });
          })))))),
      h("tbody", null,
        h("tr", null, h("th", { scope: "row" }, t("result")), state.scenarios.map(x => h("td", { class: "number" }, statusChip(x.status)))),
        h("tr", null, h("th", { scope: "row" }, t("value")), state.scenarios.map(x => h("td", { class: "number strong" }, format(x.objective)))),
        names.map(k => h("tr", null, h("th", { scope: "row" }, k), state.scenarios.map(x => h("td", { class: "number" }, format(x.values[k] ?? 0))))))));
  return h("div", { class: "page stack-loose" },
    h("div", { class: "stack-tight reading" }, h("h1", null, t("compareTitle")), h("p", { class: "secondary" }, t("compareText"))),
    h("section", { class: "card stack" }, h("h2", null, t("sweep")), sweep()),
    h("section", { class: "card stack" }, h("h2", null, t("saved")), saved));
}

function sweep() {
  const m = state.current;
  if (!m || !m.constraints.length) return h("p", { class: "secondary" }, t("noSweep"));
  const targets = [
    ...m.constraints.slice(0, 200).map(c => ({ kind: "rhs", name: c.name, value: c.rhs, label: t("limitOf", c.name) })),
    ...decisionsOf(m).slice(0, 200).filter(v => m.objective[v.name]).map(v => ({ kind: "objective", name: v.name, value: m.objective[v.name], label: t("effectOf", v.name) })),
  ];
  const from = h("input", { inputmode: "decimal", class: "number", id: "sweep-from" });
  const to = h("input", { inputmode: "decimal", class: "number", id: "sweep-to" });
  const suggest = q => {
    const base = q.value || 10;
    from.value = String(+(base * 0.5).toPrecision(6));
    to.value = String(+(base * 1.5).toPrecision(6));
  };
  const what = h("select", { id: "sweep-what", onchange: () => suggest(targets[what.value]) },
    targets.map((q, i) => h("option", { value: i }, q.label)));
  suggest(targets[0]);
  const box = h("div", { "aria-live": "polite" });
  const show = ({ label, points }) => {
    const chart = lineChart({ series: [{ name: t("value"), points }], xLabel: label, label: t("sweepResult", label), marker: true });
    box.replaceChildren(h("h3", null, t("sweepResult", label)), chart || h("p", null, t("noPlan")),
      chart && points.some(p => p[1] === null) ? h("p", { class: "footnote secondary" }, t("sweepGap")) : "");
  };
  const run = button(t("run"), async () => {
    const [start, stop] = [parseNumber(from.value), parseNumber(to.value)];
    if (![start, stop].every(Number.isFinite) || start === stop) return toast(t("badNumber"));
    const q = targets[what.value];
    run.disabled = true;
    try {
      const rows = await call("/api/sweep", { model: m, kind: q.kind, name: q.name, start, stop, steps: 11 });
      sweepState = { model: m, label: q.label, points: rows.map(r => [r.at, r.objective]) };
      show(sweepState);
    } catch (error) {
      toast(error.message);
    }
    run.disabled = false;
  }, { class: "primary" });
  if (sweepState?.model === m) show(sweepState);
  return h("div", { class: "stack" }, h("div", { class: "grid" },
    h("div", { class: "span-half field" }, h("label", { for: "sweep-what", class: "footnote secondary" }, t("sweepWhat")), what),
    h("div", { class: "span-half row" },
      h("div", { class: "field grow" }, h("label", { for: "sweep-from", class: "footnote secondary" }, t("from")), from),
      h("div", { class: "field grow" }, h("label", { for: "sweep-to", class: "footnote secondary" }, t("to")), to))),
  h("div", { class: "row" }, run), box);
}

const quote = x => (/^[\w@%+=:,./\\-]+$/.test(x) ? x : `"${x.replace(/(["\\$`])/g, "\\$1")}"`);
let chosen = "claude-desktop";
export function connect(hooks) {
  const head = h("div", { class: "stack-tight reading" }, h("h1", null, t("connectTitle")), h("p", { class: "secondary" }, t("connectText")));
  const info = state.info;
  if (!info) return h("div", { class: "page" }, head);
  if (!info.mcp) return h("div", { class: "page stack" }, head, h("div", { class: "notice warn" }, h("div", null, t("noMcp"))));
  const [command, ...args] = info.mcp_command || [];
  const local = Boolean(command);
  const servers = JSON.stringify({ mcpServers: { eiyaopt: { command, args } } }, null, 2);
  const line = local ? [command, ...args].map(quote).join(" ") : "";
  const spec = JSON.stringify({ command, args });
  const clients = [
    local && ["claude-desktop", "Claude", { where: "claude_desktop_config.json", code: servers }],
    local && ["claude-code", "Claude Code", { code: `claude mcp add --scope user eiyaopt -- ${line}` }],
    ["chatgpt", "ChatGPT", { note: t("chatgptNote"), code: info.mcp_url.startsWith("https") ? info.mcp_url : "https://<your-server>/mcp" }],
    local && ["cursor", "Cursor", { where: "~/.cursor/mcp.json", code: servers,
      link: `cursor://anysphere.cursor-deeplink/mcp/install?name=eiyaopt&config=${encodeURIComponent(btoa(unescape(encodeURIComponent(spec))))}` }],
    local && ["vscode", "VS Code", { code: `code --add-mcp ${quote(JSON.stringify({ name: "eiyaopt", command, args }))}`,
      link: `vscode:mcp/install?${encodeURIComponent(JSON.stringify({ name: "eiyaopt", command, args }))}` }],
    local && ["codex", "Codex", { where: "~/.codex/config.toml", code: `[mcp_servers.eiyaopt]\ncommand = ${JSON.stringify(command)}\nargs = ${JSON.stringify(args)}` }],
    local && ["gemini", "Gemini CLI", { where: "~/.gemini/settings.json", code: servers }],
    ["http", "HTTP", { note: t("httpNote"), code: info.mcp_url }],
  ].filter(Boolean);
  if (!clients.some(([id]) => id === chosen)) chosen = clients[0][0];
  const [, name, q] = clients.find(([id]) => id === chosen);
  return h("div", { class: "page reading stack-loose" }, head,
    h("section", { class: "card stack" },
      h("div", { class: "field" }, h("label", { for: "client", class: "strong" }, t("client")),
        h("select", { id: "client", value: chosen, onchange: event => { chosen = event.target.value; hooks.refresh(); } },
          clients.map(([id, label]) => h("option", { value: id }, label)))),
      q.note && h("p", { class: "footnote" }, q.note),
      q.where && h("p", { class: "footnote secondary" }, q.where),
      h("pre", { class: "code", tabindex: 0 }, q.code),
      h("div", { class: "row row-wrap" }, button(t("copy"), async () => { await copy(q.code); toast(t("copied")); }, { icon: "copy", class: q.link ? "" : "primary" }),
        q.link && h("a", { class: "button primary", href: q.link, onclick: event => {
          if (!isDesktop()) return;
          event.preventDefault();
          visit(q.link).catch(error => toast(error.message));
        } }, t("openApp", name)))),
    h("section", { class: "card stack-tight" }, h("h2", null, t("tryAsking")), h("p", null, t("example")),
      h("div", { class: "row" }, button(t("copy"), async () => { await copy(t("example").replace(/^[「“]|[」”]$/g, "")); toast(t("copied")); }, { icon: "copy" }))));
}

export function settings(hooks) {
  const s = state.settings;
  const set = (key, value) => { s[key] = value; persist(); hooks.applySettings(); hooks.refresh(); };
  const row = (id, title, text, control) => h("div", { class: "setting" },
    h("div", { class: "grow" }, h("label", { for: id, class: "strong" }, title), text && h("p", { class: "footnote secondary" }, text)), control);
  const number = (id, key, lo, hi) => h("input", { id, class: "number", inputmode: "decimal", value: String(s[key]),
    onchange: event => {
      const x = parseNumber(event.target.value);
      if (!(x >= lo && x <= hi)) { event.target.setAttribute("aria-invalid", "true"); return toast(`${lo} – ${hi}`); }
      return set(key, key === "threads" ? Math.round(x) : x);
    } });
  return h("div", { class: "page reading stack-loose" }, h("h1", null, t("settings")),
    h("section", { class: "card settings" },
      h("div", { class: "setting" }, h("span", { class: "strong" }, t("appearance")),
        segmented(t("appearance"), [["system", t("system")], ["light", t("light")], ["dark", t("dark")]], s.theme, v => set("theme", v))),
      row("lang", t("language"), null, h("select", { id: "lang", value: document.documentElement.lang, onchange: e => set("lang", e.target.value) },
        h("option", { value: "ja" }, "日本語"), h("option", { value: "en" }, "English")))),
    h("section", { class: "card settings" },
      row("auto", t("autoSolve"), t("autoSolveText"), h("input", { id: "auto", type: "checkbox", role: "switch", checked: s.auto, onchange: e => set("auto", e.target.checked) })),
      row("limit", t("timeLimit"), null, number("limit", "time_limit", 0.1, state.info?.max_seconds || 86400)),
      row("threads", t("threads"), t("threadsText"), number("threads", "threads", 0, state.info?.cores || 256)),
      h("div", { class: "setting" }, h("span", { class: "strong" }, t("gpu")), h("span", { class: "footnote secondary" },
        state.info?.gpu?.device ? t("gpuReady", state.info.gpu.name) : t("gpuNone"))),
      row("engine", t("method"), null, h("select", { id: "engine", value: s.engine, onchange: e => set("engine", e.target.value) },
        [["auto", t("methodAuto")], ["portfolio", t("methodPortfolio")], ["highs", "HiGHS"], ...(state.info?.engines.includes("cpsat") ? [["cpsat", "CP-SAT"]] : [])]
          .map(([k, x]) => h("option", { value: k }, x))))),
    h("section", { class: "card settings" },
      h("div", { class: "setting" }, h("div", { class: "grow" }, h("p", { class: "strong" }, t("aiSetup")), h("p", { class: "footnote secondary" }, t("aiSetupText"))),
        button(t("choose"), () => chooseAI(hooks.refresh))),
      h("div", { class: "setting" }, h("div", { class: "grow" }, h("p", { class: "strong" }, t("connectTitle")), h("p", { class: "footnote secondary" }, t("connectText"))),
        button(t("showHow"), () => hooks.go("connect")))),
    h("section", { class: "card settings" }, h("div", { class: "setting" },
      h("div", { class: "grow" }, h("p", { class: "strong" }, t("clearData")), h("p", { class: "footnote secondary" }, t("clearDataText"))),
      button(t("clear"), () => {
        const all = ["recents", "plans", "scenarios", "recipes", "pinned", "current", "currentId", "result", "plan"];
        const before = all.map(key => state[key]);
        for (const key of all) state[key] = Array.isArray(state[key]) ? [] : null;
        persist(); hooks.refresh();
        toast(t("cleared"), { label: t("undo"), run: () => { all.forEach((key, i) => { state[key] = before[i]; }); persist(); hooks.refresh(); } });
      }, { class: "destructive" }))),
    state.info?.updates && h("section", { class: "card settings" },
      h("div", { class: "setting" }, h("div", { class: "grow" }, h("p", { class: "strong" }, `EiyaOpt ${state.info.version}`), news()), updateButton(hooks)),
      row("updates", t("autoUpdates"), t("autoUpdatesText"), h("input", { id: "updates", type: "checkbox", role: "switch", checked: s.updates, onchange: e => set("updates", e.target.checked) }))),
    h("section", { class: "card row about" }, seal(t("proven")), h("div", { class: "stack-tight" },
      h("h2", null, t("aboutTitle")), h("p", { class: "footnote" }, t("aboutText")),
      !state.info?.updates && h("p", { class: "caption secondary" }, `EiyaOpt ${state.info?.version || ""}`))));
}

// Asking for the latest version is a button, because it leaves this computer.
let latest = null;
const news = () => h("p", { class: "footnote secondary", "aria-live": "polite" },
  latest && (latest.newer ? t("updateFound", latest.latest) : t("upToDate")));
function updateButton(hooks) {
  if (latest?.newer) return button(t("download"), () => visit(latest.url), { class: "primary" });
  const ask = button(t("checkUpdates"), async () => {
    ask.disabled = true;
    try { latest = await call("/api/update"); hooks.refresh(); } catch (error) { toast(error.message); ask.disabled = false; }
  });
  return ask;
}
