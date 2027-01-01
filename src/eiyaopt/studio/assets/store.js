import { language, t } from "./i18n.js";

const KEY = "eiyaopt-studio";
const defaults = {
  settings: { theme: "system", lang: "", auto: true, time_limit: 30, threads: 0, engine: "auto", picture: "auto", byHand: 0, perYear: 52 },
  recents: [], scenarios: [], recipes: [], current: null, collapsed: false, pinned: null, asList: false,
};

function load() {
  try {
    const saved = JSON.parse(localStorage.getItem(KEY)) || {};
    return { ...defaults, ...saved, settings: { ...defaults.settings, ...saved.settings } };
  } catch {
    return structuredClone(defaults);
  }
}

export const state = {
  ...load(),
  route: "home", view: "table", tab: "answer", plan: null,
  result: null, stale: false, run: null, info: null, source: null, sourceError: "",
};
const past = [];
const future = [];

export function persist() {
  const { settings, recents, scenarios, recipes, current, collapsed, pinned, asList } = state;
  const small = m => m && JSON.stringify(m).length < 400_000;
  const data = {
    settings, collapsed, recipes, pinned, asList, scenarios: scenarios.filter(x => small(x.model)),
    recents: recents.filter(x => small(x.model)), current: small(current) ? current : null,
  };
  try {
    localStorage.setItem(KEY, JSON.stringify(data));
  } catch {
    // Storage is full or blocked. The session continues without autosave.
  }
}

export const blank = () => ({
  name: t("untitled"), sense: "max", offset: 0, quadratic: [], objective: { x: 1 },
  variables: [{ name: "x", kind: "continuous", lb: 0, ub: null }],
  constraints: [{ name: "c1", terms: { x: 1 }, op: "<=", rhs: 10 }],
});

export function remember() {
  const model = state.current;
  if (!model) return;
  state.recents = [{ model, at: Date.now() }, ...state.recents.filter(x => x.model.name !== model.name)].slice(0, 8);
  persist();
}

// Replace the current model. History holds whole models because edits share structure.
export function change(model, { fresh = false } = {}) {
  if (state.current && !fresh) {
    past.push(state.current);
    if (past.length > 200) past.shift();
  }
  if (fresh) past.length = 0;
  future.length = 0;
  state.current = model;
  state.source = null;
  state.sourceError = "";
  if (state.result) state.stale = true;
  if (fresh) state.result = null;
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
