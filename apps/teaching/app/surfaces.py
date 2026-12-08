"""Rotatable age × time surfaces that keep their camera, from the scenario-surfaces prototype
(apps/teaching/prototypes/scenario-surfaces; docs/reviews/2026-12-03_teaching-app.md, step 2).

Plotly loads once with the page. A panel is a plain div; the server pushes its data with a
custom message, and Plotly.react redraws it in place, so a rotated camera survives every change
(`uirevision`). Panels in the same group share their camera: rotating one turns the others.
Works in Shiny and in Shinylive.

    surfaces.head()                       # once, in the page (ui.page_navbar(..., header=...))
    surfaces.panel("sf_a")                # a panel in the UI
    await surfaces.send(session, "sf_a", traces, layout, group="sf")   # from an effect
"""

import json

import numpy as np
from shiny import ui

from common import PLOTLY_JS, nan_to_none

_JS = r"""
(function () {
  const groups = {};          // group -> ids of its panels
  // Plotly.relayout is asynchronous, and the panel it changes then reports the change: a
  // camera copied to a panel must not be copied on from it (a flag lowered right after the
  // copies would be down by then, and the panels would copy to each other without end, a
  // freeze: found 2026-12-04). So a panel is marked while code sets its camera, and a panel
  // whose camera already matches is left alone.
  function same(a, b) {
    if (!a || !b) return false;
    for (const k of ["eye", "center", "up"]) {
      if (!a[k] || !b[k]) return false;
      for (const x of ["x", "y", "z"]) {
        if (Math.abs((a[k][x] || 0) - (b[k][x] || 0)) > 1e-9) return false;
      }
    }
    return true;
  }
  function setup() {
    Shiny.addCustomMessageHandler("surface", function (m) {
      const el = document.getElementById(m.id);
      if (!el) return;
      m.layout.uirevision = m.group || m.id;        // keep the user's camera across updates
      Plotly.react(el, m.data, m.layout, {responsive: true, displaylogo: false});
      if (m.group && !el.dataset.linked) {
        el.dataset.linked = "1";
        (groups[m.group] = groups[m.group] || []).push(m.id);
        el.on("plotly_relayout", function (ev) {
          const cam = ev["scene.camera"];
          if (!cam || el.dataset.applying) return;      // set by code, not by the user
          for (const other of groups[m.group]) {
            const o = document.getElementById(other);
            if (other === m.id || !o || !o.data) continue;
            const now = o.layout && o.layout.scene && o.layout.scene.camera;
            if (same(now, cam)) continue;
            o.dataset.applying = "1";
            const done = function () { delete o.dataset.applying; };
            Plotly.relayout(o, {"scene.camera": cam}).then(done, done);
          }
        });
      }
    });
    // a panel drawn while its tab was hidden has no size: resize when a tab is shown
    document.addEventListener("shown.bs.tab", function () {
      document.querySelectorAll(".surface-panel").forEach(function (el) {
        if (el.data && el.offsetParent !== null) Plotly.Plots.resize(el);
      });
    });
  }
  if (window.Shiny && Shiny.addCustomMessageHandler) setup();
  else document.addEventListener("DOMContentLoaded", setup);
})();
"""


def head():
    """Plotly and the panels' message handler, once per page."""
    return ui.head_content(ui.tags.script(src=PLOTLY_JS), ui.tags.script(_JS))


def panel(id, height=520):
    """An empty surface panel; `send` fills it."""
    return ui.div(id=id, class_="surface-panel", style=f"width:100%;height:{height}px;")


async def send(session, id, data, layout, group=None):
    """Draw (or redraw in place) panel `id`. `data` and `layout` are Plotly's; numpy arrays and
    NaN are converted (NaN becomes a gap)."""
    msg = {"id": id, "data": data, "layout": layout, "group": group}
    await session.send_custom_message("surface", json.loads(json.dumps(msg, default=_plain)))


def _plain(x):
    if isinstance(x, np.ndarray):
        return nan_to_none(x)
    if isinstance(x, np.generic):
        return x.item()
    raise TypeError(f"not JSON: {type(x)}")


def surface(Z, years, ages, ztitle, colorscale="Viridis", zmin=None, zmax=None, zmid=None,
            showscale=True):
    """A surface trace: Z (years, age groups) over years and age-group starts."""
    t = {"type": "surface", "x": [float(v) for v in years], "y": [float(v) for v in ages],
         "z": nan_to_none(np.asarray(Z, float).T), "colorscale": colorscale,
         "showscale": showscale, "colorbar": {"title": {"text": ztitle}, "len": 0.7},
         "hovertemplate": "Year %{x}<br>Age %{y}<br>" + ztitle + " %{z:.3~g}<extra></extra>"}
    for k, v in (("cmin", zmin), ("cmax", zmax), ("cmid", zmid)):
        if v is not None:
            t[k] = float(v)
    return t


def cohorts(Z, years, ages, n, every=10):
    """Birth cohorts along the Lexis diagonal: for cohorts born every `every` years, a line over
    the surface through (year, age, value). Z (years, age groups) on n-year groups."""
    years, ages = np.asarray(years, float), np.asarray(ages, float)
    Z = np.asarray(Z, float)
    out = []
    first, last = years[0] - ages[-1], years[-1]
    for b in np.arange(np.ceil(first / every) * every, last + 1e-9, every):
        xs, ys, zs = [], [], []
        for i, y in enumerate(years):
            a = y - b
            if a < 0 or a > ages[-1] + n:
                continue
            g = min(int(a // n), len(ages) - 1)
            if np.isfinite(Z[i, g]):
                xs.append(float(y)), ys.append(float(a)), zs.append(float(Z[i, g]))
        if len(xs) > 1:
            out.append({"type": "scatter3d", "mode": "lines", "x": xs, "y": ys, "z": zs,
                        "line": {"color": "#111827", "width": 3}, "showlegend": False,
                        "hovertemplate": f"Born {b:.0f}<br>Year %{{x}}<br>Age %{{y}}"
                                         "<extra></extra>"})
    return out


def layout(title, ztitle, zrange=None):
    """The panels' layout: a fixed camera to start from, axes titled."""
    z = {"title": {"text": ztitle}}
    if zrange is not None:
        z["range"] = [float(zrange[0]), float(zrange[1])]
    return {"title": {"text": title, "font": {"size": 13}},
            "margin": {"l": 0, "r": 0, "t": 36, "b": 0},
            "scene": {"xaxis": {"title": {"text": "Year"}},
                      "yaxis": {"title": {"text": "Age"}}, "zaxis": z,
                      # one shape for every panel: left to itself Plotly sizes each scene
                      # from its own data, so A and B could differ in shape (audit 2026-12-07)
                      "aspectmode": "cube",
                      "camera": {"eye": {"x": 1.6, "y": -1.6, "z": 0.9}}}}
