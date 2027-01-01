// Small DOM helpers. All text goes through text nodes, so names from files stay inert.
const SVG = "http://www.w3.org/2000/svg";

const PATHS = {
  plan: "M12 4l1.8 5.2L19 11l-5.2 1.8L12 18l-1.8-5.2L5 11l5.2-1.8zM19 16v4M17 18h4",
  lock: "M6 11h12v9H6zM8.5 11V8a3.5 3.5 0 0 1 7 0v3",
  cloud: "M7 18a4 4 0 0 1-.5-8A5.5 5.5 0 0 1 17 9.5a4.3 4.3 0 0 1 0 8.500z",
  table: "M4 5h16v14H4zM4 10h16M4 14.5h16M10 5v14",
  home: "M4 11 12 4l8 7M6 9.5V20h4.5v-5h3v5H18V9.5",
  model: "M4 5h16v14H4zM4 10h16M4 14.5h16M10 10v9",
  compare: "M5 20V10M12 20V4M19 20v-7",
  connect: "M9 7V3M15 7V3M7 7h10v5a5 5 0 0 1-10 0zM12 17v4",
  settings: "M4 7h9M17 7h3M4 17h3M11 17h9M15 9a2 2 0 1 0 0-4 2 2 0 0 0 0 4M9 19a2 2 0 1 0 0-4 2 2 0 0 0 0 4",
  play: "M7 5l12 7-12 7z",
  stop: "M7 7h10v10H7z",
  plus: "M12 5v14M5 12h14",
  close: "M6 6l12 12M18 6 6 18",
  undo: "M8 5 4 9l4 4M4 9h10a5 5 0 0 1 0 10h-3",
  redo: "m16 5 4 4-4 4M20 9H10a5 5 0 0 0 0 10h3",
  share: "M12 15V4M8 8l4-4 4 4M6 12H5v8h14v-8h-1",
  open: "M4 19V6h5l2 2h9v11z",
  save: "M12 4v11M8 11l4 4 4-4M5 15v5h14v-5",
  sparkle: "M12 4l1.8 5.2L19 11l-5.2 1.8L12 18l-1.8-5.2L5 11l5.2-1.8zM19 16v4M17 18h4",
  search: "M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14M20 20l-4-4",
  help: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18M9.5 9.5a2.5 2.5 0 1 1 3.6 2.2c-.8.4-1.1.9-1.1 1.8M12 17v.01",
  sidebar: "M4 5h16v14H4zM9 5v14",
  copy: "M9 9h11v11H9zM5 15H4V4h11v1",
  check: "m5 13 4 4L19 7",
  chevron: "m10 7 5 5-5 5",
  balance: "M12 5v14M8 19h8M5 8h14M5 8l-2.500 6h5zM19 8l-2.500 6h5z",
  shield: "M12 4l7 2.500v5c0 4-3 7-7 8.500-4-1.500-7-4.500-7-8.500v-5zM9 12l2 2 4-4",
  pin: "M9 4h6l-1 6 3 3H7l3-3zM12 13v7",
  bell: "M6 16v-5a6 6 0 0 1 12 0v5l1.500 2h-15zM10 20h4",
  warning: "M12 4 3 19h18zM12 10v4M12 16.5v.01",
  info: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18M12 11v5M12 8v.01",
  error: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18M9 9l6 6M15 9l-6 6",
  busy: "M12 3a9 9 0 1 0 9 9",
  trash: "M5 7h14M10 4h4M7 7l1 13h8l1-13M10 11v5M14 11v5",
  camera: "M4 8h4l2-3h4l2 3h4v11H4zM12 16.5a3 3 0 1 0 0-6 3 3 0 0 0 0 6",
  globe: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18M3 12h18M12 3c5 5 5 13 0 18M12 3c-5 5-5 13 0 18",
  expand: "M14 5h5v5M19 5l-6 6M10 19H5v-5M5 19l6-6",
  more: "M6 12v.01M12 12v.01M18 12v.01",
  factory: "M4 20V10l5 3v-3l5 3V5h5v15zM8 16.5v.01M12 16.5v.01M16 16.5v.01",
  box: "M4 8l8-4 8 4v8l-8 4-8-4zM4 8l8 4 8-4M12 12v8",
  tag: "M4 12V4h8l8 8-8 8zM8.500 8.500v.01",
  bag: "M6 8h12l1 12H5zM9 8a3 3 0 0 1 6 0",
  people: "M9 11a3 3 0 1 0 0-6 3 3 0 0 0 0 6M3.5 19a5.5 5.5 0 0 1 11 0M16 11a2.5 2.5 0 1 0 0-5M17 14a5 5 0 0 1 3.5 5",
  truck: "M3 7h11v9H3zM14 10h4l3 3v3h-7M7.5 19a2 2 0 1 0 0-4 2 2 0 0 0 0 4M17 19a2 2 0 1 0 0-4 2 2 0 0 0 0 4",
  drop: "M12 4c4 5 6 7.5 6 10.5a6 6 0 0 1-12 0C6 11.5 8 9 12 4z",
  building: "M6 20V4h12v16M3 20h18M10 8v.01M14 8v.01M10 12v.01M14 12v.01M10.5 20v-4h3v4",
  calendar: "M4 6h16v14H4zM4 10h16M8 4v4M16 4v4",
  chart: "M4 4v16h16M7 15l4-4 3 2 5-6",
};

export function icon(name, className = "") {
  const svg = document.createElementNS(SVG, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("class", `icon ${className}`.trim());
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(SVG, "path");
  path.setAttribute("d", PATHS[name] || PATHS.info);
  const attributes = {
    fill: name === "play" || name === "stop" ? "currentColor" : "none",
    stroke: "currentColor",
    "stroke-width": name === "more" ? "2.5" : "1.7",
    "stroke-linecap": "round",
    "stroke-linejoin": "round",
  };
  for (const [key, value] of Object.entries(attributes)) path.setAttribute(key, value);
  svg.append(path);
  return svg;
}

export function logo() {
  const svg = document.createElementNS(SVG, "svg");
  svg.setAttribute("viewBox", "0 0 36 36");
  svg.setAttribute("class", "icon");
  svg.setAttribute("aria-hidden", "true");
  for (const [fill, d] of [
    ["#7276ff", "M10 3H35L29 10H5Z"],
    ["#4548ef", "M8 14H29L23 21H3Z"],
    ["#2427ae", "M6 25H27L21 32H1Z"],
  ]) {
    const path = document.createElementNS(SVG, "path");
    path.setAttribute("fill", fill);
    path.setAttribute("d", d);
    svg.append(path);
  }
  return svg;
}

function apply(node, props) {
  for (const [key, value] of Object.entries(props || {})) {
    if (value === undefined || value === null || value === false) continue;
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key === "value" || key === "checked" || key === "selected") node[key] = value;
    else node.setAttribute(key, value === true ? "" : value);
  }
}

function fill(node, children) {
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

export function h(tag, props, ...children) {
  const node = document.createElement(tag);
  fill(node, children);
  apply(node, props); // after the children, so a select finds its options
  return node;
}

export function s(tag, props, ...children) {
  const node = document.createElementNS(SVG, tag);
  apply(node, props);
  return fill(node, children);
}

export const button = (label, onclick, { icon: name, ...props } = {}) =>
  h("button", { type: "button", onclick, ...props }, name && icon(name), label && h("span", null, label));

export const iconButton = (name, label, onclick, props = {}) =>
  h("button", {
    type: "button", onclick, "aria-label": label, title: label, ...props,
    class: `icon-button ${props.class || ""}`.trim(),
  }, icon(name));

export function segmented(label, options, current, choose) {
  return h("div", { class: "segmented", role: "group", "aria-label": label },
    options.map(([value, text]) => h("button", {
      type: "button", "aria-pressed": String(value === current), onclick: () => choose(value),
    }, text)));
}

export const chip = (tone, text, name) => h("span", { class: `chip ${tone}` }, name && icon(name), text);

export function toast(message, action) {
  const box = document.getElementById("toasts");
  const node = h("div", { class: "toast" }, message,
    action && h("button", { type: "button", onclick: () => { node.remove(); action.run(); } }, action.label));
  box.replaceChildren(node);
  setTimeout(() => node.remove(), action ? 8000 : 4000);
}

export function sheet(title, body, { actions = [], closeLabel, onclose, class: kind = null } = {}) {
  const heading = h("h2", { id: "sheet-title" }, title);
  const dialog = h("dialog", { "aria-labelledby": "sheet-title", class: kind },
    h("div", { class: "sheet-head" }, heading, iconButton("close", closeLabel, () => dialog.close())),
    h("div", { class: "sheet-body" }, body),
    actions.length ? h("div", { class: "sheet-foot" }, actions) : null);
  dialog.addEventListener("close", () => { dialog.remove(); onclose?.(); });
  dialog.addEventListener("click", event => { if (event.target === dialog) dialog.close(); });
  document.body.append(dialog);
  dialog.showModal();
  return dialog;
}

export function menu(anchor, items) {
  const node = h("div", { class: "menu", role: "menu", popover: "auto" },
    items.map(([label, run, name]) => h("button", {
      type: "button", role: "menuitem", onclick: () => { node.hidePopover(); run(); },
    }, name && icon(name), label)));
  document.body.append(node);
  node.showPopover();
  const at = anchor.getBoundingClientRect();
  const size = node.getBoundingClientRect();
  node.style.left = `${Math.max(8, Math.min(at.left, innerWidth - size.width - 8))}px`;
  node.style.top = `${at.bottom + size.height + 12 > innerHeight ? Math.max(8, at.top - size.height - 4) : at.bottom + 4}px`;
  const buttons = [...node.querySelectorAll("button")];
  buttons[0]?.focus();
  node.addEventListener("keydown", event => {
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (!step) return;
    event.preventDefault();
    const next = (buttons.indexOf(document.activeElement) + step + buttons.length) % buttons.length;
    buttons[next].focus();
  });
  node.addEventListener("toggle", event => {
    if (event.newState === "closed") { node.remove(); anchor.focus?.(); }
  });
}
