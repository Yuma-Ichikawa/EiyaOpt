// Documents in, proven plan out: the composer on the home page and the page of a plan.
import { button, chip, h, icon, iconButton, sheet, toast } from "./dom.js";
import { call, stream } from "./api.js";
import { progressChart } from "./charts.js";
import { format, parseNumber, said, t } from "./i18n.js";
import { persist, rememberPlan, state } from "./store.js";
import { countTo, seal } from "./brand.js";
import { samples } from "./samples.js";
import { continued, withAI } from "./pages.js";
import { bar, plan } from "./grid.js";
import { pictureOf } from "./pictures.js";

export const ACCEPT = ".csv,.tsv,.xlsx,.xlsm,.docx,.pdf,.txt,.md,.png,.jpg,.jpeg,.webp";
// An example stays one until the person changes its words or files. Its recipe is prepared.
const draft = { goal: "", files: [], example: null };
let controller = null;

export async function encode(file) {
  const bytes = new Uint8Array(await file.arrayBuffer());
  let binary = "";
  for (let i = 0; i < bytes.length; i += 32768) binary += String.fromCharCode(...bytes.subarray(i, i + 32768));
  return btoa(binary);
}
const encodeText = text => btoa(String.fromCharCode(...new TextEncoder().encode(text)));

export async function attach(files, hooks) {
  for (const file of files) {
    if (file.size > 40_000_000) { toast(t("fileTooLarge")); continue; }
    draft.files = [...draft.files.filter(f => f.name !== file.name), { name: file.name, content: await encode(file) }];
    draft.example = null;
  }
  if (state.route !== "home") hooks.go("home"); else hooks.refresh();
}

function pick(run) {
  const input = h("input", { type: "file", accept: ACCEPT, multiple: true, hidden: true, onchange: () => { run([...input.files]); input.remove(); } });
  document.body.append(input);
  input.click();
}

// The AI in use, and whether documents leave this computer.
let ai = null;
export async function loadAI() { ai = await call("/api/ai").catch(() => null); return ai; }
function engineLabel(refresh) {
  const node = h("button", { type: "button", class: "plain", onclick: () => chooseAI(refresh) });
  const draw = () => node.replaceChildren(icon(ai?.ready ? (ai.choice.private ? "lock" : "cloud") : "sparkle"),
    h("span", null, !ai?.ready ? t("aiChoose") : t(ai.choice.private ? "aiHere" : "aiThere", ai.choice.label)));
  draw();
  if (!ai) loadAI().then(draw);
  return node;
}

// A local model loads while the person is still typing.
let warmed = 0;
async function warm() {
  if (Date.now() - warmed < 600_000) return;
  warmed = Date.now();
  if (!ai) await loadAI();
  if (ai?.ready && ai.choice.kind === "local") call("/api/ai/warm", {}).catch(() => {});
}

export function composer(hooks) {
  const area = h("textarea", { class: "prose", rows: 3, id: "goal", placeholder: t("planPlaceholder"), "aria-label": t("heroTitle"), value: draft.goal,
    onfocus: () => { if (!draft.example) warm(); }, oninput: () => { draft.goal = area.value; if (draft.example) { draft.example = null; label.replaceChildren(engineLabel(hooks.refresh)); } check(); },
    onkeydown: event => { if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) { event.preventDefault(); event.stopPropagation(); go(); } } });
  const start = button(t("planStart"), go, { class: "primary large", icon: "sparkle", id: "plan" });
  const label = h("span", { class: "grow" }, draft.example
    ? h("span", { class: "row footnote secondary" }, icon("check"), t("exampleReady")) : engineLabel(hooks.refresh));
  const check = () => { start.disabled = !draft.goal.trim() && !draft.files.length; };
  async function go() {
    if (start.disabled) return;
    const { example } = draft;
    if (example) begin({ goal: draft.goal, files: draft.files, recipe: example.recipe, title: example.title, unit: example.unit }, hooks, example);
    else if (await needsAI(hooks, go)) begin({ goal: draft.goal, files: draft.files }, hooks);
  }
  check();
  return h("section", { class: "composer card", "aria-label": t("heroTitle") }, area,
    draft.files.length > 0 && h("ul", { class: "row row-wrap" }, draft.files.map(f => h("li", { class: "chip file" }, icon("table"), f.name,
      iconButton("close", t("remove", f.name), () => { draft.files = draft.files.filter(x => x !== f); draft.example = null; hooks.refresh(); })))),
    h("div", { class: "row row-wrap" },
      button(t("addFiles"), () => pick(files => attach(files, hooks)), { icon: "plus" }),
      label, start));
}
// True if an AI is ready. Otherwise the person chooses one first, and then goes on.
async function needsAI(hooks, then) {
  if (!ai) await loadAI();
  if (ai?.ready) return true;
  chooseAI(hooks.refresh, then);
  return false;
}

export function examples(hooks) {
  return h("div", { class: "row row-wrap" }, h("span", { class: "footnote secondary" }, t("tryExample")),
    samples(document.documentElement.lang).map(x => button(x.title, () => {
      draft.goal = x.goal;
      draft.example = x;
      draft.files = Object.entries(x.files).map(([name, text]) => ({ name, content: encodeText(text) }));
      hooks.refresh();
      document.getElementById("plan").focus();
    }, { icon: x.symbol })));
}

// Finished recipes run again on new files without an AI.
// The plans that are kept bring their own button for it. This lists the recipes without one.
export function repeats(hooks) {
  const known = new Set(state.plans.map(x => x.out.title));
  const list = state.recipes.filter(r => !known.has(r.title));
  if (!list.length) return null;
  return h("section", { class: "stack" }, h("h2", null, t("repeatTitle")),
    h("div", { class: "card settings" }, list.map(r => h("div", { class: "setting" },
      h("div", { class: "grow" }, h("p", { class: "strong" }, r.title), h("p", { class: "footnote secondary" }, r.files.join(t("separator")))),
      h("div", { class: "row" }, button(t("newData"), () => renew(r, hooks), { icon: "open" }),
        iconButton("trash", `${t("delete")}: ${r.title}`, () => { state.recipes = state.recipes.filter(q => q !== r); persist(); hooks.refresh(); }))))));
}
export const renew = (r, hooks) => pick(async files => {
  const ready = [];
  for (const f of files) ready.push({ name: f.name, content: await encode(f) });
  begin({ goal: r.goal, files: ready, recipe: r.recipe, title: r.title, unit: r.unit }, hooks);
});

const STEPS = ["read", "understand", "model", "solve"];
async function begin(task, hooks, example = null) {
  controller?.abort();
  const mine = new AbortController();
  controller = mine;
  const run = { task, step: "read", started: performance.now(), notes: [], trace: [], out: null, error: "", questions: null };
  state.plan = run;
  hooks.go("plan");
  const paint = () => { if (state.plan === run && state.route === "plan") hooks.refresh(); };
  const beat = setInterval(() => document.querySelectorAll("[data-clock]").forEach(n => { n.textContent = clock(run); }), 1000);
  const { time_limit: limit, threads } = state.settings;
  try {
    const out = await stream("/api/plan", { ...task, time_limit: limit, threads, lang: document.documentElement.lang }, mine.signal, (type, data) => {
      if (type === "read") run.read = data;
      else if (type === "connecting") { run.step = "understand"; run.connecting = data.label; }
      else if (type === "thinking") { run.step = data.step === "read" ? "understand" : data.step; run.connecting = null; run.characters = 0; }
      else if (type === "writing") {
        run.characters = data.characters;
        document.querySelectorAll("[data-count]").forEach(n => { n.textContent = t("writing", format(run.characters)); });
        return;
      } else if (type === "understood") run.words = data;
      else if (type === "repair") run.notes.push(data.reason);
      else if (type === "draft") { run.step = "model"; run.draft = data.number; }
      else if (type === "built") run.size = data.summary;
      else if (type === "solving") { run.step = "solve"; run.trace = []; }
      else if (type === "progress") { run.trace.push(data); if (performance.now() - (run.painted || 0) < 400) return; run.painted = performance.now(); }
      paint();
    });
    if (out.questions) run.questions = out.questions;
    else {
      run.out = example ? { ...out, rules: example.rules, example: true } : out;
      if (out.result.values && Object.keys(out.result.values).length) {
        state.recipes = [{ title: out.title, goal: task.goal, unit: out.unit, recipe: out.recipe, files: task.files.map(f => f.name) },
          ...state.recipes.filter(r => r.title !== out.title)].slice(0, 6);
        rememberPlan(run);
        hooks.announce(out.result, out.title);
      }
    }
  } catch (error) {
    if (error.name === "AbortError") return;
    run.error = error.message;
  } finally {
    clearInterval(beat);
    if (controller === mine) controller = null;
    paint();
    // Reading takes minutes. Whoever went on with something else is told.
    if (!mine.signal.aborted && (state.plan !== run || state.route !== "plan")) {
      toast(t(run.out ? "planReady" : "planWaits", run.out?.title || run.task.title || t("plan")), { label: t("view"), run: () => { state.plan = run; hooks.go("plan"); } });
    }
  }
}
const clock = run => `${Math.round((performance.now() - run.started) / 1000)} ${t("seconds")}`;

export function planPage(hooks) {
  const run = state.plan;
  if (!run) return h("div", { class: "page reading stack-loose" }, h("h1", null, t("heroTitle")), composer(hooks), examples(hooks),
    h("ol", { class: "grid" }, [1, 2, 3].map(i => h("li", { class: "span-third stack-tight" },
      h("span", { class: "number-mark", "aria-hidden": "true" }, i), h("h2", { class: "headline" }, t(`how${i}`)), h("p", { class: "footnote secondary" }, t(`how${i}Text`))))),
    continued(hooks, "plan"), repeats(hooks));
  if (run.out) return finished(run, hooks);
  return h("div", { class: "page reading stack-loose" },
    h("div", { class: "stack-tight" }, h("h1", null, run.words?.title || run.task.title || t("planRunning")),
      run.task.goal && h("p", { class: "secondary clamp" }, run.task.goal)),
    h("section", { class: "card stack", "aria-live": "polite", "aria-busy": String(!run.error && !run.questions) }, timeline(run)),
    run.questions && ask(run, hooks),
    run.error && h("div", { class: "notice bad" }, h("div", null, run.error)),
    h("div", { class: "row" }, run.error || run.questions
      ? button(t("back"), () => { draft.goal = run.task.goal; draft.files = run.task.files; state.plan = null; hooks.go("home"); })
      : button(t("stopPlan"), () => { controller?.abort(); draft.goal = run.task.goal; draft.files = run.task.files; state.plan = null; hooks.go("home"); }, { icon: "stop" }),
    run.error && !run.task.recipe && button(t("otherAI"), () => chooseAI(hooks.refresh, () => begin(run.task, hooks))),
    run.error && button(t("again"), () => begin(run.task, hooks), { class: "primary" }),
    !run.error && !run.questions && !run.task.recipe && hooks.canNotify() && button(t("notifyMe"), hooks.notify, { icon: "bell" }),
    !run.error && !run.questions && h("span", { class: "footnote secondary number", "data-clock": true }, clock(run))));
}

function timeline(run) {
  const steps = run.task.recipe ? ["read", "solve"] : run.step === "review" ? [...STEPS, "review"] : STEPS;
  const count = step => run.step === step && run.characters > 0 && h("p", { class: "footnote secondary", "data-count": true }, t("writing", format(run.characters)));
  const now = steps.indexOf(run.step);
  const body = {
    read: () => run.read && h("div", { class: "row row-wrap" },
      run.read.tables.map(x => h("span", { class: "chip" }, icon("table"), t("tableOf", x.name, format(x.rows)))),
      run.read.texts.map(x => h("span", { class: "chip" }, icon("model"), x.name)), run.read.images.map(x => h("span", { class: "chip" }, icon("camera"), x))),
    understand: () => [
      run.connecting && h("p", { class: "footnote secondary" }, t("loadingAI", run.connecting)),
      run.words?.understanding && h("p", null, run.words.understanding),
      run.words?.rules.length > 0 && h("ul", { class: "points footnote" }, run.words.rules.map(x => h("li", null, icon("check"), h("span", null, x)))), count("understand")],
    model: () => [count("model"), run.draft > 1 && h("p", { class: "footnote secondary" }, t("secondDraft", run.draft)),
      run.step === "model" && run.notes.length > 0 && h("p", { class: "footnote secondary" }, t("correcting", run.notes.length)),
      run.size && h("p", { class: "footnote secondary" }, t("sizeOf", format(run.size.variables), format(run.size.constraints)))],
    solve: () => run.trace.length > 1 && progressChart(run.trace),
    review: () => count("review"),
  };
  return h("ol", { class: "steps" }, steps.map((step, i) => {
    const phase = run.questions && step === "understand" ? "ask" : i < now ? "done" : i === now ? (run.error ? "failed" : "now") : "next";
    return h("li", { class: phase, "aria-current": phase === "now" ? "step" : null },
      h("span", { class: "mark" }, icon({ done: "check", now: "busy", failed: "warning", ask: "help", next: "more" }[phase], phase === "now" ? "busy" : "")),
      h("div", { class: "stack-tight grow" }, h("p", { class: "strong" }, t(`step_${step}`)), i <= now && body[step]()));
  }));
}

function ask(run, hooks) {
  const inputs = run.questions.map((q, i) => h("input", { id: `answer-${i}`, autocomplete: "off" }));
  const answers = () => run.questions.map((question, i) => ({ question, answer: inputs[i].value.trim() })).filter(x => x.answer);
  return h("form", { class: "card stack", onsubmit: event => { event.preventDefault(); begin({ ...run.task, answers: [...(run.task.answers || []), ...answers()] }, hooks); } },
    h("h2", null, t("askTitle")),
    run.questions.map((q, i) => h("div", { class: "field" }, h("label", { for: `answer-${i}` }, q), inputs[i])),
    h("div", { class: "row row-wrap" }, h("button", { type: "submit", class: "primary" }, t("goOn")),
      button(t("youDecide"), () => begin({ ...run.task, assume: true, answers: [...(run.task.answers || []), ...answers()] }, hooks))));
}

// The finished plan

export const withUnit = (x, unit) => (/^[$€£¥]$/.test(unit) ? unit + format(x, 2) : [format(x, 2), unit].filter(Boolean).join(" "));

function finished(run, hooks) {
  const { out } = run;
  const r = out.result;
  const solved = Object.keys(r.values).length > 0;
  return h("div", { class: "page stack-loose plan-page" },
    h("div", { class: "row spread row-wrap" }, h("h1", null, out.title || t("plan")),
      h("div", { class: "row row-wrap" },
        solved && button(t("exportExcel"), () => { open(out, hooks); hooks.exportDocument("xlsx"); }, { icon: "share" }),
        button(t("openModel"), () => open(out, hooks), { icon: "model" }),
        button(t("newPlan"), () => { state.plan = null; draft.goal = ""; draft.files = []; draft.example = null; hooks.go("home"); }, { icon: "plus" }))),
    h("div", { class: "grid" },
      h("div", { class: "span-main stack" }, solved ? headline(out) : impossible(out),
        // A picture replaces the grids. Its numbers can be unfolded below it.
        solved && r.picture ? h("section", { class: "card" }, pictureOf(r.picture, "h2")) : solved && out.groups.map(g => plan(g, r.values, new Set(run.read?.tables.flatMap(x => x.numbers)))).filter(Boolean)),
      h("div", { class: "span-side stack" }, solved && saved(out), solved && usage(out.impact), reading(out, run), followUp(run, hooks))));
}

function open(out, hooks) {
  hooks.load(out.model, { result: { ...out.result, model: out.model } });
}

function headline(out) {
  const { impact, result: r, unit } = out;
  const proven = r.status === "optimal";
  const compared = impact?.kind;
  const better = compared && impact.gain > 1e-6 * Math.max(1, Math.abs(impact.before));
  const sign = impact?.sense === "max" ? "+" : "−";
  const share = better && impact.percent !== null && Math.abs(impact.percent) < 1000;
  const who = compared && t(impact.kind === "today" ? "thanToday" : "thanByHand");
  const big = share ? impact.percent : r.objective;
  const write = share ? x => `${sign}${format(Math.abs(x), Math.abs(impact.percent) < 10 ? 1 : 0)}%` : x => withUnit(x, unit);
  const line = !compared ? r.explanation.headline
    : !better && impact.broken.length ? t("keepsRules")
    : !better ? t(impact.kind === "today" ? "alreadyBest" : "sameAsByHand")
    : t(impact.sense === "max" ? "moreThan" : "lessThan", withUnit(impact.gain, unit), who);
  return h("section", { class: "card stack impact", "aria-label": t("result") },
    h("div", { class: "verdict" }, countTo(h("p", { class: "hero-value" }), big, write), proven && seal(t("proven"), "fresh")),
    h("p", { class: "lead" }, line),
    compared && versus(impact, unit),
    impact?.broken?.length > 0 && h("div", { class: "notice warn" }, h("div", null, t("todayBreaks", impact.broken.map(said).join(t("separator"))))),
    !proven && h("p", { class: "footnote secondary" }, t("notProven", format(100 * (r.gap ?? 1), 1))),
    out.summary && h("p", null, out.summary),
    out.actions.length > 0 && h("ul", { class: "points" }, out.actions.map(x => h("li", null, icon("check"), h("span", null, x)))));
}

function versus(q, unit) {
  const top = Math.max(Math.abs(q.before), Math.abs(q.best), 1e-9);
  return h("div", { class: "bars" },
    bar(t(q.kind === "today" ? "todayPlan" : "byHandPlan"), q.before, Math.abs(q.before) / top, "before", withUnit(q.before, unit)),
    bar(t("bestPlan"), q.best, Math.abs(q.best) / top, "after", withUnit(q.best, unit)));
}

// Hours saved follow from what the person says, not from a guess.
function saved(out) {
  const s = state.settings;
  const total = h("p", { class: "strong", "aria-live": "polite" });
  const draw = () => {
    const hours = (s.byHand * 60 - out.seconds) / 3600 * s.perYear;
    total.textContent = s.byHand > 0 ? t("savesHours", format(Math.max(0, hours), hours < 10 ? 1 : 0)) : t("enterMinutes");
  };
  const minutes = h("input", { id: "by-hand", class: "number", inputmode: "decimal", value: s.byHand || "", placeholder: "60",
    oninput: () => { const x = parseNumber(minutes.value); if (x === null || x >= 0) { s.byHand = x || 0; persist(); draw(); } } });
  const often = h("select", { id: "how-often", value: String(s.perYear), onchange: () => { s.perYear = Number(often.value); persist(); draw(); } },
    [[250, "daily"], [52, "weekly"], [12, "monthly"], [1, "yearly"]].map(([n, key]) => h("option", { value: n }, t(key))));
  draw();
  return h("section", { class: "card stack" }, h("h2", null, t("timeSaved")),
    h("p", { class: "footnote secondary" }, out.seconds < 1.5 ? t("tookMoment") : t("tookSeconds", format(out.seconds, 0))),
    h("div", { class: "row" }, h("div", { class: "field grow" }, h("label", { for: "by-hand", class: "footnote secondary" }, t("minutesByHand")), minutes),
      h("div", { class: "field grow" }, h("label", { for: "how-often", class: "footnote secondary" }, t("howOften")), often)), total);
}

function usage(impact) {
  const rows = impact?.usage?.filter(u => u.before !== u.after).slice(0, 5) || [];
  if (!rows.length) return null;
  const percent = x => `${format(100 * x, 0)}%`;
  return h("section", { class: "card stack" }, h("h2", null, t("usageTitle")),
    rows.map(u => h("div", { class: "stack-tight" }, h("p", { class: "footnote strong" }, u.name), h("div", { class: "bars" },
      bar(t(impact.kind === "today" ? "todayPlan" : "byHandPlan"), u.before, u.before / u.limit, "before", percent(u.before / u.limit)),
      bar(t("bestPlan"), u.after, u.after / u.limit, "after", percent(u.after / u.limit))))));
}

function reading(out, run) {
  const list = (title, items, symbol) => items.length > 0 && h("div", { class: "stack-tight" }, h("h3", null, title),
    h("ul", { class: "points footnote" }, items.map(x => h("li", null, icon(symbol), h("span", null, x)))));
  if (!out.recipe || (run.task.recipe && !out.example)) return null;
  return h("section", { class: "card stack" }, h("h2", null, t("howRead")), out.example && h("p", { class: "footnote secondary" }, t("exampleNote")), out.understanding && h("p", null, out.understanding),
    out.doubt && h("div", { class: "notice warn" }, h("div", null, out.doubt.kind === "today" ? t("doubtToday") : t("doubtIdle", out.doubt.names.join(t("separator"))))),
    out.agreed === false && h("div", { class: "notice warn" }, h("div", null, t("draftsDiffer"))),
    out.agreed && h("p", { class: "footnote" }, t("draftsAgree")),
    out.missed.length > 0 && h("div", { class: "notice warn" }, h("div", null, t("missed", out.missed.join(" ")))),
    out.unfounded.length > 0 && h("div", { class: "notice warn" }, h("div", null, t("unfounded", out.unfounded.join(t("separator"))))),
    out.unused.length > 0 && h("p", { class: "footnote secondary" }, t("unused", out.unused.slice(0, 8).join(t("separator")))),
    // What to check first: every rule that the plan keeps.
    list(t("rulesUsed"), out.rules, "check"),
    list(t("assumed"), out.assumptions, "info"), list(t("pleaseCheck"), out.cautions, "warning"),
    h("details", null, h("summary", { class: "footnote strong" }, t("asRecipe")), h("pre", { class: "code", tabindex: 0 }, out.recipe)));
}

function followUp(run, hooks) {
  const { out } = run;
  const input = h("input", { id: "change", autocomplete: "off", placeholder: t("changePlaceholder"), "aria-label": t("changeTitle") });
  const send = async () => {
    const wish = input.value.trim();
    if (wish && await needsAI(hooks, send)) begin({ goal: `${run.task.goal}\n\n${t("changeWord")}: ${wish}`.trim(), files: run.task.files, answers: run.task.answers, previous: out.recipe, assume: run.task.assume }, hooks);
  };
  return h("section", { class: "card stack" }, h("h2", null, t("changeTitle")),
    // Without the documents, which were too large to keep, only new files can go on from here.
    !run.cut && h("form", { class: "row", onsubmit: event => { event.preventDefault(); send(); } }, input, h("button", { type: "submit", class: "primary" }, t("change2"))),
    h("div", { class: "row" }, button(t("newData"), () => renew({ ...out, goal: run.task.goal }, hooks), { icon: "open" }),
      h("span", { class: "footnote secondary" }, t("newDataText"))));
}

function impossible(out) {
  const changes = out.result.changes || [];
  return h("section", { class: "card stack" }, h("div", { class: "row spread" }, h("h2", null, t("impossibleTitle")), chip("bad", t(out.result.status === "limit" ? "limitStatus" : out.result.status), "warning")),
    h("p", null, out.summary || out.result.explanation.headline),
    changes.length > 0 && h("div", { class: "stack-tight" }, h("h3", null, t("suggestTitle")),
      h("ul", { class: "points" }, changes.map(c => h("li", null, icon("check"), h("span", null, t("changeFromTo", c.constraint, format(c.from), format(c.to))))))));
}

// Choosing an AI: on this computer, Claude, or a server.
export async function chooseAI(refresh, then) {
  const body = h("div", { class: "stack" }, h("p", { class: "secondary" }, "…"));
  const message = h("div", { "aria-live": "polite" });
  let work = null;
  const dialog = sheet(t("aiSetup"), h("div", { class: "stack" }, body, message), { closeLabel: t("close"), onclose: () => { work?.abort(); refresh(); } });
  await loadAI();
  const fail = error => message.replaceChildren(h("div", { class: "notice bad" }, h("div", null, error.message)));
  const done = () => { dialog.close(); then?.(); };
  if (!ai) return body.replaceChildren(h("p", null, t("offline")));
  if (ai.managed) return body.replaceChildren(h("p", null, ai.ready ? t("aiManaged", ai.choice.label) : t("aiNone")));
  const use = async (choice, control) => {
    message.replaceChildren();
    control.disabled = true;
    try { ai = await call("/api/ai", choice); if (ai.ready) done(); } catch (error) { fail(error); }
    control.disabled = false;
  };
  const card = (symbol, title, text, ...rest) => h("section", { class: "option stack-tight" },
    h("div", { class: "row" }, icon(symbol), h("h3", null, title)), h("p", { class: "footnote secondary" }, text), rest);

  const rank = m => ai.local.catalog.findIndex(c => c.recommended && m.path.endsWith(c.id));
  const ready = [...ai.local.models].sort((a, b) => rank(b) - rank(a));
  const best = ai.local.catalog.find(m => m.recommended) || ai.local.catalog.at(-1);
  const gb = x => `${format(x / 1e9, 1)} GB`;
  const which = h("select", { id: "local-model", "aria-label": t("aiModel") },
    ready.map(m => h("option", { value: `file:${m.path}` }, `${m.title} (${gb(m.size)})`)),
    ai.local.catalog.filter(m => !m.ready).map(m => h("option", { value: `get:${m.id}`, selected: !ready.length && m === best }, t("aiDownload", m.title, gb(m.size)))));
  if (ai.choice.kind === "local" && ready.some(m => m.path === ai.choice.model)) which.value = `file:${ai.choice.model}`;
  const bar = h("progress", { max: 1, value: 0, hidden: true, "aria-label": t("downloading") });
  const share = h("span", { class: "footnote secondary number" });
  const local = button(t("aiUse"), async () => {
    const [action, value] = [which.value.slice(0, which.value.indexOf(":")), which.value.slice(which.value.indexOf(":") + 1)];
    if (action === "file") return use({ kind: "local", model: value }, local);
    message.replaceChildren();
    local.disabled = true; bar.hidden = false;
    work = new AbortController();
    try {
      ai = await stream("/api/ai/download", { id: value }, work.signal, (type, d) => { if (type === "progress") { bar.value = d.done / d.size; share.textContent = `${gb(d.done)} / ${gb(d.size)}`; } });
      done();
    } catch (error) { if (error.name !== "AbortError") fail(error); }
    local.disabled = false; bar.hidden = true; share.textContent = "";
    return undefined;
  }, { class: "primary" });

  const key = h("input", { id: "claude-key", type: "password", autocomplete: "off", placeholder: ai.claude.ready ? t("aiKeyKept") : "sk-ant-…" });
  const claudeModel = h("select", { id: "claude-model", "aria-label": t("aiModel"), value: ai.choice.kind === "claude" ? ai.choice.model : "claude-opus-5-6" },
    Object.entries(ai.claude.models).map(([id, name]) => h("option", { value: id }, name)));
  const claude = button(t("aiUse"), () => use({ kind: "claude", model: claudeModel.value, ...(key.value.trim() ? { key: key.value.trim() } : {}) }, claude));

  const url = h("input", { id: "server-url", placeholder: "https://…/v1", value: ai.choice.kind === "server" ? ai.choice.url : ai.servers[0]?.url || "" });
  const model = h("input", { id: "server-model", list: "server-models", value: ai.choice.kind === "server" ? ai.choice.model : ai.servers[0]?.models[0] || "" });
  const secret = h("input", { id: "server-key", type: "password", autocomplete: "off" });
  const server = button(t("aiUse"), () => use({ kind: "server", url: url.value.trim(), model: model.value.trim(), ...(secret.value.trim() ? { key: secret.value.trim() } : {}) }, server));
  const labelled = (input, text) => h("div", { class: "field" }, h("label", { for: input.id, class: "footnote secondary" }, text), input);

  body.replaceChildren(
    card("lock", t("aiLocal"), t("aiLocalText"), ai.local.supported || ready.length
      ? h("div", { class: "row" }, h("div", { class: "grow" }, which), local) : h("p", { class: "footnote" }, t("aiLocalNone")), h("div", { class: "row" }, bar, share)),
    card("cloud", "Claude", t("aiClaudeText"), labelled(key, t("aiKey")), h("div", { class: "row" }, h("div", { class: "grow" }, claudeModel), claude)),
    h("details", { class: "option", open: ai.choice.kind === "server" || ai.servers.length > 0 }, h("summary", { class: "strong" }, t("aiServer")),
      h("div", { class: "stack-tight" }, h("p", { class: "footnote secondary" }, ai.servers.length ? t("aiFound", ai.servers.map(x => x.name).join(t("separator"))) : t("aiServerText")),
        labelled(url, "URL"), labelled(model, t("aiModel")), h("datalist", { id: "server-models" }, ai.servers.flatMap(x => x.models).map(x => h("option", { value: x }))),
        labelled(secret, t("aiKeyOptional")), h("div", { class: "row" }, server))),
    h("button", { type: "button", class: "plain", onclick: () => { dialog.close(); withAI({ load: x => document.dispatchEvent(new CustomEvent("load-model", { detail: x })) }); } }, t("aiPasteInstead")));
  return undefined;
}
