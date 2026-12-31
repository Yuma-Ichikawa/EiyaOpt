// The look of a proven answer: the えいや！ seal, the certainty gauge and the leap on the home page.
import { h, s } from "./dom.js";
import { t } from "./i18n.js";

const still = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

// えいや！ fills a square seal, read down and then to the left. The outlines come from the font
// Shippori Mincho (SIL Open Font License), so it looks the same on every system.
export const seal = (label, className = "") => h("span", { class: `seal ${className}`.trim(), role: "img", "aria-label": label, title: label },
  h("img", { src: "/assets/seal.svg", alt: "", width: 56, height: 56 }));

// How much of the way to the theoretical limit is certain. A proven answer closes the ring.
export function gauge(share, label) {
  const shown = Math.max(0, Math.min(1, share));
  return h("span", { class: "gauge", role: "img", "aria-label": label, title: label },
    s("svg", { viewBox: "0 0 44 44", "aria-hidden": "true" },
      s("circle", { class: "gauge-track", cx: 22, cy: 22, r: 18 }),
      s("circle", { class: "gauge-value", cx: 22, cy: 22, r: 18, pathLength: 100, "stroke-dasharray": `${100 * shown} 100` })),
    h("span", { "aria-hidden": "true" }, `${Math.floor(100 * shown)}`));
}

// Run a number up to its new value. Assistive technology reads the final text only.
let shownValue = null;
export function countTo(node, value, write) {
  const from = shownValue;
  shownValue = value;
  node.textContent = write(value);
  if (from === null || from === value || still() || document.hidden) return node;
  const started = performance.now();
  const step = now => {
    const p = Math.min(1, (now - started) / 420);
    const eased = 1 - (1 - p) ** 4;
    node.textContent = p < 1 ? write(Math.round(from + (value - from) * eased)) : write(value);
    if (p < 1 && node.isConnected) requestAnimationFrame(step);
  };
  if (Math.abs(from) + Math.abs(value) > 20) requestAnimationFrame(step);
  return node;
}

const LAND = "M0 250C40 246 60 200 104 196S160 236 206 232 262 176 306 136 352 74 392 74 440 128 480 142";
const LEAP = "M104 196C150 60 300 -10 392 74";

// A guess rests on the small hill. One leap takes it to the top, where the proof is stamped.
let leapt = false;
export function leap() {
  const moving = !still() && !leapt;
  leapt = true;
  const ball = s("circle", { class: "leap-ball", r: 9 });
  if (moving) ball.append(s("animateMotion", { path: LEAP, dur: "1.5s", begin: "0.5s", fill: "freeze", calcMode: "spline", keyTimes: "0;1", keySplines: "0.5 0 0.3 1" }));
  if (moving) ball.setAttribute("transform", "translate(0 0)");
  const candidates = [[28, 266], [176, 252], [224, 246], [262, 204], [300, 172], [330, 140], [446, 150], [470, 168], [366, 150]];
  const node = h("div", { class: `leap ${moving ? "moving" : ""}`, "aria-hidden": "true" },
    s("svg", { viewBox: "0 0 480 288" },
      s("path", { class: "leap-land", d: `${LAND}V288H0Z` }),
      s("path", { class: "leap-ridge", d: LAND }),
      candidates.map(([cx, cy]) => s("circle", { class: "leap-candidate", cx, cy, r: 3 })),
      s("path", { class: "leap-arc", d: LEAP, pathLength: 1 }),
      s("circle", { class: "leap-start", cx: 104, cy: 196, r: 5 }),
      s("circle", { class: "leap-ring", cx: 392, cy: 74, r: 9 }),
      moving ? ball : s("circle", { class: "leap-ball", cx: 392, cy: 74, r: 9 })),
    h("span", { class: "leap-from" }, t("leapFrom")), h("span", { class: "leap-to" }, t("leapTo")),
    seal(t("proven"), "stamp"));
  if (moving) requestAnimationFrame(() => node.querySelector("animateMotion")?.setAttribute("begin", `${(node.querySelector("svg").getCurrentTime() + 0.5).toFixed(2)}s`));
  return node;
}
