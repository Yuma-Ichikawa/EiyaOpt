// Two chart forms: lines over one axis, and the region of a two-variable model.
// Each has a pointer and keyboard readout plus a table with the same numbers.
import { h, s } from "./dom.js";
import { format, t } from "./i18n.js";

function ticks(lo, hi, count = 4) {
  if (lo === hi) return [lo];
  const raw = (hi - lo) / count;
  const power = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map(k => k * power).find(k => k >= raw);
  const out = [];
  for (let v = Math.ceil(lo / step - 1e-9) * step; v <= hi + step * 1e-9; v += step) out.push(+v.toPrecision(12));
  return out;
}
const compact = x => Math.abs(x) >= 10000
  ? x.toLocaleString(document.documentElement.lang, { notation: "compact", maximumFractionDigits: 1 })
  : format(x, 4);

function responsive(draw) {
  const plot = h("div", { class: "plot" });
  let width = 0;
  new ResizeObserver(([entry]) => {
    const next = Math.round(entry.contentRect.width);
    if (next && next !== width) { width = next; draw(plot, width, plot.clientHeight); }
  }).observe(plot);
  return plot;
}

function place(tip, plot, x, y) {
  const w = tip.offsetWidth;
  tip.style.left = `${Math.max(0, Math.min(x + 12, plot.clientWidth - w))}px`;
  tip.style.top = `${Math.max(0, y - tip.offsetHeight - 12)}px`;
}

// series: [{ name, points: [[x, y | null]], step }]
export function lineChart({ series, xLabel, label, marker = false }) {
  const xs = [...new Set(series.flatMap(q => q.points.map(p => p[0])))].sort((a, b) => a - b);
  const ys = series.flatMap(q => q.points.map(p => p[1])).filter(Number.isFinite);
  if (!xs.length || !ys.length) return null;
  const at = (q, x) => {
    if (!q.step) return q.points.find(p => p[0] === x)?.[1] ?? null;
    let last = null;
    for (const p of q.points) { if (p[0] > x) break; if (p[1] !== null) last = p[1]; }
    return last;
  };
  let lo = Math.min(...ys), hi = Math.max(...ys);
  const pad = (hi - lo || Math.abs(hi) || 1) * 0.08;
  lo -= pad; hi += pad;
  const x0 = xs[0], x1 = xs.at(-1);

  const plot = responsive((root, width, height) => {
    const yTicks = ticks(lo, hi);
    const left = 12 + 7 * Math.max(...yTicks.map(v => compact(v).length));
    const right = 12, top = 8, bottom = 24;
    const X = x => left + (x1 === x0 ? 0.5 : (x - x0) / (x1 - x0)) * (width - left - right);
    const Y = y => top + (hi - y) / (hi - lo) * (height - top - bottom);
    const paths = series.map((q, i) => {
      let d = "", pen = false, previous = null;
      const points = q.step ? [...q.points, [x1, at(q, x1)]] : q.points;
      for (const [x, y] of points) {
        if (y === null || !Number.isFinite(y)) { if (!q.step) pen = false; continue; }
        if (!pen) d += `M${X(x)} ${Y(y)}`;
        else d += q.step ? `L${X(x)} ${Y(previous)}L${X(x)} ${Y(y)}` : `L${X(x)} ${Y(y)}`;
        pen = true; previous = y;
      }
      return s("path", { d, class: `line series-${i + 1}` });
    });
    const dots = series.flatMap((q, i) => {
      const shown = marker ? q.points : q.points.slice(-1).map(p => [x1, at(q, x1)]);
      return shown.filter(p => Number.isFinite(p[1])).map(p =>
        s("circle", { cx: X(p[0]), cy: Y(p[1]), r: 4, class: `dot series-${i + 1}` }));
    });
    const cross = s("line", { class: "crosshair", y1: top, y2: height - bottom, visibility: "hidden" });
    const svg = s("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", tabindex: 0, "aria-label": label },
      yTicks.map(v => [
        s("line", { class: "gridline", x1: left, x2: width - right, y1: Y(v), y2: Y(v) }),
        s("text", { x: left - 8, y: Y(v) + 4, "text-anchor": "end" }, compact(v)),
      ]),
      ticks(x0, x1, Math.max(2, Math.floor(width / 120))).map(v =>
        s("text", { x: X(v), y: height - 4, "text-anchor": "middle" }, compact(v))),
      cross, paths, dots);
    const tip = h("div", { class: "tooltip", hidden: true });
    let index = xs.length - 1;
    const show = i => {
      index = Math.max(0, Math.min(xs.length - 1, i));
      const x = xs[index];
      tip.replaceChildren(h("div", { class: "secondary" }, `${format(x, 3)} ${xLabel}`),
        ...series.map((q, k) => h("div", null, h("i", { class: `key series-${k + 1}` }),
          h("span", { class: "strong" }, at(q, x) === null ? t("noPlan") : format(at(q, x))),
          h("span", { class: "secondary" }, q.name))));
      tip.hidden = false;
      cross.setAttribute("x1", X(x)); cross.setAttribute("x2", X(x));
      cross.setAttribute("visibility", "visible");
      place(tip, root, X(x), height / 2);
    };
    const hide = () => { tip.hidden = true; cross.setAttribute("visibility", "hidden"); };
    svg.addEventListener("pointermove", event => {
      const px = event.clientX - svg.getBoundingClientRect().left;
      let best = 0;
      xs.forEach((x, i) => { if (Math.abs(X(x) - px) < Math.abs(X(xs[best]) - px)) best = i; });
      show(best);
    });
    svg.addEventListener("pointerleave", hide);
    svg.addEventListener("focus", () => show(index));
    svg.addEventListener("blur", hide);
    svg.addEventListener("keydown", event => {
      const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
      if (step) { event.preventDefault(); show(index + step); }
    });
    root.replaceChildren(svg, tip);
  });
  return h("figure", { class: "chart" },
    series.length > 1 && h("div", { class: "legend" }, series.map((q, i) =>
      h("span", null, h("i", { class: `key series-${i + 1}` }), q.name))),
    plot,
    h("figcaption", { class: "caption secondary" }, xLabel),
    numbers([xLabel, ...series.map(q => q.name)],
      xs.map(x => [format(x, 3), ...series.map(q => at(q, x) === null ? "—" : format(at(q, x)))])));
}

// One curve through plans. A plan can be chosen with the pointer or from outside.
export function curveChart({ points, xLabel, yLabel, onchoose }) {
  let chosen = 0, draw = () => {};
  const order = points.map((p, i) => i).sort((a, b) => points[a][0] - points[b][0]);
  const span = k => {
    const all = points.map(p => p[k]);
    const [lo, hi] = [Math.min(...all), Math.max(...all)];
    const pad = (hi - lo || Math.abs(hi) || 1) * 0.08;
    return [lo - pad, hi + pad];
  };
  const [[x0, x1], [y0, y1]] = [span(0), span(1)];
  const plot = responsive((root, width, height) => {
    const left = 56, right = 16, top = 12, bottom = 24;
    const X = x => left + (x - x0) / (x1 - x0) * (width - left - right);
    const Y = y => top + (y1 - y) / (y1 - y0) * (height - top - bottom);
    draw = () => {
      const [cx, cy] = [X(points[chosen][0]), Y(points[chosen][1])];
      root.replaceChildren(s("svg", { viewBox: `0 0 ${width} ${height}`, role: "img",
        "aria-label": `${xLabel} ${format(points[chosen][0])}, ${yLabel} ${format(points[chosen][1])}`,
        onclick: event => {
          const px = event.clientX - root.getBoundingClientRect().left;
          onchoose(order.reduce((a, b) => (Math.abs(X(points[b][0]) - px) < Math.abs(X(points[a][0]) - px) ? b : a)));
        } },
      ticks(y0, y1).map(v => [s("line", { class: "gridline", x1: left, x2: width - right, y1: Y(v), y2: Y(v) }),
        s("text", { x: left - 8, y: Y(v) + 4, "text-anchor": "end" }, compact(v))]),
      ticks(x0, x1, Math.max(2, Math.floor(width / 100))).map(v => s("text", { x: X(v), y: height - 4, "text-anchor": "middle" }, compact(v))),
      s("path", { class: "line series-1", d: `M${order.map(i => `${X(points[i][0])} ${Y(points[i][1])}`).join("L")}` }),
      points.map((p, i) => s("circle", { class: "dot series-1", cx: X(p[0]), cy: Y(p[1]), r: i === chosen ? 7 : 4 })),
      s("path", { class: "crosshair", d: `M${cx} ${cy + 10}V${height - bottom}` })));
    };
    draw();
  });
  return {
    node: h("figure", { class: "chart" }, plot, h("figcaption", { class: "caption secondary" }, `→ ${xLabel}　↑ ${yLabel}`),
      numbers([xLabel, yLabel], order.map(i => points[i].map(x => format(x))))),
    choose(i) { chosen = i; draw(); },
  };
}

function numbers(head, rows) {
  return h("details", { class: "footnote" }, h("summary", null, t("dataTable")),
    h("div", { class: "scroller" }, h("table", null,
      h("thead", null, h("tr", null, head.map(x => h("th", { scope: "col", class: "number" }, x)))),
      h("tbody", null, rows.map(row => h("tr", null, row.map(x => h("td", { class: "number" }, x))))))));
}

export const hasRegion = m => m.variables.length === 2 && !m.quadratic?.length && !m.definitions?.length
  && m.variables.every(v => v.kind === "continuous") && m.constraints.length <= 12;

export function regionChart(m, result) {
  const [a, b] = m.variables.map(v => v.name);
  const best = [result.values[a], result.values[b]];
  const rows = m.constraints.map(c => ({ name: c.name, a: c.terms[a] || 0, b: c.terms[b] || 0, op: c.op, r: c.rhs }));
  for (const [i, v] of m.variables.entries()) {
    if (v.lb !== null) rows.push({ a: i ? 0 : 1, b: i ? 1 : 0, op: ">=", r: v.lb });
    if (v.ub !== null) rows.push({ a: i ? 0 : 1, b: i ? 1 : 0, op: "<=", r: v.ub });
  }
  const reach = axis => {
    const at = rows.filter(q => q[axis]).map(q => q.r / q[axis]).filter(v => v > 0);
    const sorted = at.sort((x, y) => x - y);
    const value = best[axis === "a" ? 0 : 1];
    return 1.15 * Math.max(value, sorted.find(v => v > value) ?? value, 1e-6) || 1;
  };
  const [w, k] = [reach("a"), reach("b")];
  const low = [Math.min(0, m.variables[0].lb ?? -w), Math.min(0, m.variables[1].lb ?? -k)];
  // Clip the visible box by each half-plane.
  let polygon = [[low[0], low[1]], [w, low[1]], [w, k], [low[0], k]];
  for (const q of rows) {
    const sides = q.op === "==" ? [1, -1] : [q.op === "<=" ? 1 : -1];
    for (const sign of sides) {
      const f = p => sign * (q.a * p[0] + q.b * p[1] - q.r);
      const slack = 1e-9 * Math.max(1, Math.abs(q.r));
      const next = [];
      polygon.forEach((p, i) => {
        const o = polygon[(i + 1) % polygon.length], [fp, fo] = [f(p), f(o)];
        if (fp <= slack) next.push(p);
        if ((fp < -slack && fo > slack) || (fp > slack && fo < -slack)) {
          const u = fp / (fp - fo);
          next.push([p[0] + u * (o[0] - p[0]), p[1] + u * (o[1] - p[1])]);
        }
      });
      polygon = next;
    }
  }
  const plot = responsive((root, width, height) => {
    const left = 48, right = 16, top = 12, bottom = 24;
    const X = x => left + (x - low[0]) / (w - low[0]) * (width - left - right);
    const Y = y => top + (k - y) / (k - low[1]) * (height - top - bottom);
    const edges = rows.filter(q => q.name).map(q => {
      const points = [];
      if (q.b) for (const x of [low[0], w]) { const y = (q.r - q.a * x) / q.b; if (y >= low[1] && y <= k) points.push([x, y]); }
      if (q.a) for (const y of [low[1], k]) { const x = (q.r - q.b * y) / q.a; if (x >= low[0] && x <= w) points.push([x, y]); }
      return points.length < 2 ? null
        : s("path", { class: "reference", d: `M${X(points[0][0])} ${Y(points[0][1])}L${X(points[1][0])} ${Y(points[1][1])}` },
          s("title", null, q.name));
    });
    const nearRight = X(best[0]) > width * 0.6;
    root.replaceChildren(s("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": `${t("region")}. ${t("bestPoint")}: ${a} ${format(best[0])}, ${b} ${format(best[1])}` },
      ticks(low[1], k).map(v => [
        s("line", { class: "gridline", x1: left, x2: width - right, y1: Y(v), y2: Y(v) }),
        s("text", { x: left - 8, y: Y(v) + 4, "text-anchor": "end" }, compact(v))]),
      ticks(low[0], w).map(v => s("text", { x: X(v), y: height - 4, "text-anchor": "middle" }, compact(v))),
      polygon.length > 1 && s("path", { class: "area", d: `M${polygon.map(p => `${X(p[0])} ${Y(p[1])}`).join("L")}Z` }),
      edges,
      s("circle", { class: "dot", cx: X(best[0]), cy: Y(best[1]), r: 5 }, s("title", null, `${format(best[0])}, ${format(best[1])}`)),
      s("text", { class: "label", x: X(best[0]) + (nearRight ? -10 : 10), y: Y(best[1]) - 10, "text-anchor": nearRight ? "end" : "start" },
        `${format(best[0], 2)}, ${format(best[1], 2)}`)));
  });
  return h("figure", { class: "chart" },
    h("div", { class: "legend" },
      h("span", null, h("i", { class: "key wash" }), t("region")),
      h("span", null, h("i", { class: "key limit" }), t("conditions")),
      h("span", null, h("i", { class: "key point" }), t("bestPoint"))),
    plot, h("figcaption", { class: "caption secondary" }, `→ ${a}　↑ ${b}`),
    numbers(["", a, b], [[t("bestPoint"), format(best[0]), format(best[1])],
      ...polygon.map((p, i) => [`${t("region")} ${i + 1}`, format(p[0]), format(p[1])])]));
}

export function progressChart(trace) {
  const pick = key => trace.map(p => [p.t, p[key]]);
  const series = [
    { name: t("bestSoFar"), points: pick("objective"), step: true },
    { name: t("bound"), points: pick("bound"), step: true },
  ].filter(q => q.points.some(p => Number.isFinite(p[1])));
  return series.length ? lineChart({ series, xLabel: t("seconds"), label: t("progress") }) : null;
}
