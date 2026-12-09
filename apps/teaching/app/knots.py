"""The curve you draw (Sam, 2026-12-09): one small editor for each parameter of a page that
changes by "A curve you draw" (paths.py).

The editor plots the parameter over the years it changes: the straight line from the value at
the start to the value at the end. A click on the line adds a knot there (three at most); a
knot is dragged anywhere in the plot, keeps its distance from the ends and the other knots,
and is removed by a double click (or Delete). The curve is the natural cubic spline through
the two ends and the knots (`paths.spline`); the dots are the values the steps take (each at
its middle year).

- The y axis is the parameter's whole range, the model's own (the slider's, which a values
  file must also keep to). Measured (docs/design/scripts/time-varying/ranges.py): no single
  parameter held at either end of its range for 10 years moves the population by more than
  x1.29 or x0.81, nor a swing to it by one knot by more than x1.85 or x0.54 by year 50; all of
  them at their ends together double the population every 11 years or halve it every 9.
- The knots are kept in a hidden text input, `k_…` (paths.knots_id), as JSON:
  [[share of the years of change, value], …]. So a settings file saves and loads them as it
  does any input, and the server reads them with `read`.
- The server sends each editor its frame (`frame`: the years, the two ends, the step width
  and the number of steps) whenever one of them changes; the editor draws and handles the
  pointer and the keyboard itself, so a drag is smooth, and it sends the knots when a drag
  ends.
"""

import json

from shiny import ui

import paths

JS = r"""
(function () {
  const NS = "http://www.w3.org/2000/svg";
  // margins in screen pixels: the plot is drawn at its own width, so its text stays readable
  const M = {l: 32, r: 10, t: 12, b: 26};
  const GAP = %(gap)s, MAX = %(max)s;
  const editors = {}, frames = {};

  // the natural cubic spline through (xs, ys) at x: as paths.spline
  function spline(xs, ys, x) {
    const m = xs.length - 1;
    x = Math.min(Math.max(x, xs[0]), xs[m]);
    const h = [], sec = new Array(m + 1).fill(0);
    for (let j = 0; j < m; j++) h.push(xs[j + 1] - xs[j]);
    if (m > 1) {
      // tridiagonal system for the inner second derivatives (Thomas)
      const a = [], b = [], c = [], d = [];
      for (let j = 0; j < m - 1; j++) {
        a.push(j ? h[j] : 0); b.push(2 * (h[j] + h[j + 1])); c.push(j < m - 2 ? h[j + 1] : 0);
        d.push(6 * ((ys[j + 2] - ys[j + 1]) / h[j + 1] - (ys[j + 1] - ys[j]) / h[j]));
      }
      for (let j = 1; j < m - 1; j++) {
        const w = a[j] / b[j - 1]; b[j] -= w * c[j - 1]; d[j] -= w * d[j - 1];
      }
      sec[m - 1] = d[m - 2] / b[m - 2];
      for (let j = m - 3; j >= 0; j--) sec[j + 1] = (d[j] - c[j] * sec[j + 2]) / b[j];
    }
    let j = 0;
    while (j < m - 1 && x >= xs[j + 1]) j++;
    const t0 = xs[j + 1] - x, t1 = x - xs[j];
    return (sec[j] * t0 ** 3 + sec[j + 1] * t1 ** 3) / (6 * h[j])
      + (ys[j] / h[j] - sec[j] * h[j] / 6) * t0 + (ys[j + 1] / h[j] - sec[j + 1] * h[j] / 6) * t1;
  }
  window.knotSpline = spline;          // for the app's checks (tools/smoke.py)
  window.knotEditors = editors;

  function ticks(lo, hi, n) {
    const raw = (hi - lo) / n, p = Math.pow(10, Math.floor(Math.log10(raw)));
    const step = [1, 2, 2.5, 5, 10].map(s => s * p).find(s => s >= raw);
    const out = [];
    for (let v = Math.ceil(lo / step - 1e-9) * step; v <= hi + 1e-9; v += step) out.push(+v.toFixed(10));
    return out;
  }
  const fmt = v => (Math.abs(v) >= 100 ? v.toFixed(0) : +v.toFixed(2)).toString();

  function el(name, attrs, parent) {
    const e = document.createElementNS(NS, name);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(e);
    return e;
  }

  class Editor {
    constructor(box) {
      this.box = box;
      this.id = box.dataset.for;
      this.input = document.getElementById(this.id);
      this.lo = +box.dataset.lo; this.hi = +box.dataset.hi; this.step = +box.dataset.step;
      this.name = box.dataset.label;
      this.knots = this.read();
      this.active = -1; this.drag = -1;
      this.W = 300; this.H = 160;
      this.svg = el("svg", {viewBox: "0 0 300 160", class: "knot-svg", tabindex: 0,
                            role: "application"}, null);
      box.querySelector(".knot-plot").appendChild(this.svg);
      const reset = box.querySelector(".knot-reset");
      if (reset) reset.addEventListener("click", () => { this.knots = []; this.write(); this.draw(); });
      this.svg.addEventListener("pointerdown", e => this.down(e));
      this.svg.addEventListener("pointermove", e => this.move(e));
      this.svg.addEventListener("pointerup", e => this.up(e));
      this.svg.addEventListener("pointercancel", e => this.up(e));
      this.svg.addEventListener("keydown", e => this.key(e));
      // drawn again when its width changes, and when it is first shown (a hidden plot has none)
      if (window.ResizeObserver) new ResizeObserver(() => this.draw()).observe(box);
      // a settings file sets the hidden input: draw what it holds
      if (window.jQuery) jQuery(this.input).on("change", () => {
        if (!this.writing) { this.knots = this.read(); this.draw(); }
      });
      this.draw();
    }
    read() {
      try {
        const k = JSON.parse(this.input.value || "[]");
        return Array.isArray(k) ? k.filter(p => Array.isArray(p) && p.length === 2
          && isFinite(p[0]) && isFinite(p[1])).map(p => [+p[0], +p[1]]).slice(0, MAX) : [];
      } catch (err) { return []; }
    }
    write() {
      this.writing = true;
      this.input.value = JSON.stringify(this.knots.map(([t, y]) => [+t.toFixed(4), y]));
      if (window.jQuery) jQuery(this.input).trigger("change");
      this.writing = false;
    }
    get f() { return frames[this.id]; }
    sx(year) { const f = this.f; return M.l + (year - f.a) / (f.b - f.a) * (this.W - M.l - M.r); }
    sy(v) { return this.H - M.b - (v - this.lo) / (this.hi - this.lo) * (this.H - M.t - M.b); }
    year(px) { const f = this.f; return f.a + (px - M.l) / (this.W - M.l - M.r) * (f.b - f.a); }
    value(py) { return this.lo + (this.H - M.b - py) / (this.H - M.t - M.b) * (this.hi - this.lo); }
    clip(v) { return Math.min(Math.max(v, this.lo), this.hi); }
    round(v) { return this.clip(+(Math.round(v / this.step) * this.step).toFixed(6)); }
    at(year) {
      const f = this.f, k = this.knots;
      const xs = [f.a, ...k.map(p => f.a + p[0] * (f.b - f.a)), f.b];
      const ys = [f.start, ...k.map(p => p[1]), f.end];
      return this.clip(spline(xs, ys, year));
    }
    point(e) {
      const p = this.svg.createSVGPoint(); p.x = e.clientX; p.y = e.clientY;
      return p.matrixTransform(this.svg.getScreenCTM().inverse());
    }
    // a knot's share of the years, snapped to a whole year, kept GAP from its neighbours
    place(i, tau) {
      const f = this.f, span = f.b - f.a;
      if (span >= 5) tau = Math.round(tau * span) / span;
      const lo = (i > 0 ? this.knots[i - 1][0] : 0) + GAP;
      const hi = (i < this.knots.length - 1 ? this.knots[i + 1][0] : 1) - GAP;
      return Math.min(Math.max(tau, lo), hi);
    }
    // the knot under a point (by position: with the pointer captured, a click's target is the
    // whole plot, not the knot), or -1
    knotAt(p) {
      const f = this.f;
      let best = -1, near = 9;
      this.knots.forEach(([tau, v], i) => {
        const d = Math.hypot(this.sx(f.a + tau * (f.b - f.a)) - p.x, this.sy(v) - p.y);
        if (d < near) { near = d; best = i; }
      });
      return best;
    }
    down(e) {
      const f = this.f;
      if (!f || f.b <= f.a) return;
      const p = this.point(e), hit = this.knotAt(p);
      if (hit >= 0) {
        // a second press on the same knot soon after the first: a double click (or tap)
        const now = Date.now();
        if (this.tap && this.tap.i === hit && now - this.tap.t < 450) {
          this.tap = null; this.knots.splice(hit, 1); this.active = -1;
          this.write(); this.draw(); e.preventDefault();
          return;
        }
        this.tap = {i: hit, t: now};
        this.drag = this.active = hit;
      } else {
        const yr = this.year(p.x);
        if (this.knots.length >= MAX || yr <= f.a || yr >= f.b) return;
        if (Math.abs(p.y - this.sy(this.at(yr))) > 12) return;     // on the line only
        let tau = (yr - f.a) / (f.b - f.a);
        const all = [0, ...this.knots.map(k => k[0]), 1];
        if (all.some(t => Math.abs(t - tau) < GAP)) return;          // too near a knot or end
        this.knots.push([tau, this.round(this.at(yr))]);
        this.knots.sort((x, y) => x[0] - y[0]);
        this.drag = this.active = this.knots.findIndex(k => k[0] === tau);
        this.knots[this.drag][0] = this.place(this.drag, tau);
        this.moved = true;
      }
      this.svg.setPointerCapture(e.pointerId);
      e.preventDefault();
      this.draw();
    }
    move(e) {
      if (this.drag < 0) {
        const a = this.f ? this.knotAt(this.point(e)) : -1;
        if (a !== this.active) { this.active = a; this.draw(); }
        return;
      }
      const f = this.f, p = this.point(e);
      const k = this.knots[this.drag];
      k[0] = this.place(this.drag, (this.year(p.x) - f.a) / (f.b - f.a));
      k[1] = this.round(this.value(p.y));
      this.moved = true;
      this.draw();
    }
    up(e) {
      if (this.drag < 0) return;
      this.drag = -1;
      if (this.moved) this.write();
      this.moved = false;
      this.draw();
    }
    key(e) {
      const f = this.f;
      if (!f || f.b <= f.a) return;
      const i = this.active, span = f.b - f.a;
      if (i < 0 && (e.key === "Enter" || e.key === "+")) {
        // a knot in the middle of the widest gap
        if (this.knots.length >= MAX) return;
        const all = [0, ...this.knots.map(k => k[0]), 1];
        let w = 0, at = 0.5;
        for (let j = 0; j < all.length - 1; j++)
          if (all[j + 1] - all[j] > w) { w = all[j + 1] - all[j]; at = (all[j] + all[j + 1]) / 2; }
        if (w < 2 * GAP) return;
        this.knots.push([at, this.round(this.at(f.a + at * span))]);
        this.knots.sort((x, y) => x[0] - y[0]);
        this.active = this.knots.findIndex(k => k[0] === at);
      } else if (i >= 0) {
        const k = this.knots[i], big = e.shiftKey ? 10 : 1;
        if (e.key === "ArrowUp") k[1] = this.round(k[1] + big * this.step);
        else if (e.key === "ArrowDown") k[1] = this.round(k[1] - big * this.step);
        else if (e.key === "ArrowRight") k[0] = this.place(i, k[0] + big / span);
        else if (e.key === "ArrowLeft") k[0] = this.place(i, k[0] - big / span);
        else if (e.key === "Delete" || e.key === "Backspace") { this.knots.splice(i, 1); this.active = -1; }
        else if (e.key === "Tab") { this.active = e.shiftKey ? i - 1 : (i + 1 < this.knots.length ? i + 1 : -1);
                                    if (this.active >= 0) e.preventDefault(); this.draw(); return; }
        else return;
      } else if (e.key === "Tab" && !e.shiftKey && this.knots.length) {
        this.active = 0; e.preventDefault(); this.draw(); return;
      } else return;
      e.preventDefault();
      this.write(); this.draw();
    }
    draw() {
      const s = this.svg, f = this.f;
      const w = Math.round(this.box.querySelector(".knot-plot").getBoundingClientRect().width);
      if (w < 60) return;                                   // hidden: drawn when shown
      const W = this.W = w, H = this.H = Math.round(Math.min(190, Math.max(130, 0.55 * w)));
      s.setAttribute("viewBox", `0 0 ${W} ${H}`);
      while (s.firstChild) s.removeChild(s.firstChild);
      if (!f) return;
      const note = this.box.querySelector(".knot-note");
      el("rect", {x: M.l, y: M.t, width: W - M.l - M.r, height: H - M.t - M.b,
                  class: "knot-frame"}, s);
      for (const v of ticks(this.lo, this.hi, 4)) {
        el("line", {x1: M.l, x2: W - M.r, y1: this.sy(v), y2: this.sy(v), class: "knot-grid"}, s);
        el("text", {x: M.l - 5, y: this.sy(v) + 3.5, class: "knot-tick", "text-anchor": "end"}, s)
          .textContent = fmt(v);
      }
      if (f.b <= f.a) {
        el("text", {x: W / 2, y: H / 2, class: "knot-tick", "text-anchor": "middle"}, s)
          .textContent = `The value jumps at year ${fmt(f.a)}: no curve to draw`;
        s.setAttribute("aria-label", this.name + ": the value jumps; no curve to draw");
        return;
      }
      for (const yr of ticks(f.a, f.b, 4)) {
        el("text", {x: this.sx(yr), y: H - M.b + 15, class: "knot-tick", "text-anchor": "middle"}, s)
          .textContent = fmt(yr);
      }
      el("text", {x: 2, y: H - 8, class: "knot-tick", "text-anchor": "start"}, s).textContent = "year";
      if (this.knots.length) {
        el("line", {x1: this.sx(f.a), y1: this.sy(f.start), x2: this.sx(f.b), y2: this.sy(f.end),
                    class: "knot-line"}, s);
      }
      let d = "";
      for (let j = 0; j <= 120; j++) {
        const yr = f.a + j / 120 * (f.b - f.a);
        d += (j ? "L" : "M") + this.sx(yr).toFixed(2) + "," + this.sy(this.at(yr)).toFixed(2);
      }
      el("path", {d: d, class: "knot-curve"}, s);
      // the values the steps take, each at its middle year
      for (let t = 0; t < f.steps; t++) {
        const mid = (t + 0.5) * f.n;
        if (mid > f.a && mid < f.b) el("circle", {cx: this.sx(mid), cy: this.sy(this.at(mid)), r: 2.2,
                                                  class: "knot-step"}, s);
      }
      for (const [yr, v] of [[f.a, f.start], [f.b, f.end]])
        el("circle", {cx: this.sx(yr), cy: this.sy(v), r: 4, class: "knot-end"}, s);
      const said = [];
      this.knots.forEach(([tau, v], i) => {
        const yr = f.a + tau * (f.b - f.a);
        const c = el("circle", {cx: this.sx(yr), cy: this.sy(v), r: 6.5, "data-i": i,
                                class: "knot" + (i === this.active ? " knot-on" : "")}, s);
        el("title", {}, c).textContent = `Year ${fmt(yr)}: ${fmt(v)}`;
        said.push(`year ${fmt(yr)}, ${fmt(v)}`);
        if (i === this.active) {
          const x = Math.min(Math.max(this.sx(yr), M.l + 30), W - M.r - 30);
          const y = this.sy(v) < M.t + 20 ? this.sy(v) + 20 : this.sy(v) - 11;
          el("text", {x: x, y: y, class: "knot-label", "text-anchor": "middle"}, s)
            .textContent = `year ${fmt(yr)}: ${fmt(v)}`;
        }
      });
      s.setAttribute("aria-label", `${this.name}, from ${fmt(f.start)} at year ${fmt(f.a)} to `
        + `${fmt(f.end)} at year ${fmt(f.b)}` + (said.length ? `; knots at ${said.join("; ")}` : "")
        + ". Click on the line, or press Enter, to add a knot; drag it, or Tab to it and use the "
        + "arrow keys; double-click or Delete removes it.");
      if (note) note.textContent = this.knots.length >= MAX ? "Three knots: the most." : "";
    }
  }

  function setup() {
    document.querySelectorAll(".knot-editor").forEach(b => {
      if (!editors[b.dataset.for]) editors[b.dataset.for] = new Editor(b);
    });
  }
  function register() {
    Shiny.addCustomMessageHandler("knot-frame", function (m) {
      frames[m.id] = m;
      setup();
      if (editors[m.id]) editors[m.id].draw();
    });
  }
  if (window.Shiny && Shiny.addCustomMessageHandler) register();
  else document.addEventListener("DOMContentLoaded", register);
  document.addEventListener("DOMContentLoaded", setup);
})();
""" % {"gap": paths.KNOT_GAP, "max": paths.MAX_KNOTS}

CSS = """
.knot-editor {margin: .25rem 0 .6rem;}
.knot-editor .knot-name {font-size: .8rem; margin-bottom: .1rem;}
.knot-svg {width: 100%; height: auto; display: block; touch-action: none; user-select: none;
           -webkit-user-select: none; outline: none;}
.knot-svg:focus-visible {outline: 2px solid #2563eb; outline-offset: 2px;}
.knot-frame {fill: #fff; stroke: #d1d5db; stroke-width: 1;}
.knot-grid {stroke: #eef0f3; stroke-width: 1;}
.knot-tick {font-size: 10px; fill: #6b7280;}
.knot-line {stroke: #9ca3af; stroke-width: 1.2; stroke-dasharray: 4 3; fill: none;}
.knot-curve {stroke: #2563eb; stroke-width: 2; fill: none; cursor: copy;}
.knot-step {fill: #374151;}
.knot-end {fill: #374151; stroke: #fff; stroke-width: 1.5;}
.knot {fill: #2563eb; stroke: #fff; stroke-width: 2; cursor: grab;}
.knot-on {fill: #1e40af;}
.knot-label {font-size: 10.5px; fill: #111827; paint-order: stroke; stroke: #fff;
             stroke-width: 3px;}
.knot-foot {display: flex; justify-content: space-between; align-items: center;
            font-size: .72rem; color: #6b7280;}
"""


def editor(i, label, lo, hi, step):
    """The editor of parameter `i` (a slider's id), and its hidden input of knots."""
    k = paths.knots_id(i)
    return ui.div(
        ui.div(label, class_="knot-name"),
        ui.div(class_="knot-plot"),
        ui.div(ui.span(class_="knot-note"),
               ui.tags.button("Straight line", type="button",
                              class_="btn btn-link btn-sm p-0 knot-reset"),
               class_="knot-foot"),
        # the knots, as JSON: hidden, but an input like any other (settings, the server)
        ui.div(ui.input_text(k, f"Knots of the curve: {label}", value="[]"),
               style="display:none"),
        class_="knot-editor", data_for=k, data_lo=f"{lo:g}", data_hi=f"{hi:g}",
        data_step=f"{step:g}", data_label=label)


def read(text, lo, hi):
    """The knots an editor holds (its input's JSON), made safe (paths.clean_knots)."""
    try:
        raw = json.loads(text or "[]")
    except (TypeError, ValueError):
        return ()
    return paths.clean_knots(raw if isinstance(raw, list) else (), lo, hi)


def frame(i, a, b, start, end, n, steps):
    """The message that draws parameter i's editor: its years, its two ends, the steps."""
    return {"id": paths.knots_id(i), "a": float(a), "b": float(b), "start": float(start),
            "end": float(end), "n": float(n), "steps": int(steps)}
