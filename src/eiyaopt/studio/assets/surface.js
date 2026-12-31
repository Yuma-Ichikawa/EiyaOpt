// The objective as ground to walk on: two decisions across, the value as height.
//
// A canvas is enough here. Tiles are painted from back to front, and the pointer or the arrow
// keys turn the picture. Ground outside of the limits is dim, and a pin marks the best plan.
import { call } from "./api.js";
import { h } from "./dom.js";
import { format, t } from "./i18n.js";
import { decisionsOf } from "./store.js";

const LINES = 16;
const AROUND = [[0, 0], [1, 0], [1, 1], [0, 1]];
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
const mix = (a, b, p) => a.map((v, i) => v + (b[i] - v) * p);
const css = (c, alpha = 1) => `rgb(${c.map(v => Math.round(v)).join(" ")} / ${alpha})`;

function token(name) {
  const hex = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16));
}

// Heights between 0 and 1. A few huge values must not flatten everything else.
function scaled(data) {
  const all = data.height.flat().filter(z => z !== null).sort((a, b) => a - b);
  const [low, high] = [all[0], all.at(-1)];
  const steep = Math.max((all[all.length >> 1] - low) || 0, 1e-12 * (Math.abs(low) + 1), (high - low) / 1e6);
  const whole = Math.log1p((high - low) / steep) || 1;
  const curved = (high - low) / steep > 30;
  return z => (z === null ? null : curved ? Math.log1p((z - low) / steep) / whole : (z - low) / (high - low || 1));
}

export function surface(data) {
  const canvas = h("canvas", { role: "img", tabindex: 0,
    "aria-label": `${t("landscape")}. ${t("bestPoint")}: ${data.axes[0]} ${format(data.best[0])}, ${data.axes[1]} ${format(data.best[1])}, ${format(data.best[2])}` });
  const view = { turn: calm() ? 0.72 : 1.5, tilt: 0.62 };
  const n = data.x.length, level = scaled(data);
  const z = data.height.map(row => row.map(level));
  const colors = ["--stage-2", "--stage-branch", "--stage-open", "--on-stage"].map(token);
  const [dim, pin, ink] = ["--stage-dim", "--stage-limit", "--on-stage"].map(token);
  // Color says more where people may go: it runs over the allowed heights only.
  const inside = z.flatMap((row, j) => row.filter((v, i) => v !== null && data.allowed[j][i]));
  const [least, most] = inside.length ? inside.reduce(([a, b], v) => [Math.min(a, v), Math.max(b, v)], [1, 0]) : [0, 1];
  const shade = v => {
    const p = Math.max(0, Math.min(1, (v - least) / (most - least || 1)));
    return p < 0.5 ? mix(colors[0], colors[1], 0.25 + 1.5 * p) : p < 0.9 ? mix(colors[1], colors[2], (p - 0.5) / 0.4) : mix(colors[2], colors[3], 4 * (p - 0.9));
  };
  let asked = 0;

  function draw() {
    asked = 0;
    const box = canvas.getBoundingClientRect(), ratio = devicePixelRatio || 1;
    if (!box.width) return;
    canvas.width = box.width * ratio;
    canvas.height = box.height * ratio;
    const g = canvas.getContext("2d");
    g.scale(ratio, ratio);
    const [c, s] = [Math.cos(view.turn), Math.sin(view.turn)], [ct, st] = [Math.cos(view.tilt), Math.sin(view.tilt)];
    const size = Math.min(box.width * 0.62, box.height * 0.92);
    const place = (u, v, w) => {  // u, v from -0.5 to 0.5 across, w from 0 to 1 upwards
      const x = u * c - v * s, y = u * s + v * c;
      const far = 1 / (1 + 0.22 * (y * ct + (0.5 - w) * 0.2));
      return [box.width / 2 + x * size * far, box.height * 0.56 + (y * st - (w - 0.5) * 0.55 * ct) * size * far];
    };
    const at = (i, j) => place(i / (n - 1) - 0.5, j / (n - 1) - 0.5, z[j][i]);
    const line = points => points.forEach((q, i) => (i ? g.lineTo(...q) : g.moveTo(...q)));
    // Lines of equal height, as on a map.
    const contour = (g, corner, i, j, color) => {
      const [low, high] = [Math.min(...corner), Math.max(...corner)];
      for (let k = Math.ceil(low * LINES); k <= high * LINES; k += 1) {
        const w = k / LINES, cut = [];
        AROUND.forEach(([a, b], e) => {
          const [x, y] = AROUND[(e + 1) % 4], [p, q] = [corner[e], corner[(e + 1) % 4]];
          if ((p < w) === (q < w)) return;
          const f = (w - p) / (q - p);
          cut.push(place((i + a + f * (x - a)) / (n - 1) - 0.5, (j + b + f * (y - b)) / (n - 1) - 0.5, w));
        });
        if (cut.length < 2) continue;
        g.strokeStyle = color;
        g.beginPath(); line(cut.slice(0, 2)); g.stroke();
      }
    };
    const order = (k, forwards) => (forwards ? k : n - 2 - k);

    g.strokeStyle = css(ink, 0.18);
    g.beginPath();
    line([[-0.5, -0.5], [0.5, -0.5], [0.5, 0.5], [-0.5, 0.5], [-0.5, -0.5]].map(q => place(...q, 0)));
    g.stroke();
    // The far side first: rows run away from the viewer when their depth falls.
    const [rows, columns] = [c > 0, s > 0];
    for (let a = 0; a < n - 1; a += 1) {
      for (let b = 0; b < n - 1; b += 1) {
        const [i, j] = [order(b, columns), order(a, rows)];
        const corner = [z[j][i], z[j][i + 1], z[j + 1][i + 1], z[j + 1][i]];
        if (corner.includes(null)) continue;
        const middle = corner.reduce((x, y) => x + y) / 4;
        const slope = (corner[1] + corner[2] - corner[0] - corner[3]) * c + (corner[2] + corner[3] - corner[0] - corner[1]) * s;
        const light = Math.max(0.55, Math.min(1.3, 1 - 5 * slope));
        const free = (data.allowed[j][i] + data.allowed[j][i + 1] + data.allowed[j + 1][i] + data.allowed[j + 1][i + 1]) / 4;
        const flat = mix(mix(colors[0], dim, 0.2 + 0.4 * middle), shade(middle), free);
        const color = light < 1 ? flat.map(v => v * light) : mix(flat, ink, 0.6 * (light - 1));
        g.fillStyle = g.strokeStyle = css(color);
        g.beginPath();
        line([at(i, j), at(i + 1, j), at(i + 1, j + 1), at(i, j + 1)]);
        g.closePath();
        g.fill();
        g.stroke();
        contour(g, corner, i, j, css(mix(color, ink, 0.12 + 0.3 * free)));
      }
    }
    const spot = [0, 1].map(k => { const a = k ? data.y : data.x; return (data.best[k] - a[0]) / (a.at(-1) - a[0]) - 0.5; });
    const foot = place(...spot, level(data.best[2])), head = [foot[0], foot[1] - 0.17 * size];
    g.strokeStyle = g.fillStyle = css(pin);
    g.lineWidth = 2;
    g.beginPath(); line([foot, head]); g.stroke();
    g.beginPath(); g.arc(...foot, 3, 0, 7); g.arc(...head, 6, 0, 7); g.fill();
    g.fillStyle = css(ink);
    g.font = `600 13px ${getComputedStyle(canvas).fontFamily}`;
    g.textAlign = "center";
    g.fillText(format(data.best[2]), head[0], head[1] - 13);
    g.fillStyle = css(ink, 0.75);
    g.font = `12px ${getComputedStyle(canvas).fontFamily}`;
    const edge = (u, v, name) => { const q = place(u, v, 0); g.fillText(name, q[0], q[1] + 16); };
    edge(0, c > 0 ? 0.58 : -0.58, `${data.axes[0]} →`.slice(0, 40));
    edge(s > 0 ? 0.6 : -0.6, 0, `${data.axes[1]} →`.slice(0, 40));
  }
  const ask = () => { asked ||= requestAnimationFrame(draw); };
  const turn = (a, b) => { view.turn += a; view.tilt = Math.max(0.25, Math.min(1.2, view.tilt + b)); ask(); };

  let grip = null;
  canvas.addEventListener("pointerdown", event => { grip = [event.clientX, event.clientY]; canvas.setPointerCapture(event.pointerId); });
  canvas.addEventListener("pointermove", event => {
    if (!grip) return;
    turn((grip[0] - event.clientX) / 160, (event.clientY - grip[1]) / 260);
    grip = [event.clientX, event.clientY];
  });
  for (const end of ["pointerup", "pointercancel"]) canvas.addEventListener(end, () => { grip = null; });
  canvas.addEventListener("keydown", event => {
    const step = { ArrowLeft: [0.12, 0], ArrowRight: [-0.12, 0], ArrowUp: [0, 0.08], ArrowDown: [0, -0.08] }[event.key];
    if (step) { event.preventDefault(); turn(...step); }
  });
  new ResizeObserver(ask).observe(canvas);
  if (!calm()) {
    const from = performance.now();
    const settle = now => {  // one turn into place, as the drum of a watch comes to rest
      const p = Math.min(1, (now - from) / 1100);
      if (!grip) { view.turn = 0.72 + 0.78 * (1 - p) ** 3; ask(); }
      if (p < 1 && !grip) requestAnimationFrame(settle);
    };
    requestAnimationFrame(settle);
  }
  return h("figure", { class: "chart" }, h("div", { class: "stage surface" }, canvas),
    h("figcaption", { class: "caption secondary" }, t(data.slice ? "landscapeSlice" : "landscapeText")));
}

export const hasSurface = m => Boolean(m.definitions?.length || m.quadratic?.length)
  && decisionsOf(m).filter(v => v.kind !== "binary").length >= 2 && m.variables.length <= 400;

export const isGround = m => hasSurface(m) && decisionsOf(m).length === 2;

const seen = new WeakMap();
export function landscape(model, result) {
  const spot = h("div", { class: "stack-tight" });
  const show = data => spot.replaceChildren(h("h3", null, t("landscape")), surface(data));
  if (seen.has(result)) show(seen.get(result));
  else {
    call("/api/landscape", { model, values: result.values })
      .then(data => { seen.set(result, data); show(data); }, () => spot.remove());
  }
  return spot;
}
