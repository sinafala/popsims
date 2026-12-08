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
  const CONFIG = {responsive: true, displaylogo: false};
  // Rotating a panel turns the others of its group.
  function link(el, m) {
    if (!m.group || el.dataset.linked || !el.on) return;
    el.dataset.linked = "1";
    const ids = groups[m.group] = groups[m.group] || [];
    if (!ids.includes(m.id)) ids.push(m.id);
    el.on("plotly_relayout", function (ev) {
      const cam = ev["scene.camera"];
      if (!cam || el.dataset.applying) return;      // set by code, not by the user
      for (const other of groups[m.group]) {
        const o = document.getElementById(other);
        // a panel with nothing drawn (no scene) has no camera to set
        if (other === m.id || !o || !o.data || !o.data.length) continue;
        const now = o.layout && o.layout.scene && o.layout.scene.camera;
        if (same(now, cam)) continue;
        o.dataset.applying = "1";
        const done = function () { delete o.dataset.applying; };
        Plotly.relayout(o, {"scene.camera": cam}).then(done, done);
      }
    });
  }
  function setup() {
    Shiny.addCustomMessageHandler("surface", function (m) {
      const el = document.getElementById(m.id);
      if (!el) return;
      m.layout.uirevision = m.group || m.id;        // keep the user's camera across updates
      // The data always has a value to draw: a surface with none makes Plotly's 3D drawing
      // throw, and after that no 3D panel on the page draws again, whatever it is given and
      // even if it is cleared first (tried, 2026-12-08). The server leaves such a surface out
      // (`drawable`), and the panel then shows a note in place of a scene.
      Plotly.react(el, m.data, m.layout, CONFIG);
      link(el, m);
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


NOTHING = "Nothing to show here: no value for this choice"


def drawable(data, layout):
    """`data` without the surfaces that have no value at all, and `layout`, with a note in the
    middle of the panel if that leaves nothing to draw. Plotly's 3D drawing fails on a surface
    with no value, and the panel's scene then draws nothing more (2026-12-08: HIV incidence in
    a scenario with no HIV, which broke all three of the Scenarios page's panels)."""
    keep = [t for t in data if t.get("type") != "surface" or _has_value(t.get("z"))]
    if any(t.get("type") == "surface" for t in keep):
        return keep, layout
    note = {"text": NOTHING, "xref": "paper", "yref": "paper", "x": 0.5, "y": 0.5,
            "showarrow": False, "font": {"size": 13, "color": "#6b7280"}}
    return [], dict(layout, annotations=[note])       # lines over a surface go with it


def _has_value(z):
    return z is not None and any(v is not None and np.isfinite(v)
                                 for row in z for v in np.ravel(row))


async def send(session, id, data, layout, group=None):
    """Draw (or redraw in place) panel `id`. `data` and `layout` are Plotly's; numpy arrays and
    NaN are converted (NaN becomes a gap). A surface with no value at all is not drawn: the
    panel says there is nothing to show (`drawable`)."""
    data, layout = drawable(data, layout)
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
