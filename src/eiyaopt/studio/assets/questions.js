// What people ask once they have a plan. Every answer is a plan that can replace the current one.
import { button, h, icon, segmented, sheet, toast } from "./dom.js";
import { call } from "./api.js";
import { curveChart } from "./charts.js";
import { format, parseNumber, said, t } from "./i18n.js";
import { persist, state } from "./store.js";

const signed = x => `${x > 0 ? "+" : ""}${format(x)}`;
const slim = ({ explanation, constraints, model, advice, calendar, ...result }) => result;
const waiting = () => h("div", { class: "empty" }, icon("busy", "busy"), h("p", null, t("solving")));
const share = x => `${format(100 * x, 0)}%`;

export function changesText(changes) {
  if (!changes.length) return t("nothingChanges");
  return changes.slice(0, 5).map(c => `${c.name} ${format(c.from)} → ${format(c.to)}`).join(t("separator"))
    + (changes.length > 5 ? t("separator") + t("moreChanges", changes.length - 5) : "");
}
const between = (a, b) => Object.keys(b).filter(k => Math.abs((a[k] ?? 0) - b[k]) > 1e-6)
  .map(k => ({ name: k, from: a[k] ?? 0, to: b[k] }));

// A sheet that asks the solver, shows that it is busy, and then what came back.
// With takes, a button at the foot takes over the plan that was offered last.
function ask(title, intro, load, show, hooks, { takes = false } = {}) {
  const body = h("div", { class: "stack" });
  let offered = null;
  const take = takes && button(t("takePlan"), () => { dialog.close(); hooks.adopt(offered); }, { class: "primary", disabled: true });
  const dialog = sheet(title, h("div", { class: "stack" }, intro && h("p", { class: "secondary" }, intro), body),
    { closeLabel: t("close"), actions: takes ? [take] : [] });
  const offer = values => { offered = values; take.disabled = !values; };
  let ticket = 0;
  async function run(...options) {
    const mine = ++ticket;
    if (takes) offer(null);
    body.replaceChildren(waiting());
    try {
      const answer = await load(...options);
      if (mine === ticket) body.replaceChildren(...[show(answer, { dialog, run, hooks, options, offer })].flat(Infinity).filter(Boolean));
    } catch (error) {
      if (mine === ticket) body.replaceChildren(h("div", { class: "notice bad" }, h("div", null, said(error.message))));
    }
  }
  return { dialog, run };
}

// A curve with a slider that runs in the same direction. Each position is a plan, and
// describe says what it means.
function explorer(plans, { x, y, start, describe, offer, slider }) {
  const points = [...plans].sort((a, b) => a.x - b.x);
  const text = h("div", { class: "stack-tight", "aria-live": "polite" });
  const chart = curveChart({ points: points.map(q => [q.x, q.y]), xLabel: x, yLabel: y, onchoose: i => { range.value = i; choose(i); } });
  const first = Math.max(0, points.indexOf(start));
  const range = h("input", { type: "range", min: 0, max: points.length - 1, step: 1, value: first, "aria-label": slider,
    oninput: () => choose(range.valueAsNumber) });
  function choose(i) {
    chart.choose(i);
    offer(points[i].values);
    range.setAttribute("aria-valuetext", `${x} ${format(points[i].x)}, ${y} ${format(points[i].y)}`);
    text.replaceChildren(...[describe(points[i])].flat().filter(Boolean));
  }
  choose(first);
  return [chart.node, range, text];
}

const fact = (label, value) => h("div", { class: "row spread" }, h("span", { class: "secondary" }, label), h("span", { class: "strong number" }, value));

export function tradeoff(r, model, hooks) {
  const goals = [...(model.goals || []).map(g => g.name), ...model.constraints.map(c => c.name)].slice(0, 60);
  const pick = h("select", { id: "second-goal", onchange: () => page.run(pick.value) }, goals.map(name => h("option", { value: name }, name)));
  const page = ask(t("tradeoffTitle"), null, goal => call("/api/tradeoff", { model, goal, points: 9 }),
    (out, { offer }) => {
      const points = out.points.map(q => ({ ...q, x: q.other, y: q.value }));
      if (points.length < 2) return h("p", null, t("noTradeoff"));
      const best = points[0];
      return explorer(points, {
        x: out.second.name, y: t("value"), start: points[out.balance ?? 0], slider: t("tradeoffTitle"), offer,
        describe: q => [fact(t("value"), `${format(q.y)} (${signed(q.y - best.y)})`), fact(out.second.name, `${format(q.x)} (${signed(q.x - best.x)})`),
          q === points[out.balance] && h("p", { class: "footnote" }, t("balanced")),
          h("p", { class: "footnote secondary" }, changesText(between(r.values, q.values)))],
      });
    }, hooks, { takes: true });
  page.dialog.querySelector(".sheet-body > .stack").prepend(
    h("p", { class: "secondary" }, t("tradeoffText")), h("div", { class: "field" }, h("label", { for: "second-goal" }, t("secondGoal")), pick));
  page.run(goals[0]);
}

export function safety(r, model, hooks) {
  const levels = [[0.05, "5%"], [0.1, "10%"], [0.2, "20%"]];
  const page = ask(t("safetyTitle"), t("safetyText"), spread => call("/api/safety", { model, spread, values: r.values }),
    (out, { run, offer, options: [spread] }) => {
      const points = out.levels.filter(q => q.value !== null).map(q => ({ ...q, x: 100 * q.sure, y: q.value }));
      const [weak] = out.now.limits;
      const at = points.find(q => q.sure >= 0.95) || points[0];
      return [segmented(t("spread"), levels, spread, run),
        h("div", { class: `notice ${out.now.safe > 0.9 ? "good" : "warn"}` }, h("div", null,
          h("p", { class: "strong" }, t("survives", share(out.now.safe))),
          weak && h("p", null, t("weakest", weak.name, share(weak.fails))))),
        points.length < 2 ? h("p", null, t("noSafety")) : explorer(points, {
          x: t("sureness"), y: t("value"), start: at, slider: t("sureness"), offer,
          describe: q => [fact(t("value"), `${format(q.y)} (${signed(q.y - r.objective)})`), fact(t("allHold"), share(q.safe)),
            h("p", { class: "footnote secondary" }, changesText(between(r.values, q.values)))],
        })];
    }, hooks, { takes: true });
  page.run(0.1);
}

export function others(r, model, hooks) {
  ask(t("othersTitle"), t("othersText"), () => call("/api/alternatives", { model, result: slim(r) }), (plans, { dialog }) =>
    plans.length ? plans.map((p, i) => h("div", { class: "notice" }, h("div", { class: "stack-tight" },
      h("div", { class: "row spread" }, h("span", { class: "strong" }, t("plan", i + 1)),
        h("span", { class: "strong" }, t("change", format(p.objective), signed(p.objective - r.objective)))),
      h("p", null, changesText(p.changes)),
      h("div", { class: "row" }, button(t("takePlan"), () => { dialog.close(); hooks.adopt(p.values); }))))) : h("p", null, t("noOthers")),
  hooks).run();
}

export function whyNot(name, r, model, hooks) {
  const kind = model.variables.find(v => v.name === name)?.kind;
  const now = r.values[name] ?? 0;
  const wish = h("input", { id: "wish", class: "number", inputmode: "decimal", value: String(kind === "binary" ? 1 - Math.round(now) : now + 1), autocomplete: "off" });
  const page = ask(t("whyTitle", name), null, value => call("/api/why", { model, result: slim(r), name, value, lang: document.documentElement.lang }),
    (out, { dialog }) => [
      h("div", { class: `notice ${out.possible === false ? "bad" : ""}` }, h("div", null, h("p", { class: "strong" }, out.text),
        out.possible && out.changes.length > 0 && h("p", null, `${t("alsoChanges")} ${changesText(out.changes)}`))),
      out.possible && h("div", { class: "row" }, button(t("takePlan"), () => { dialog.close(); hooks.adopt(out.values); }))], hooks);
  const go = () => {
    const x = parseNumber(wish.value);
    if (x === null || Number.isNaN(x)) return toast(t("badNumber"));
    return page.run(x);
  };
  page.dialog.querySelector(".sheet-body > .stack").prepend(h("form", { class: "field", onsubmit: event => { event.preventDefault(); go(); } },
    h("label", { for: "wish" }, t("whyWish", format(now))), h("div", { class: "row" }, wish, button(t("whyAsk"), go))));
  if (kind === "binary") go(); else wish.select();
}

// The plan that people work with. Later plans are compared with it.
export function pin(r, model) {
  state.pinned = { name: model.name, values: r.values, at: Date.now() };
  persist();
  toast(t("pinnedNote"));
}
export function pinned(r, model, hooks) {
  const old = state.pinned;
  if (!old || old.name !== model.name) return null;
  const changes = between(Object.fromEntries(Object.keys(r.values).map(k => [k, old.values[k] ?? 0])), r.values);
  if (!changes.length) return h("p", { class: "footnote secondary row" }, icon("check"), t("inUse"));
  return h("div", { class: "notice" }, h("div", null, h("p", { class: "strong" }, t("differs", changes.length)), h("p", null, changesText(changes))),
    button(t("stayClose"), () => stayClose(old.values, model, hooks)));
}
function stayClose(old, model, hooks) {
  const known = Object.fromEntries(model.variables.map(v => [v.name, old[v.name] ?? 0]));
  ask(t("closeTitle"), t("closeText"), () => call("/api/replan", { model, old: known, curve: true }), (out, { offer }) => {
    const points = out.points.map(q => ({ ...q, x: q.changes.length, y: q.value }));
    const best = points[0].y;
    const near = points.findLast(q => Math.abs(q.y - best) <= 0.02 * Math.abs(best));
    return explorer(points, {
      x: t("changesCount"), y: t("value"), start: near || points[0], slider: t("changesCount"), offer,
      describe: q => [fact(t("value"), `${format(q.y)} (${signed(q.y - best)})`), fact(t("changesCount"), format(q.x)),
        h("p", { class: "footnote secondary" }, changesText(q.changes))],
    });
  }, hooks, { takes: true }).run();
}

export function questions(r, model, hooks) {
  const item = (symbol, title, text, run) => h("li", null, h("button", { type: "button", onclick: run }, icon(symbol),
    h("span", { class: "grow" }, h("span", { class: "strong" }, title), h("span", { class: "footnote secondary" }, text)), icon("chevron")));
  const limits = model.constraints.length > 0;
  // Counting has no error: a + b <= 1 needs no reserve.
  const estimates = model.constraints.some(c => c.op !== "==" && [...Object.values(c.terms), c.rhs].some(x => ![0, 1].includes(Math.abs(x))));
  return h("section", { class: "stack-tight", "aria-label": t("askMore") }, h("h3", null, t("askMore")), h("ul", { class: "list" },
    (limits || model.goals?.length > 0) && item("balance", t("tradeoffTitle"), t("tradeoffShort"), () => tradeoff(r, model, hooks)),
    estimates && item("shield", t("safetyTitle"), t("safetyShort"), () => safety(r, model, hooks)),
    !model.quadratic?.length && item("sparkle", t("others"), t("othersShort"), () => others(r, model, hooks))));
}
