// A finished plan as people would draw it: a map, a timeline, boxes, or who supplies whom.
// The server describes it (insights/pictures). Every picture has the same numbers as a table.
import { numbers, place, responsive, ticks } from "./charts.js";
import { h, iconButton, s, sheet } from "./dom.js";
import { format, t } from "./i18n.js";

const TONES = 8; // colors that stay apart. More groups share one, and a press tells them apart
const tone = (i, count) => (count <= TONES ? `tone-${i + 1}` : "tone-1");
const stopsOf = way => { const n = way.places.length - 2; return n === 1 ? t("oneStop") : t("stopsCount", n); };
const shown = new WeakSet(); // lines are drawn once, not on every repaint
const TITLES = { trip: "pictureTrip", routes: "pictureRoutes", sites: "pictureSites", network: "pictureNetwork" };

// On a page whose cards start with larger headings, the picture follows with the same.
export function pictureOf(picture, heading = "h3") {
  const draw = { map, timeline, boxes, flows }[picture?.kind];
  const node = draw ? draw(picture) : null;
  const title = heading !== "h3" && node?.querySelector("h3");
  if (title) title.replaceWith(h(heading, { class: "row spread" }, ...title.childNodes));
  return node;
}

// A picture can be opened in a large window, where it is drawn again for the space there.
function frame(picture, title, ...parts) {
  const open = !picture.large && iconButton("expand", t("expand"), () => {
    const large = pictureOf({ ...picture, large: true });
    large.querySelector("h3").remove();
    sheet(title, large, { closeLabel: t("close"), class: "wide" });
  }, { class: "plain" });
  return h("figure", { class: "chart picture" }, h("h3", { class: "row spread" }, title, open), parts);
}

// Parts of one group stand out while it is chosen or under the pointer.
function spotlight(root) {
  let chosen = null;
  const paint = group => {
    for (const node of root().querySelectorAll("[data-group]")) node.classList.toggle("dim", group !== null && node.dataset.group !== String(group));
  };
  return {
    look: group => paint(group ?? chosen),
    choose: group => { chosen = chosen === group ? null : group; paint(chosen); return chosen; },
    paint: () => paint(chosen),
  };
}

function pointer(root, svg, tip, light) {
  svg.addEventListener("pointermove", event => {
    const target = event.target.closest?.("[data-tip]");
    const group = event.target.closest?.("[data-group]")?.dataset.group;
    light.look(group ?? null);
    tip.hidden = !target;
    if (!target) return;
    const box = root.getBoundingClientRect();
    tip.replaceChildren(...target.dataset.tip.split("\n").map((line, i) => h("div", { class: i ? "secondary" : "strong" }, line)));
    place(tip, root, event.clientX - box.left, event.clientY - box.top);
  });
  svg.addEventListener("pointerleave", () => { tip.hidden = true; light.look(null); });
}

// Names that fit next to their places, off the lines if possible. The others are in the tooltip
// and in the table.
function captions(places, at, legs, radius, width) {
  const taken = at.map(([x, y]) => [x - radius, y - radius, x + radius, y + radius]);
  const ink = legs.flatMap(([i, j]) => {
    const steps = Math.ceil(Math.hypot(at[j][0] - at[i][0], at[j][1] - at[i][1]) / 6);
    return Array.from({ length: steps + 1 }, (_, k) => [0, 1].map(c => at[i][c] + (at[j][c] - at[i][c]) * k / (steps || 1)));
  });
  const free = b => b[0] > 0 && b[2] < width && taken.every(o => b[2] < o[0] || b[0] > o[2] || b[3] < o[1] || b[1] > o[3]);
  const crossed = b => ink.filter(([x, y]) => x > b[0] && x < b[2] && y > b[1] && y < b[3]).length;
  return places.map((p, i) => {
    if (!p.name || places.length > 60) return null;
    const [x, y] = at[i];
    const size = [...p.name].reduce((sum, c) => sum + (c > "\u2e7f" ? 12 : 7), 0), gap = radius + 4;
    const spots = [[gap, 4, "start", gap], [-gap, 4, "end", -gap - size], [0, -gap, "middle", -size / 2], [0, gap + 10, "middle", -size / 2]]
      .map(([dx, dy, anchor, left]) => ({ dx, dy, anchor, box: [x + left, y + dy - 11, x + left + size, y + dy + 3] }))
      .filter(q => free(q.box)).sort((a, b) => crossed(a.box) - crossed(b.box));
    if (!spots.length) return null;
    const [{ dx, dy, anchor, box }] = spots;
    taken.push(box);
    return s("text", { class: p.role === "customer" ? "" : "label", x: x + dx, y: y + dy, "text-anchor": anchor }, p.name);
  });
}

function map(picture) {
  const { places, what } = picture;
  const ways = picture.ways || [];
  const fresh = !shown.has(picture);
  shown.add(picture);
  const home = places.findIndex(p => p.role === "depot");
  const groupOf = new Map();
  ways.forEach((w, g) => (w.places || [w.site, ...w.to]).forEach(i => { if (i !== home) groupOf.set(i, g); }));
  const many = places.length > 60;
  const largest = Math.max(1e-9, ...(picture.lines || []).map(l => l.value));

  const trails = (picture.lines || []).map(l => [l.from, l.to])
    .concat(ways.flatMap(w => (w.places ? w.places.slice(1).map((j, k) => [w.places[k], j]) : w.to.map(i => [w.site, i]))));
  const xs = places.map(p => p.x), ys = places.map(p => p.y);
  const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];

  const plot = responsive((root, width, height) => {
    const pad = 28;
    const scale = Math.min((width - 2 * pad) / (x1 - x0 || 1), (height - 2 * pad) / (y1 - y0 || 1));
    const at = places.map(p => [width / 2 + (p.x - (x0 + x1) / 2) * scale, height / 2 + (p.y - (y0 + y1) / 2) * scale]);
    const leg = (i, j) => `M${at[i].join(" ")}L${at[j].join(" ")}`;
    // A small arrow in the middle of a line, if there is space for it.
    const arrow = (i, j, className) => {
      const [dx, dy] = [at[j][0] - at[i][0], at[j][1] - at[i][1]];
      return Math.hypot(dx, dy) > (many ? 24 : 36) && s("path", { class: className, d: "M-4 -4L3 0L-4 4",
        transform: `translate(${(at[i][0] + at[j][0]) / 2} ${(at[i][1] + at[j][1]) / 2}) rotate(${Math.atan2(dy, dx) * 180 / Math.PI})` });
    };
    const lines = ways.map((w, g) => {
      const color = tone(g, ways.length);
      if (!w.places) return s("g", { "data-group": g, class: color }, w.to.map(i => s("path", { class: "way thin", d: leg(w.site, i) })));
      const legs = w.places.slice(1).map((j, k) => [w.places[k], j]);
      return s("g", { "data-group": g, class: color, "data-tip": what === "routes" ? `${t("route", g + 1)}\n${stopsOf(w)}` : null },
        s("path", { class: `way ${fresh ? "drawn" : ""}`, pathLength: 1, d: `M${w.places.map(i => at[i].join(" ")).join("L")}` }),
        legs.map(([i, j]) => arrow(i, j, "way arrow")));
    });
    const flows = (picture.lines || []).map(l => s("g", { class: l.value > 1e-7 ? "tone-1" : "quiet", "data-tip": `${places[l.from].name} → ${places[l.to].name}\n${format(l.value)}` },
      Object.assign(s("path", { class: "way", d: leg(l.from, l.to) }), {}), l.value > 1e-7 && arrow(l.from, l.to, "way arrow")));
    flows.forEach((node, k) => { const l = picture.lines[k]; if (l.value > 1e-7) node.firstChild.style.strokeWidth = (1.5 + 4.5 * l.value / largest).toFixed(2); });
    const radius = many ? 3.5 : 5;
    const marks = places.map((p, i) => {
      const g = groupOf.get(i), [x, y] = at[i];
      const notes = (p.notes || []).filter(([, v]) => v !== 0).map(([k, v]) => `${k} ${format(v)}`.trim());
      const order = what === "routes" && g !== undefined ? [`${t("route", g + 1)}, ${ways[g].places.indexOf(i)}`] : [];
      const info = { "data-tip": [p.name || t("start"), ...order, ...notes].join("\n"), "data-group": g ?? null, class: `place ${p.role} ${g === undefined ? "" : tone(g, ways.length)}` };
      if (p.role === "depot" || p.role === "site" || p.role === "closed") {
        const r = p.role === "closed" ? radius : radius + 4;
        return s("rect", { ...info, x: x - r, y: y - r, width: 2 * r, height: 2 * r, rx: r / 2 });
      }
      return s("circle", { ...info, cx: x, cy: y, r: radius });
    });
    const tip = h("div", { class: "tooltip", hidden: true });
    const svg = s("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": t(TITLES[what]) },
      flows, lines, marks, captions(places, at, trails, radius + 2, width));
    pointer(root, svg, tip, light);
    root.replaceChildren(svg, tip);
    light.paint();
  }, "map");
  plot.style.aspectRatio = `1 / ${Math.max(0.3, Math.min(1.2, (y1 - y0) / (x1 - x0 || 1) + 0.08)).toFixed(3)}`;
  const light = spotlight(() => plot);

  const path = h("p", { class: "footnote secondary", "aria-live": "polite" });
  const names = w => w.places ? w.places.map(i => places[i].name || t("start")) : w.to.map(i => places[i].name);
  const choices = ways.length > 1 && h("ul", { class: `ways ${ways.length > TONES ? "long" : ""}` }, ways.map((w, g) => h("li", null, h("button", {
    type: "button", "aria-pressed": "false", "data-group": g,
    onpointerenter: () => light.look(g), onpointerleave: () => light.look(null),
    onclick: event => {
      const chosen = light.choose(g);
      for (const other of event.currentTarget.closest("ul").querySelectorAll("button")) other.setAttribute("aria-pressed", String(chosen !== null && other.dataset.group === String(chosen)));
      path.textContent = chosen === null ? "" : names(w).join(w.places ? " → " : t("separator"));
    },
  }, ways.length <= TONES && h("i", { class: `swatch ${tone(g, ways.length)}` }),
  h("span", { class: "strong" }, w.places ? t("route", g + 1) : places[w.site].name),
  h("span", { class: "secondary" }, w.places ? stopsOf(w) : t("servedCount", w.to.length)),
  h("span", { class: "number" }, format(w.cost, 2))))));
  const table = picture.lines
    ? numbers([t("sender"), t("receiver"), t("amount")], picture.lines.filter(l => l.value > 1e-7).map(l => [places[l.from].name, places[l.to].name, format(l.value)]))
    : numbers([t(what === "sites" ? "site" : "route", ""), t("order"), t("value")], ways.map((w, g) => [w.places ? g + 1 : places[w.site].name, names(w).join(w.places ? " → " : t("separator")), format(w.cost)]));
  return frame(picture, t(TITLES[what]), plot, choices, choices && path, h("figcaption", { class: "caption secondary" }, t("mapNote")), table);
}

const share = x => `${(100 * x).toFixed(3)}%`;
// A text that does not fit into its bar would be cut. The tooltip and the table have it.
const fitting = new ResizeObserver(entries => {
  for (const { target } of entries) target.classList.toggle("tight", target.firstChild.scrollWidth + 8 > target.clientWidth);
});
function segment(name, tip, className, group) {
  const node = h("div", { class: `segment ${className}`, title: tip, "data-group": group }, h("span", null, name));
  fitting.observe(node);
  return node;
}

function timeline(picture) {
  const { rows, end, by } = picture;
  const groups = [...new Set(rows.flatMap(r => r.bars.map(b => b.group)))].filter(g => g !== null);
  const label = (r, i) => r.name ?? t("machine", i + 1);
  const body = h("div", { class: "timeline", role: "img", "aria-label": t("pictureSchedule") }, rows.map((r, i) => [
    h("span", { class: "footnote" }, label(r, i)),
    h("div", { class: "lane" }, r.bars.map(b => {
      const k = groups.indexOf(b.group);
      const node = segment(by === "task" ? format(b.end - b.start) : b.name, `${b.name}: ${format(b.start)} – ${format(b.end)}`, tone(Math.max(k, 0), groups.length || 1), k < 0 ? null : k);
      node.style.insetInlineStart = share(b.start / end);
      node.style.width = share((b.end - b.start) / end);
      return node;
    })),
  ]), h("span"), h("div", { class: "lane scale" }, ticks(0, end, 5).map(x => {
    const mark = h("span", { class: "number" }, format(x));
    mark.style.insetInlineStart = share(x / end);
    if (x > 0.95 * end) mark.classList.add("last");
    return mark;
  })));
  const light = spotlight(() => body);
  body.addEventListener("pointerover", event => light.look(event.target.closest("[data-group]")?.dataset.group ?? null));
  body.addEventListener("pointerleave", () => light.look(null));
  const jobs = groups.length > 1 && groups.length <= TONES && h("div", { class: "legend" }, groups.map((g, k) => h("span", null, h("i", { class: `swatch ${tone(k, groups.length)}` }), g)));
  return frame(picture, t("pictureSchedule"), jobs, h("div", { class: "sideways" }, body),
    numbers([by === "machine" ? t("machine", "") : t("name"), t("name"), t("start"), t("end")].slice(by === "machine" ? 0 : 1),
      rows.flatMap((r, i) => r.bars.map(b => [label(r, i), b.name, format(b.start), format(b.end)].slice(by === "machine" ? 0 : 1)))));
}

function boxes(picture) {
  const widest = Math.max(...picture.boxes.map(b => Math.max(b.room, b.items.reduce((sum, x) => sum + x.size, 0))));
  const body = h("div", { class: "boxes" }, picture.boxes.map(b => {
    const used = b.items.reduce((sum, x) => sum + x.size, 0);
    const box = h("div", { class: "box" }, b.items.map(x => {
      const node = segment(x.name, `${x.name}: ${format(x.size)}`, "tone-1", null);
      node.style.width = share(x.size / b.room);
      return node;
    }));
    box.style.width = share(b.room / widest);
    return [h("span", { class: "footnote" }, b.name), h("div", null, box), h("span", { class: "number footnote", title: `${format(used)} / ${format(b.room)}` }, t("full", format(100 * used / b.room, 0)))];
  }));
  return frame(picture, t("pictureBoxes"), body, picture.unused > 0 && h("figcaption", { class: "caption secondary" }, t("idle", picture.unused)),
    numbers([t("name"), t("contents"), t("used"), t("limit")], picture.boxes.map(b => [b.name, b.items.map(x => x.name).join(t("separator")), format(b.items.reduce((sum, x) => sum + x.size, 0)), format(b.room)])));
}

function flows(picture) {
  const { sources, targets, lines } = picture;
  const on = sources.map((x, i) => ({ ...x, i })).filter(x => x.used > 1e-7);
  const got = targets.map((_, i) => lines.filter(l => l.to === i).reduce((sum, l) => sum + l.value, 0));
  const total = Math.max(got.reduce((a, b) => a + b, 0), 1e-9);
  const plot = responsive((root, width, height) => {
    const side = Math.min(160, width * 0.28), bar = 8, gap = Math.min(12, height / (3 * Math.max(on.length, targets.length)));
    const column = (sizes) => {
      const unit = (height - 8 - gap * (sizes.length - 1)) / total;
      let y = 4;
      return sizes.map(size => { const box = [y, Math.max(1, size * unit)]; y += size * unit + gap; return box; });
    };
    const from = new Map(on.map((x, k) => [x.i, k])), left = column(on.map(x => x.used)), right = column(got);
    const out = left.map(b => b[0]), into = right.map(b => b[0]);
    const links = [...lines].sort((a, b) => a.from - b.from || a.to - b.to).map(l => {
      const k = from.get(l.from), thick = [left[k][1] * l.value / on[k].used, right[l.to][1] * l.value / got[l.to]];
      const [a, b] = [out[k] + thick[0] / 2, into[l.to] + thick[1] / 2];
      out[k] += thick[0]; into[l.to] += thick[1];
      const [x0, x1] = [side + bar, width - side - bar], mid = (x0 + x1) / 2;
      const path = s("path", { class: "ribbon", "data-group": l.from, "data-tip": `${sources[l.from].name} → ${targets[l.to].name}\n${format(l.value, 2)}`, d: `M${x0} ${a}C${mid} ${a} ${mid} ${b} ${x1} ${b}` });
      path.style.strokeWidth = Math.max(1, (thick[0] + thick[1]) / 2).toFixed(2);
      return path;
    });
    const node = (x, y, size, name, note, anchor, group) => [
      s("rect", { class: "node", x, y, width: bar, height: size, rx: 2, "data-group": group, "data-tip": `${name}\n${note}` }),
      s("text", { class: "label", x: anchor === "end" ? x - 8 : x + bar + 8, y: y + size / 2 + 4, "text-anchor": anchor }, name)];
    const tip = h("div", { class: "tooltip", hidden: true });
    const svg = s("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": t("pictureFlows") }, links,
      on.map((x, k) => node(side, left[k][0], left[k][1], x.name, x.room === null ? format(x.used, 2) : `${format(x.used, 2)} / ${format(x.room, 2)}`, "end", x.i)),
      targets.map((x, i) => node(width - side - bar, right[i][0], right[i][1], x.name, format(got[i], 2), "start", null)));
    pointer(root, svg, tip, light);
    root.replaceChildren(svg, tip);
  }, targets.length > 16 ? "map" : "");
  const light = spotlight(() => plot);
  const idle = sources.length - on.length;
  return frame(picture, t("pictureFlows"), plot, idle > 0 && h("figcaption", { class: "caption secondary" }, t("idle", sources.filter(x => x.used <= 1e-7).slice(0, 12).map(x => x.name).join(t("separator")))),
    numbers([t("sender"), t("receiver"), t("amount")], lines.map(l => [sources[l.from].name, targets[l.to].name, format(l.value, 2)])));
}
