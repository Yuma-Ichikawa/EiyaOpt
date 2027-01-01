import { language, t } from "./i18n.js";
import { call } from "./api.js";

const KEY = "eiyaopt-studio";
const defaults = {
  settings: { theme: "system", lang: "", auto: true, time_limit: 30, threads: 0, engine: "auto", picture: "auto", byHand: 0, perYear: 52, updates: false },
  recents: [], plans: [], scenarios: [], recipes: [], current: null, currentId: null, collapsed: false, pinned: null, asList: false,
};
const KEPT = Object.keys(defaults);
const newId = () => crypto.randomUUID?.() ?? `${Date.now()}-${Math.random()}`; // plain HTTP has no randomUUID

function merged(saved) {
  const all = { ...defaults, ...saved, settings: { ...defaults.settings, ...saved?.settings } };
  all.recents = all.recents.map(x => ({ id: newId(), ...x })); // entries of earlier versions have no id
  return all;
}
function load() {
  try {
    return merged(JSON.parse(localStorage.getItem(KEY)));
  } catch {
    return merged(null);
  }
}

export const state = {
  ...load(),
  route: "home", view: "table", tab: "answer", plan: null, untouched: false,
  result: null, stale: false, run: null, info: null, source: null, sourceError: "",
};
const past = [];
const future = [];

// The window of the app has a new address at every start, and with it an empty browser store.
// There, the same data lives in a file.
let inFile = false;
export async function openFileStore() {
  inFile = true;
  const { content } = await call("/api/desktop/state").catch(() => ({ content: null }));
  if (content) { try { Object.assign(state, merged(JSON.parse(content))); } catch { /* start fresh */ } }
}
let writing = false, waiting = null;
async function toFile(content) {
  if (writing) { waiting = content; return; }
  writing = true;
  await call("/api/desktop/state", { content }).catch(() => {});
  writing = false;
  if (waiting !== null) { const next = waiting; waiting = null; toFile(next); }
}

export function persist() {
  const small = x => x && JSON.stringify(x).length < 400_000;
  const data = Object.fromEntries(KEPT.map(key => [key, state[key]]));
  data.scenarios = data.scenarios.filter(x => small(x.model));
  data.recents = data.recents.filter(x => small(x.model));
  data.plans = data.plans.filter(small);
  if (!small(data.current)) data.current = null;
  if (inFile) { toFile(JSON.stringify(data)); return; }
  for (;;) {
    try {
      localStorage.setItem(KEY, JSON.stringify(data));
      return;
    } catch {
      // The store of a browser is small. The oldest work makes room for the newest.
      if (data.recents.length + data.plans.length < 2) return;
      if (data.plans.length > data.recents.length) data.plans.pop(); else data.recents.pop();
    }
  }
}

export const blank = () => {
  const [item, limit] = [`${t("newItem")}1`, `${t("newLimit")}1`];
  const taken = new Set(state.recents.map(x => x.model.name));
  let name = t("untitled");
  for (let i = 2; taken.has(name); i += 1) name = `${t("untitled")} ${i}`;
  return {
    name, sense: "max", offset: 0, quadratic: [], objective: { [item]: 1 },
    variables: [{ name: item, kind: "continuous", lb: 0, ub: null }],
    constraints: [{ name: limit, terms: { [item]: 1 }, op: "<=", rhs: 10 }],
  };
};

// Work is kept by identity, not by name: a fresh example never replaces one that was edited.
export function remember(found = null) {
  const model = state.current;
  if (!model || state.untouched) return;
  const old = state.recents.find(x => x.id === state.currentId);
  // The value in the list belongs to the model beside it. After an edit there is none until it is solved.
  const same = old && JSON.stringify(old.model) === JSON.stringify(model);
  const entry = { ...(same && old), id: state.currentId, model, at: Date.now(), ...found };
  state.recents = [entry, ...state.recents.filter(x => x !== old)].slice(0, 12);
  persist();
}
export function rememberPlan(run) {
  const { task, read, out } = run;
  run.id ??= newId();
  // Large documents are not stored. Without them the plan can be read, and repeated with new files.
  const cut = JSON.stringify(task.files).length > 200_000;
  const kept = { id: run.id, at: Date.now(), task: cut ? { ...task, files: [] } : task, read, out, cut };
  state.plans = [kept, ...state.plans.filter(x => x.id !== run.id)].slice(0, 6);
  persist();
}
// Everything that was worked on, newest first.
export const history = () => [
  ...state.recents.map(x => ({ kind: "model", title: x.model.name, ...x })),
  ...state.plans.map(x => ({ kind: "plan", title: x.out.title || t("plan"), ...x })),
].sort((a, b) => b.at - a.at);
export function forget({ kind, id }) {
  const key = kind === "plan" ? "plans" : "recents";
  const before = state[key];
  state[key] = before.filter(x => x.id !== id);
  if (id === state.plan?.id) state.plan = null;
  if (id === state.currentId) { state.current = null; state.currentId = null; state.result = null; }
  persist();
  return () => { state[key] = before; persist(); };
}

// Replace the current model. History holds whole models because edits share structure.
// A fresh model starts its own history. With an id it continues work that was kept.
export function change(model, { fresh = false, id = null, untouched = false } = {}) {
  if (state.current && !fresh) {
    past.push(state.current);
    if (past.length > 200) past.shift();
  }
  if (fresh) {
    past.length = 0;
    const text = JSON.stringify(model);
    state.currentId = id || state.recents.find(x => JSON.stringify(x.model) === text)?.id || newId();
    state.result = null;
  }
  state.untouched = untouched;
  future.length = 0;
  state.current = model;
  state.source = null;
  state.sourceError = "";
  if (state.result) state.stale = true;
  remember();
}
export const canUndo = () => past.length > 0;
export const canRedo = () => future.length > 0;
export function travel(back) {
  const [source, target] = back ? [past, future] : [future, past];
  if (!source.length) return false;
  target.push(state.current);
  state.current = source.pop();
  state.source = null;
  state.sourceError = "";
  state.stale = Boolean(state.result);
  remember();
  return true;
}
// A result without what the server derived from it, to send it back with a question.
export const slim = ({ explanation, constraints, model, advice, calendar, picture, ...result }) => result;
// Models with functions are edited as formulas.
export const isCurved = m => Boolean(m?.definitions?.length);
export const decisionsOf = m => {
  const defined = new Set((m.definitions || []).map(d => d.variable));
  return m.variables.filter(v => !defined.has(v.name));
};
export const isSmall = m => m.variables.length * (m.constraints.length + 4) <= 2500;
// English unless the person has chosen Japanese.
export const initialLanguage = () => state.settings.lang || "en";
export const currentLanguage = language;
