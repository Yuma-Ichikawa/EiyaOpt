// The running search in three dimensions, drawn with WebGL 2 and nothing else.
//
// Branch and cut: every point is a node of the real tree. Its height is its bound. The upper
// glass is the best plan found, the lower one the theoretical limit. A branch that reaches the
// upper glass cannot hold anything better and is cut off. The proof is complete when both meet.
//
// Quasi-quantum annealing: every point is a variable between 0 (below) and 1 (above). Undecided
// variables lie on the disc in the middle. The annealing splits the disc into two domes. Bright
// lines join coupled variables on different sides. The ring shows the energies of all replicas.

const VERTEX = `#version 300 es
in vec3 at; in vec4 color; in float size;
uniform mat4 camera; uniform float zoom; uniform float middle;
out vec4 tint;
void main() {
  gl_Position = camera * vec4(at, 1.0);
  gl_PointSize = clamp(size * zoom / gl_Position.w, 1.5, 160.0);
  // What is far away is dimmer. Without this, lines alone do not look deep.
  tint = vec4(color.rgb, color.a * clamp(1.0 + 0.32 * (middle - gl_Position.w), 0.22, 1.5));
}`;
const DOT = `#version 300 es
precision highp float;
in vec4 tint; out vec4 color;
void main() {
  float d = 2.0 * length(gl_PointCoord - 0.5);
  float core = smoothstep(0.34, 0.2, d);
  float glow = exp(-5.0 * d * d) * smoothstep(1.0, 0.7, d);
  color = vec4((tint.rgb * (0.9 * core + 0.6 * glow) + 0.35 * core) * tint.a, 1.0);
}`;
const LINE = `#version 300 es
precision highp float;
in vec4 tint; out vec4 color;
void main() { color = vec4(tint.rgb * tint.a, 1.0); }`;
const GLASS_VERTEX = `#version 300 es
in vec2 corner;
uniform mat4 camera; uniform float height; uniform float radius;
out vec2 place;
void main() { place = corner; gl_Position = camera * vec4(corner.x * radius, height, corner.y * radius, 1.0); }`;
const GLASS = `#version 300 es
precision highp float;
in vec2 place; out vec4 color;
uniform vec3 tint; uniform float time; uniform float strength;
void main() {
  float r = length(place);
  if (r > 1.0) discard;
  float width = fwidth(r);
  float rim = smoothstep(4.0 * width, 0.0, abs(r - 0.985)) + 0.5 * exp(-18.0 * (1.0 - r));
  float rings = smoothstep(1.6 * width, 0.0, abs(fract(r * 7.0) - 0.5) / 7.0) * 0.16;
  float angle = atan(place.y, place.x);
  float sweep = pow(0.5 + 0.5 * cos(angle - 0.5 * time), 14.0) * r * 0.22;
  color = vec4(tint * (0.05 + 0.06 * r + rim * 0.75 + rings + sweep) * strength, 1.0);
}`;
const BACK_VERTEX = `#version 300 es
in vec2 corner; out vec2 place;
void main() { place = corner; gl_Position = vec4(corner, 0.0, 1.0); }`;
const BACK = `#version 300 es
precision highp float;
in vec2 place; out vec4 color;
uniform vec3 inner; uniform vec3 outer;
float noise(vec2 p) { return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453); }
void main() {
  float d = length(place * vec2(0.75, 1.0) - vec2(0.0, 0.25));
  color = vec4(mix(inner, outer, smoothstep(0.0, 1.35, d)) + (noise(gl_FragCoord.xy) - 0.5) / 200.0, 1.0);
}`;

const TURN = 2 * Math.PI;
const GOLDEN = Math.PI * (3 - Math.sqrt(5));
const HEIGHT = 1.7;
const MOST_NODES = 2400;
const [OPEN, BRANCHED, CUT_OFF, SOLUTION] = [0, 1, 2, 3];

const mix = (a, b, p) => a + (b - a) * p;
const blend = (a, b, p) => [mix(a[0], b[0], p), mix(a[1], b[1], p), mix(a[2], b[2], p)];
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

function token(name) {
  const hex = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16) / 255);
}

// Growing vertex buffer: position, color, size.
class Batch {
  constructor() { this.data = new Float32Array(8 * 4096); this.count = 0; }
  clear() { this.count = 0; }
  add(x, y, z, color, alpha, size = 0) {
    if (8 * (this.count + 1) > this.data.length) {
      const next = new Float32Array(2 * this.data.length);
      next.set(this.data);
      this.data = next;
    }
    this.data.set([x, y, z, color[0], color[1], color[2], alpha, size], 8 * this.count);
    this.count += 1;
  }
  line(a, b, color, from, to = from) {
    this.add(a[0], a[1], a[2], color, from);
    this.add(b[0], b[1], b[2], color, to);
  }
  ring(y, radius, color, alpha, steps = 64) {
    for (let i = 0; i < steps; i += 1) {
      const [a, b] = [i / steps * TURN, (i + 1) / steps * TURN];
      this.line([radius * Math.cos(a), y, radius * Math.sin(a)], [radius * Math.cos(b), y, radius * Math.sin(b)], color, alpha);
    }
  }
}

export function supported() {
  // A picture drawn without a graphics processor would hold up everything else on the page.
  const test = failIfMajorPerformanceCaveat => {
    try {
      const gl = document.createElement("canvas").getContext("webgl2", { failIfMajorPerformanceCaveat });
      gl?.getExtension("WEBGL_lose_context")?.loseContext();
      return Boolean(gl);
    } catch { return false; }
  };
  return test(true) ? "fast" : test(false) ? "slow" : "";
}

export class Scene {
  constructor(canvas, onslow = () => false) {
    this.canvas = canvas;
    this.onslow = onslow;
    this.gl = canvas.getContext("webgl2", { alpha: false, antialias: true, powerPreference: "low-power" });
    this.yaw = 0.6; this.pitch = 0.32; this.push = 0;
    this.dots = new Batch(); this.lines = new Batch();
    this.build();
    this.reset(null, 1);
    canvas.addEventListener("webglcontextlost", event => event.preventDefault());
    canvas.addEventListener("webglcontextrestored", () => this.build());
    canvas.addEventListener("pointerdown", event => { canvas.setPointerCapture(event.pointerId); this.held = [event.clientX, event.clientY]; });
    canvas.addEventListener("pointermove", event => {
      if (!this.held) return;
      this.turn((event.clientX - this.held[0]) / 160, (event.clientY - this.held[1]) / 220);
      this.held = [event.clientX, event.clientY];
    });
    for (const end of ["pointerup", "pointercancel"]) canvas.addEventListener(end, () => { this.held = null; });
    canvas.addEventListener("keydown", event => {
      const step = { ArrowLeft: [-0.2, 0], ArrowRight: [0.2, 0], ArrowUp: [0, 0.12], ArrowDown: [0, -0.12] }[event.key];
      if (step) { event.preventDefault(); this.turn(...step); }
    });
  }

  turn(yaw, pitch) {
    this.yaw += yaw;
    this.pitch = Math.max(-0.15, Math.min(1.35, this.pitch + pitch));
    this.idle = 0;
    this.wake();
  }

  build() {
    const { gl } = this;
    const program = (vertex, fragment) => {
      const p = gl.createProgram();
      for (const [type, source] of [[gl.VERTEX_SHADER, vertex], [gl.FRAGMENT_SHADER, fragment]]) {
        const s = gl.createShader(type);
        gl.shaderSource(s, source);
        gl.compileShader(s);
        gl.attachShader(p, s);
      }
      gl.linkProgram(p);
      if (!gl.getProgramParameter(p, gl.LINK_STATUS) && !gl.isContextLost()) throw new Error(gl.getProgramInfoLog(p));
      const uniforms = {};
      for (let i = 0; i < gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS); i += 1) {
        const { name } = gl.getActiveUniform(p, i);
        uniforms[name] = gl.getUniformLocation(p, name);
      }
      return { p, uniforms };
    };
    this.programs = {
      dots: program(VERTEX, DOT), lines: program(VERTEX, LINE),
      glass: program(GLASS_VERTEX, GLASS), back: program(BACK_VERTEX, BACK),
    };
    const streamed = ({ p }) => {
      const array = gl.createVertexArray(), buffer = gl.createBuffer();
      gl.bindVertexArray(array);
      gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
      for (const [name, width, offset] of [["at", 3, 0], ["color", 4, 12], ["size", 1, 28]]) {
        const place = gl.getAttribLocation(p, name);
        if (place < 0) continue;
        gl.enableVertexAttribArray(place);
        gl.vertexAttribPointer(place, width, gl.FLOAT, false, 32, offset);
      }
      return { array, buffer };
    };
    const square = ({ p }) => {
      const array = gl.createVertexArray();
      gl.bindVertexArray(array);
      gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
      const place = gl.getAttribLocation(p, "corner");
      gl.enableVertexAttribArray(place);
      gl.vertexAttribPointer(place, 2, gl.FLOAT, false, 0, 0);
      return array;
    };
    this.stream = { dots: streamed(this.programs.dots), lines: streamed(this.programs.lines) };
    this.squares = { glass: square(this.programs.glass), back: square(this.programs.back) };
    this.tints = {
      inner: token("--stage-2"), outer: token("--stage"), plan: token("--stage-plan"), limit: token("--stage-limit"),
      branch: token("--stage-branch"), open: token("--stage-open"), dim: token("--stage-dim"), light: token("--on-stage"),
    };
  }

  // sign is 1 for minimization. Heights then grow with the bound in either direction.
  reset(model, sign) {
    this.sign = sign;
    this.nodes = new Map();
    this.trunk = [];
    this.sparks = [];
    this.points = null;
    this.edges = [];
    this.replicas = [];
    this.base = null; this.best = null; this.bound = null; this.focus = null;
    this.span = 1; this.floor = null; this.scaled = false; this.guessed = false;
    this.planY = HEIGHT; this.limitY = 0; this.planGlow = 0; this.limitGlow = 0;
    this.dirty = false; this.arranged = 0; this.done = null; this.doneAt = 0; this.idle = 0;
    this.pairs = [];
    this.arrive = calm() ? 1 : 1.5; // the camera moves in at the start
    if (model?.quadratic?.length) {
      const at = new Map(model.variables.map((v, i) => [v.name, i]));
      const step = Math.max(1, Math.ceil(model.quadratic.length / 6000));
      for (let i = 0; i < model.quadratic.length; i += step) {
        const q = model.quadratic[i];
        if (q.a !== q.b) this.pairs.push([at.get(q.a), at.get(q.b)]);
      }
    }
  }

  get kind() { return this.points ? "population" : this.nodes.size > 1 ? "tree" : "race"; }

  progress(point) {
    const value = x => (x === null || x === undefined ? null : this.sign * x);
    const best = value(point.objective), bound = value(point.bound);
    if (bound !== null && (this.base === null || this.guessed)) this.found(bound);
    if (bound !== null && (this.bound === null || bound > this.bound + 1e-9 * Math.abs(bound))) {
      this.bound = bound;
      this.limitGlow = 1;
      if (this.nodes.size < 2 && this.trunk.length < 40) this.trunk.push(bound);
    }
    if (best !== null && (this.best === null || best < this.best)) {
      this.best = best;
      this.planGlow = 1;
      this.burst(26, this.tints.plan);
      if (this.base === null || this.guessed) {
        // Nothing is known about the limit yet. Leave some room below.
        this.base = best - Math.max(1, 0.2 * Math.abs(best));
        this.guessed = true;
      }
    }
    this.wake();
  }

  found(bound) {
    this.base = bound;
    this.guessed = false;
    this.scaled = false;
  }

  view(message) {
    if (message.kind === "tree") this.grow(message);
    else this.settle(message);
    this.wake();
  }

  grow({ nodes, focus, restart }) {
    if (restart) { this.nodes.clear(); this.focus = null; this.dirty = true; }
    this.points = null; // after the annealing comes the proof
    for (const [number, parent, depth, raw, state] of nodes) {
      const bound = raw === null ? null : this.sign * raw;
      let node = this.nodes.get(number);
      if (!node) {
        const above = this.nodes.get(parent);
        if (parent && !above || this.nodes.size > 1.4 * MOST_NODES) continue;
        node = { number, above, depth, kids: [], x: above?.x ?? 0, y: above?.y ?? 0, z: above?.z ?? 0, tx: 0, tz: 0, glow: 1, fade: 1 };
        above?.kids.push(node);
        this.nodes.set(number, node);
        this.dirty = true;
      }
      if (bound !== null) node.bound = Math.max(bound, node.bound ?? -Infinity);
      node.bound ??= node.above?.bound;
      if (state !== node.state) node.glow = 1;
      node.state = state;
      if ((this.base === null || this.guessed) && Number.isFinite(node.bound)) this.found(node.bound);
    }
    if (focus) this.focus = this.nodes.get(focus) ?? this.focus;
    if (this.nodes.size > MOST_NODES) this.thin();
  }

  // Finished parts of the tree fall away, so there is room for the ones still growing.
  thin() {
    for (const node of [...this.nodes.values()]) {
      if (this.nodes.size <= 0.85 * MOST_NODES) break;
      if (node.kids.length || node.state === OPEN || node.state === SOLUTION || node === this.focus || !node.above) continue;
      const { above } = node;
      above.kids.splice(above.kids.indexOf(node), 1);
      if (!above.kids.length && above.state === BRANCHED) above.state = CUT_OFF;
      this.nodes.delete(node.number);
    }
    this.dirty = true;
  }

  settle({ index, x, replicas, source, field, step }) {
    if (!this.points || this.points.length !== index.length) {
      // Seeds of a sunflower: even spacing, and every variable keeps its place.
      this.points = index.map((variable, i) => ({ variable, turn: i * GOLDEN, reach: 0.95 * Math.sqrt((i + 0.5) / index.length), value: 0.5, target: 0.5, glow: 0 }));
      const place = new Map(index.map((variable, i) => [variable, i]));
      this.edges = this.pairs.map(([a, b]) => [place.get(a), place.get(b)]).filter(([a, b]) => a !== undefined && b !== undefined).slice(0, 2200);
    }
    x.forEach((value, i) => {
      const point = this.points[i];
      if (Math.round(value) !== Math.round(point.target)) point.glow = 1;
      point.target = value;
    });
    if (replicas) this.replicas = replicas;
    Object.assign(this, { source, field, step });
  }

  burst(count, color) {
    if (calm()) return;
    const y = this.points ? 0 : this.planY;
    for (let i = 0; i < count; i += 1) {
      const angle = Math.random() * TURN, speed = 0.4 + 1.3 * Math.random();
      this.sparks.push({ x: 0, y, z: 0, vx: speed * Math.cos(angle), vy: 0.5 * (Math.random() - 0.35), vz: speed * Math.sin(angle), life: 1, color });
    }
    this.sparks = this.sparks.slice(-240);
  }

  finish(status) {
    this.done = status;
    this.doneAt = performance.now();
    if (status === "optimal") {
      this.bound = this.best;
      this.planGlow = this.limitGlow = 1.6;
      this.burst(110, this.tints.light);
    }
    this.wake();
  }

  // Heights run from the floor of the picture to the best plan. The floor lies a little below
  // the root of the tree, so that the first weak limits do not flatten everything else.
  level(value) {
    return Math.max(-0.05, (value - this.floor) / this.span * HEIGHT * 0.9);
  }
  scale(ease) {
    if (this.base === null) return;
    const root = this.nodes.values().next().value?.bound;
    const start = Number.isFinite(root) ? root : this.bound ?? this.base;
    const top = this.best ?? this.bound ?? start;
    const span = Math.max(top - start, 1e-9 * Math.max(1, Math.abs(top)));
    const floor = Math.max(this.base, start - 0.3 * span);
    if (this.floor === null || this.best === null || !this.scaled) {
      this.floor = floor;
      this.span = top - floor || span;
    } else {
      // The glass drops first. The scale follows, so that the drop can be seen.
      this.floor = mix(this.floor, floor, ease(1.1));
      this.span = mix(this.span, Math.max(top - floor, 1e-12), ease(1.1));
    }
    this.scaled = this.best !== null;
  }

  // Directions are shared out by the number of leaves below, so busy parts get more room.
  arrange() {
    const all = [...this.nodes.values()];
    for (let i = all.length - 1; i >= 0; i -= 1) all[i].leaves = 0;
    for (let i = all.length - 1; i >= 0; i -= 1) {
      const node = all[i];
      node.leaves = Math.max(1, node.leaves);
      if (node.above) node.above.leaves += node.leaves ** 0.85;
    }
    const roots = all.filter(n => !n.above);
    const divide = (group, from, to) => {
      const total = group.reduce((sum, n) => sum + n.leaves ** 0.85, 0);
      let at = from;
      for (const n of group) { n.from = at; at += (to - from) * n.leaves ** 0.85 / total; n.to = at; }
    };
    divide(roots, 0, TURN);
    for (const node of all) {
      const angle = (node.from + node.to) / 2 + 0.05 * node.depth;
      const reach = 1.9 * (1 - Math.exp(-node.depth / 8));
      node.tx = reach * Math.cos(angle);
      node.tz = reach * Math.sin(angle);
      divide(node.kids, node.from, node.to);
    }
  }

  wake() {
    if (this.running) return;
    this.running = true;
    this.slow = 0;
    this.last = performance.now();
    const frame = now => {
      if (!this.canvas.isConnected || document.hidden) { this.running = false; return; }
      this.slow = now - this.last > 300 ? this.slow + 1 : 0;
      if (this.slow > 5 && this.onslow()) { this.running = false; return; }
      const dt = Math.min(0.05, (now - this.last) / 1000);
      this.last = now;
      this.idle += dt;
      this.draw(dt, now / 1000);
      // A finished scene keeps turning for a moment and then rests.
      if (this.done && this.idle > (calm() ? 1 : 14) && now - this.doneAt > 14000) { this.running = false; return; }
      requestAnimationFrame(frame);
    };
    requestAnimationFrame(frame);
  }

  draw(dt, time) {
    const { gl, canvas, dots, lines, tints } = this;
    const ratio = Math.min(2, devicePixelRatio || 1);
    const [width, height] = [Math.round(canvas.clientWidth * ratio), Math.round(canvas.clientHeight * ratio)];
    if (!width || !height || gl.isContextLost()) return;
    if (canvas.width !== width || canvas.height !== height) { canvas.width = width; canvas.height = height; }
    const ease = speed => (calm() ? 1 : 1 - Math.exp(-dt * speed));
    if (!calm() && !this.held && this.idle > 0.4) this.yaw += dt * 0.16;
    dots.clear(); lines.clear();
    const glasses = this.points ? this.sphere(ease) : this.tree(ease, time);

    for (const s of this.sparks) {
      s.x += s.vx * dt; s.y += s.vy * dt; s.z += s.vz * dt; s.vx *= 0.985; s.vz *= 0.985; s.life -= dt * 0.9;
      if (s.life > 0) dots.add(s.x, s.y, s.z, s.color, s.life, 0.05);
    }
    this.sparks = this.sparks.filter(s => s.life > 0);

    const wide = width / height;
    this.arrive = mix(this.arrive, 1, ease(1.5));
    const distance = (this.points ? 5.1 : 5.6) * Math.max(1, 1.25 / wide) * this.arrive;
    const camera = this.camera(wide, distance, this.points ? 0 : HEIGHT * 0.42);
    gl.viewport(0, 0, width, height);
    gl.disable(gl.DEPTH_TEST);
    gl.disable(gl.BLEND);
    gl.useProgram(this.programs.back.p);
    gl.uniform3fv(this.programs.back.uniforms.inner, tints.inner);
    gl.uniform3fv(this.programs.back.uniforms.outer, tints.outer);
    gl.bindVertexArray(this.squares.back);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    // Light adds up. Nothing hides anything else, so no sorting is needed.
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.ONE, gl.ONE);
    const stream = (name, mode) => {
      const batch = this[name], { p, uniforms } = this.programs[name];
      if (!batch.count) return;
      gl.useProgram(p);
      gl.uniformMatrix4fv(uniforms.camera, false, camera);
      gl.uniform1f(uniforms.zoom, height * 1.5);
      gl.uniform1f(uniforms.middle, distance);
      gl.bindVertexArray(this.stream[name].array);
      gl.bindBuffer(gl.ARRAY_BUFFER, this.stream[name].buffer);
      gl.bufferData(gl.ARRAY_BUFFER, batch.data.subarray(0, 8 * batch.count), gl.DYNAMIC_DRAW);
      gl.drawArrays(mode, 0, batch.count);
    };
    const { p, uniforms } = this.programs.glass;
    gl.useProgram(p);
    gl.uniformMatrix4fv(uniforms.camera, false, camera);
    gl.uniform1f(uniforms.time, calm() ? 0 : time);
    gl.bindVertexArray(this.squares.glass);
    for (const [y, radius, color, strength] of glasses) {
      gl.uniform1f(uniforms.height, y);
      gl.uniform1f(uniforms.radius, radius);
      gl.uniform3fv(uniforms.tint, color);
      gl.uniform1f(uniforms.strength, strength);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    }
    stream("lines", gl.LINES);
    stream("dots", gl.POINTS);
  }

  tree(ease, time) {
    const { dots, lines, tints } = this;
    this.scale(ease);
    if (this.dirty && performance.now() - this.arranged > 160) { this.arrange(); this.dirty = false; this.arranged = performance.now(); }
    const planY = this.best === null || this.base === null ? HEIGHT : Math.min(2.6, this.level(this.best));
    const limitY = this.bound === null || this.base === null ? 0 : Math.min(this.level(this.bound), planY);
    this.planY = mix(this.planY, planY, ease(3.2));
    this.limitY = mix(this.limitY, limitY, ease(3.2));
    this.planGlow *= 1 - ease(1.6);
    this.limitGlow *= 1 - ease(1.6);

    // The stem: each ring is a round of cuts that raised the limit before branching began.
    const root = this.nodes.values().next().value;
    const top = root ? root.y : this.limitY;
    if (this.base !== null) {
      lines.line([0, 0, 0], [0, top, 0], tints.limit, 0.15, 0.7);
      for (const bound of this.trunk) {
        const y = Math.min(this.level(bound), top);
        if (y < 0) continue;
        lines.ring(y, 0.1 + 0.05 * Math.sin(9 * y), tints.limit, 0.42, 32);
      }
    }
    const near = ease(4.5), rest = 1 - ease(1.4), sleep = this.done ? 0.62 : 1;
    const path = new Set();
    for (let n = this.focus; n && !this.done; n = n.above) path.add(n);
    for (const node of this.nodes.values()) {
      const over = this.best !== null && node.bound >= this.best;
      const y = Number.isFinite(node.bound) && this.base !== null ? Math.min(this.level(node.bound), over ? this.planY + 0.04 : 2.6) : node.above?.y ?? 0;
      node.x = mix(node.x, node.tx, near);
      node.y = mix(node.y, y, near);
      node.z = mix(node.z, node.tz, near);
      node.glow *= rest;
      const lost = node.state === CUT_OFF || over && node.state === OPEN;
      node.fade = mix(node.fade, lost ? 0.16 : 1, ease(1.2));
      const active = path.has(node);
      const color = active ? tints.light : lost ? tints.dim : node.state === SOLUTION ? tints.plan : node.state === OPEN ? tints.open : tints.branch;
      const alpha = Math.min(1, (0.36 + 0.42 * node.glow + (active ? 0.4 : 0)) * node.fade * sleep);
      dots.add(node.x, node.y, node.z, color, node.state === SOLUTION ? 1 : alpha, node.state === SOLUTION ? 0.1 : 0.032 + 0.024 * node.glow + (active ? 0.016 : 0));
      if (node.above) {
        const a = node.above, strength = Math.min(0.8, (active ? 0.75 : 0.2 + 0.45 * node.glow) * node.fade * sleep);
        // Bend each branch upward a little, as a plant would.
        const middle = [(a.x + node.x) / 2 * 1.04, mix(a.y, node.y, 0.36), (a.z + node.z) / 2 * 1.04];
        lines.line([a.x, a.y, a.z], middle, color, 0.55 * strength, 0.8 * strength);
        lines.line(middle, [node.x, node.y, node.z], color, 0.8 * strength, strength);
      }
    }
    if (this.focus && !this.done) dots.add(this.focus.x, this.focus.y, this.focus.z, tints.light, 0.8 + 0.2 * Math.sin(6 * time), 0.12);
    const out = [];
    if (this.base !== null || this.best === null) out.push([this.limitY, 2.15, tints.limit, (this.bound === null ? 0.35 : 0.8) + this.limitGlow]);
    if (this.best !== null) out.push([this.planY, 2.15, tints.plan, 0.95 + 1.2 * this.planGlow]);
    return out;
  }

  sphere(ease) {
    const { dots, lines, tints } = this;
    const near = ease(9), rest = 1 - ease(1.8);
    const place = point => {
      const r = 1.45 * point.reach, y = 1.45 * (2 * point.value - 1) * Math.sqrt(1 - point.reach ** 2);
      return [r * Math.cos(point.turn), y, r * Math.sin(point.turn)];
    };
    for (const y of [-0.9, -0.5, 0, 0.5, 0.9]) lines.ring(1.45 * y, 1.45 * Math.sqrt(1 - y * y), tints.branch, y ? 0.08 : 0.24, 96);
    for (let k = 0; k < 6; k += 1) {
      const angle = k / 6 * Math.PI;
      for (let i = 0; i < 64; i += 1) {
        const [a, b] = [i / 64 * TURN, (i + 1) / 64 * TURN];
        const at = u => [1.45 * Math.cos(u) * Math.cos(angle), 1.45 * Math.sin(u), 1.45 * Math.cos(u) * Math.sin(angle)];
        lines.line(at(a), at(b), tints.branch, 0.05);
      }
    }
    const spots = this.points.map(point => {
      point.value = mix(point.value, point.target, near);
      point.glow *= rest;
      return place(point);
    });
    const thin = Math.min(1, 260 / Math.max(1, this.edges.length));
    for (const [a, b] of this.edges) {
      const apart = Math.abs(this.points[a].value - this.points[b].value);
      const strength = (0.05 + 0.6 * apart ** 3) * (0.12 + 0.88 * thin);
      // Each end takes the color of its side, so a cut line runs from one color to the other.
      const ends = [a, b].map(i => blend(tints.branch, this.points[i].value > 0.5 ? tints.limit : tints.plan, Math.abs(2 * this.points[i].value - 1)));
      lines.add(...spots[a], ends[0], strength);
      lines.add(...spots[b], ends[1], strength);
    }
    const size = Math.max(0.03, Math.min(0.09, 1.5 / Math.sqrt(this.points.length)));
    this.points.forEach((point, i) => {
      const side = 2 * point.value - 1;
      const color = blend(tints.light, side > 0 ? tints.limit : tints.plan, Math.min(1, 1.4 * Math.abs(side)));
      dots.add(...spots[i], color, 0.5 + 0.4 * point.glow, size * (1 + 0.9 * point.glow));
    });
    const best = Math.min(...this.replicas);
    this.replicas.forEach((level, i) => {
      const angle = i / this.replicas.length * TURN;
      const y = 0.62 * level - 0.12, r = 2.05;
      const at = [r * Math.cos(angle), y, r * Math.sin(angle)];
      const first = level === best;
      dots.add(...at, first ? tints.light : tints.open, first ? 1 : 0.45, first ? 0.12 : 0.045);
      lines.line([at[0], -0.12, at[2]], at, tints.open, 0.04, 0.24);
    });
    if (this.replicas.length) lines.ring(-0.12, 2.05, tints.open, 0.16, 128);
    return [];
  }

  camera(wide, distance, middle) {
    const [cy, sy, cp, sp] = [Math.cos(this.yaw), Math.sin(this.yaw), Math.cos(this.pitch), Math.sin(this.pitch)];
    const eye = [distance * cp * sy, middle + distance * sp, distance * cp * cy];
    const z = [cp * sy, sp, cp * cy];
    const x = [cy, 0, -sy];
    const y = [z[1] * x[2] - z[2] * x[1], z[2] * x[0] - z[0] * x[2], z[0] * x[1] - z[1] * x[0]];
    const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
    const f = 1 / Math.tan(0.36), near = 0.1, far = 40;
    const v = [x[0], y[0], z[0], 0, x[1], y[1], z[1], 0, x[2], y[2], z[2], 0, -dot(x, eye), -dot(y, eye), -dot(z, eye), 1];
    const p = [f / wide, 0, 0, 0, 0, f, 0, 0, 0, 0, (far + near) / (near - far), -1, 0, 0, 2 * far * near / (near - far), 0];
    const out = new Float32Array(16);
    for (let i = 0; i < 4; i += 1) for (let j = 0; j < 4; j += 1) for (let k = 0; k < 4; k += 1) out[4 * i + j] += p[4 * k + j] * v[4 * i + k];
    return out;
  }
}
