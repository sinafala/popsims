"""Constants and helpers shared by the app's UI and server modules."""

import functools
import inspect
import itertools
import json
import sys
from pathlib import Path
import traceback
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.layout_engine import ConstrainedLayoutEngine  # noqa: E402
import numpy as np
import warnings
from shiny import reactive, ui
from shiny.session import get_current_session

from rust import demog

# render.download still works in every Shiny version we target; silence its deprecation note
warnings.filterwarnings("ignore", message=".*render.download is deprecated.*")

# fixed dpi: shiny sizes the image in pixels from it, so text size is the same everywhere
plt.rcParams.update({"figure.dpi": 96, "font.size": 10, "axes.titlesize": 11,
                     "axes.labelsize": 10, "legend.fontsize": 9, "xtick.labelsize": 9,
                     "ytick.labelsize": 9})

FEMALE, MALE = 0, 1
COL_F, COL_M = "#c2410c", "#1d4ed8"
COL_DET, COL_STO = "#111827", "#2563eb"
GREY = "#6b7280"
MAX_KEEP_MICRO = 20
RUN_TOKENS = itertools.count()
MAX_ALIVE = 400_000
# Plotly (the rotatable 3D views): the desktop program carries a copy in `www/` beside the
# app's modules (apps/teaching/desktop/vendor), so that it works without the internet; the
# browser version and a run from the source load the same version from Plotly's CDN
PLOTLY_FILE = "plotly-2.35.2.min.js"
WWW = Path(__file__).resolve().parent / "www"
PLOTLY_LOCAL = (WWW / PLOTLY_FILE).is_file()
PLOTLY_JS = f"www/{PLOTLY_FILE}" if PLOTLY_LOCAL else f"https://cdn.plot.ly/{PLOTLY_FILE}"

# schedule plots: axes fill this fraction of the width, and the nudge buttons line up with it
AX_LEFT, AX_RIGHT = 0.08, 0.99
LABELS5 = [f"{a}-{a + 4}" for a in range(0, 100, 5)] + ["100+"]

CSS = """
.nudge-grid {display:grid; gap:0; margin-top:2px;}
.nudge-cell {display:flex; flex-direction:column; align-items:center; min-width:0;}
.nudge-cell .btn {padding:0 !important; font-size:9px !important; line-height:1.25 !important;
                  width:92%; min-width:0; margin:1px 0 !important;}
.nudge-lab {font-size:10px; color:#4b5563; white-space:nowrap; overflow:hidden;}
.readout {font-size:0.85rem;}
.card .nav-tabs .nav-link {padding:.45rem .6rem;}   /* sub-tabs fit one row at 1,440 px */
/* a section's pages (the second level, under the top bar): a row of pills above the page */
.section-pages > .nav-pills {margin-bottom:.75rem; gap:.25rem; flex-wrap:wrap;
                             border-bottom:1px solid #dee2e6; padding-bottom:.5rem;}
.section-pages > .nav-pills .nav-link {padding:.3rem .85rem;}
.cross-link {font-size:0.8rem; color:#4b5563; margin:-.4rem 0 .6rem;}
/* long tables scroll in a box, their header kept in view */
.scroll-box {overflow:auto; border-bottom:1px solid #dee2e6; margin-bottom:.75rem;}
.scroll-box table {margin-bottom:0;}
/* the Guide and About: a readable line length, tables with rules, a list of the page's topics */
.about-text, .guide-text {max-width:56rem;}
.about-text table, .guide-text table {font-size:0.9rem; margin:0 0 1rem; border-collapse:collapse;}
.about-text th, .about-text td, .guide-text th, .guide-text td {
  padding:.3rem .7rem .3rem 0; border-bottom:1px solid #dee2e6; vertical-align:top;}
.guide-text section {scroll-margin-top:1rem; margin-bottom:1.6rem;}
.guide-text h3 {font-size:1.25rem; margin-top:0; padding-top:.6rem; border-top:1px solid #dee2e6;}
.about-text h3 {font-size:1.25rem; margin-top:1.4rem;}
.guide-text h4 {font-size:1.02rem; margin-top:1.1rem;}
.guide-toc {font-size:0.9rem; margin-bottom:1rem; columns:16rem 3; column-gap:2rem;}
.guide-toc a {display:block; padding:.1rem 0; text-decoration:none;}
.guide-toc a:hover {text-decoration:underline;}
.guide-open {font-size:0.9rem; margin:-.2rem 0 .6rem;}
.paper-link {border:1px solid #dee2e6; border-radius:6px; padding:.7rem .9rem; margin:.4rem 0 1rem;
             background:#f8fafc;}
.nudge-choice .shiny-input-container {margin-bottom:0 !important; width:auto;}
.scroll-box thead th {position:sticky; top:0; background:#fff; z-index:1;}
/* the year-by-year table: wide, so smaller, with the year kept in view when it scrolls across */
.year-table table {font-size:0.8rem;}
.year-table td:first-child, .year-table th:first-child {position:sticky; left:0;
                                                        background:#fff; z-index:2;}
.year-table thead th:first-child {z-index:3;}
/* on a phone, figures of side-by-side panels are drawn stacked (common.grid): taller boxes */
@media (max-width: 600px) {
  #ps_overview {height:1500px !important;}
  #ps_partners {height:1100px !important;}
  #ob_mx {height:760px !important;}
  #ps_networks {height:640px !important;}
  #ps_family {height:700px !important;}
  #ps_partner_graph {height:760px !important;}
  #ps_chain {height:480px !important;}
  #ps_pyramids {height:800px !important;}
  #ps_sources {height:760px !important;}
  #ps_fertility {height:900px !important;}
  #ps_married_by_age {height:680px !important;}
  #ps_nuptiality {height:1000px !important;}
  #ps_structure {height:1000px !important;}
}
"""


# on a phone the menu folds behind a button: close it once a tab is chosen, so the tab shows
NAV_JS = """
document.addEventListener('click', function (e) {
  var a = e.target.closest('.navbar-collapse .nav-link');
  if (!a) return;
  var c = a.closest('.navbar-collapse');
  if (c && c.classList.contains('show') && window.bootstrap) {
    window.bootstrap.Collapse.getOrCreateInstance(c).hide();
  }
});
/* a link to a topic of the Guide (href "#gd-..."): show the Guide page that holds it, then
   scroll to it (a plain anchor cannot reach a topic on a page that is not shown) */
document.addEventListener('click', function (e) {
  var a = e.target.closest('a[href^="#gd-"]');
  if (!a) return;
  var t = document.getElementById(a.getAttribute('href').slice(1));
  if (!t) return;
  e.preventDefault();
  var pane = t.closest('.tab-pane');
  var show = function () { t.scrollIntoView({behavior: 'smooth', block: 'start'}); };
  if (pane && !pane.classList.contains('active')) {
    var links = document.querySelectorAll('#pg_pages .nav-link');
    for (var i = 0; i < links.length; i++) {
      if (links[i].getAttribute('data-value') === pane.getAttribute('data-value')) {
        links[i].click();
        setTimeout(show, 200);
        return;
      }
    }
  }
  show();
});
"""


# ----------------------------------------------------------------------------- the layout
# Three levels (Sam, 2026-12-08): the top bar has a section for each simulator, a section has
# a row of pages, and a page has its views (card tabs). A sidebar belongs to the Run button at
# its top and is shown only on the pages that button serves. The navsets' ids:
#   main      the sections: Projection & forecast | SPEHS | Guide | About
#   pf_pages  Projection & forecast's pages: Fertility | Mortality | Migration | Results |
#             Observation | Export (one sidebar for all of them)
#   ps_pages  SPEHS's pages: One run | Scenarios (each with its own sidebar)
#   pg_pages  the Guide's pages (guide.py): how to use the app and how its simulators work
# and, within pages, the views: res_tabs, ob_tabs, ps_tabs, sc_tabs. About (about.py) is a
# section without pages: who made the app, its licences and what this copy runs on.
PF, PS, PG = "Projection & forecast", "SPEHS", "Guide"
PAGES = {PF: ("pf_pages", ("Fertility", "Mortality", "Migration", "Results", "Observation",
                           "Export")),
         PS: ("ps_pages", ("One run", "Scenarios")),
         PG: ("pg_pages", ("Start here", "Projection & forecast", "Observation & HDSS", "SPEHS",
                           "SPEHR & downloads", "Data dictionaries"))}
# the paper on the simulators (docs/simulators, built by `make paper`), if this copy carries it
PAPER_FILE = "popsims-simulators.pdf"


def where(section, page):
    """How the texts name a page of another section: "Projection & forecast › Mortality"."""
    return f"{section} › {page}"


def goto(section, page):
    """Show `page` of `section` (a link from one section to another)."""
    ui.update_navset("main", selected=section)
    ui.update_navset(PAGES[section][0], selected=page)


def section_pages(section, *panels):
    """A section's row of pages."""
    return ui.div(ui.navset_pill(*panels, id=PAGES[section][0]), class_="section-pages")


def schedules_used(schedules, hidden, mortality, migration):
    """What a SPEHS run takes from Projection & forecast's pages, in a line: life expectancy
    from its Mortality, and from its Migration men's rates at their peak age. `schedules`: the
    reactive that gives them by single years of age (`srv_core.spehs_schedules`), read only if
    one of the two is used."""
    if not (mortality or migration):
        return None
    p, out = schedules(), []
    if mortality:
        if hidden:
            out.append("Mortality: a mystery population's (hidden).")
        else:
            # no fertility is needed for a life expectancy
            s = demog.summary(dict(p, fx=np.zeros(len(p["ages"])), srb=1.05, nu=p["inr"] - p["out"]))
            out.append(f"Mortality, by single years of age: e₀ {s['e0_f']:.1f} women, "
                       f"{s['e0_m']:.1f} men.")
    if migration:
        out.append(f"Migration, by single years of age: {1000 * float(np.max(p['out'][1])):.1f} "
                   f"out and {1000 * float(np.max(p['inr'][1])):.1f} in per 1,000 a year at "
                   "men's peak age.")
    return ui.div(" ".join(out), class_="cross-link")


# ----------------------------------------------------------------------------- helpers

def html_table(headers, rows):
    head = "".join(f"<th>{h}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return ui.HTML(f'<table class="table table-sm table-striped" style="font-size:0.82rem">'
                   f"<thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>")


def age_labels(ages, n):
    return [f"{a}+" if i == len(ages) - 1 else (f"{a}" if n == 1 else f"{a}-{a + n - 1}")
            for i, a in enumerate(ages)]


# The number boxes: id -> (smallest, largest, default, step). A box's min and max guide its
# arrows but not typing (a negative seed reached the Rust as an unsigned number and ended the
# session: found by tools/explore.py, 2026-12-04). So every box is made by number(), its value
# is read through num(), which clamps it, and keep_numbers() puts a clamped value back in the box.
SEED_MAX = 2**31 - 1
# In a browser (Pyodide) the app has much less memory than a desktop program (a few gigabytes
# at most), so the largest sizes are lower there.
IN_BROWSER = sys.platform == "emscripten"
N0_MAX = 20_000 if IN_BROWSER else 200_000        # starting population of a projection
PS_YEARS_MAX = 30 if IN_BROWSER else 60           # years of a SPEHS record
PS_SCALE_MAX = 4 if IN_BROWSER else 8             # copies of the SPEHS base population
# The Observation tab's share found in a round (%, each round drawn between). With one round a
# year (`ob_rpy` below) this leaves a gap between the record and the complete history that the
# first view shows (2026-12-07; until then 90 to 98% in two rounds a year, which observed 99.1%
# of the default run's person-years). SPEHS's HDSS keeps its own defaults.
OB_FOUND = (70, 90)
NUMBERS = {
    "years": (5, 300, 100, 5), "n0": (10, N0_MAX, 1000, 100), "reps": (1, 100, 10, 1),
    "seed": (0, SEED_MAX, 1, 1), "sf_run": (1, 100, 1, 1), "sp_run": (1, 100, 1, 1),
    "rep_show": (1, 100, 1, 1), "sr_run": (1, 100, 1, 1),
    "ob_rpy": (1, 12, 1, 1), "ob_npeople": (5, 200, 40, 5), "ob_draw": (1, 10**6, 1, 1),
    "ob_pid": (0, 10**9, 0, 1),
    "ps_years": (1, PS_YEARS_MAX, 15, 1), "ps_seed": (0, SEED_MAX, 1, 1),
    "ps_rpy": (1, 12, 2, 1), "ps_sero": (0, 12, 2, 1), "ps_npeople": (5, 200, 30, 5),
    "ps_draw": (1, 10**6, 1, 1), "ps_pid": (0, 10**9, 0, 1), "ps_gpid": (0, 10**9, 0, 1),
    "sc_years": (5, 40, 20, 1), "sc_seed": (0, SEED_MAX, 1, 1)}


# A SPEHR database is built whole in memory, with a row for every event and every observation
# of every person, so the memory it takes grows with the run's person-years: about 5 GB per
# million person-years for JSON (less for DuckDB), on top of about 0.25 GB for the app
# (measured 2026-12-06: 0.45 GB at 43,000 person-years, 7.6 to 10.4 GB at 2.0 million). Above
# the limit the database is not offered, nor a table that is read from it; the other tables are.
# The browser's limit was measured 2026-12-07 (Chrome; the WebAssembly heap is at most 4 GB):
# just under it the heap peaks at 1.7 to 1.9 GB, and a SPEHS database (both, JSON) is built at
# 681,000 person-years (3.8 GB) and not at 747,000. docs/reviews/2026-12-07_browser-memory.md.
DB_GB_BASE, DB_GB_PER_MILLION_PY = 0.25, 5.0
DB_LIMIT_GB = 1.75 if IN_BROWSER else 4.0
# The Observation tab holds the observed run's people, events and visits in memory. In the
# browser (same measurement) that took 1.2 GB at 5.0 million person-years and 2.7 GB at 13.3
# million; at about 23.5 million (20,000 people over 300 years) the heap ran out and the page
# stopped for good. Above the limit the tab, and the Export's HDSS tables, show a note. The
# desktop program has no limit (not measured there).
OB_LIMIT_PY = 10e6 if IN_BROWSER else None
SMALLER_FORECAST = "Use a smaller starting population or fewer years, and run again."


def database_gb(person_years):
    """About how much memory building a SPEHR database of a run takes, in GB."""
    return DB_GB_BASE + DB_GB_PER_MILLION_PY * float(person_years) / 1e6


def run_person_years(res, r):
    """The person-years lived in run `r` of the forecast `res` (the mean of each step's two
    ends, over the steps the run reached); None if the run is not there."""
    if not 0 <= r < res["counts"].shape[0]:
        return None
    total = res["counts"][r].sum(axis=(1, 2)).astype(float)
    total = total[np.isfinite(total)]
    return res["params"]["n"] * float(((total[:-1] + total[1:]) / 2).sum())


def database_refused(person_years, smaller, table=False):
    """None if a run of `person_years` is small enough for its SPEHR database to be built here;
    else the note shown in place of the download button (`smaller`: how to make the run
    smaller; `table`: the button is for one table that is read from the database)."""
    need = database_gb(person_years)
    if need <= DB_LIMIT_GB:
        return None
    where = "a browser" if IN_BROWSER else "this program"
    what, rest = ("this table, which is read from the run's SPEHR database. ",
                  "The tables that are not SPEHR's can still be downloaded.") if table else \
        ("a database download. ", "The tables on their own can still be downloaded.")
    return ui.div(
        ui.strong(f"This run is too large for {what}"),
        f"The run has {person_years:,.0f} person-years, and building its database would take "
        f"about {need:.1f} GB of memory; the limit in {where} is {DB_LIMIT_GB:g} GB. "
        f"{smaller} {rest}",
        class_="alert alert-warning mt-2", style="font-size:0.85rem")


def observation_refused(person_years):
    """None if a forecast run of `person_years` can be observed here (OB_LIMIT_PY); else the
    note shown on the Observation page and in place of the Export's HDSS tables."""
    if OB_LIMIT_PY is None or person_years is None or person_years <= OB_LIMIT_PY:
        return None
    return ui.div(
        ui.strong("This run is too large to observe in a browser. "),
        f"The run has {person_years:,.0f} person-years; the limit here is {OB_LIMIT_PY:,.0f}. "
        f"{SMALLER_FORECAST} The desktop program has no such limit.",
        class_="alert alert-warning mt-2", style="font-size:0.85rem")


def link(input, shown, ids, read, update):
    """Several boxes for one value: a value chosen in any of `ids` becomes `shown` (a
    reactive.value) and is put into the others. `read(id)`: the box's value as the app uses it
    (None: nothing to take); `update(id, value)`: puts a value into a box. Returns `put(value)`,
    for a value the server chooses itself (it goes into every box).

    A browser says back every value the server puts into a box. Those are not choices, and
    taking them as choices can run for ever: two quick changes to one box while the server is
    busy came back from the other box one after the other, each undoing the other, and the
    pair then bounced between the two values (2026-12-08, found by reading; the boxes were
    first linked by comparing with `shown` alone). So each box keeps the values put into it
    that have not come back yet, and a value among them is taken as said back: it and those put
    before it are dropped. One that never comes back (the box is not on the page, or already
    held the value) is dropped at the box's next real choice, and can hide nothing before
    then: the box holds that value already, so choosing it changes nothing."""
    due = {i: [] for i in ids}

    def send(i, v):
        due[i].append(v)
        update(i, v)

    def follow(mine):
        @reactive.effect
        @reactive.event(input[mine])
        def _():
            v = read(mine)
            if v is None:
                return
            q = due[mine]
            if v in q:
                del q[:q.index(v) + 1]
                return
            q.clear()
            with reactive.isolate():
                same = v == shown()
            if not same:
                shown.set(v)
                for other in ids:
                    if other != mine:
                        send(other, v)

    for i in ids:
        follow(i)

    def put(v):
        shown.set(v)
        for i in ids:
            send(i, v)

    return put


def number(id, label):
    """A number box with its NUMBERS range, default and step."""
    lo, hi, default, step = NUMBERS[id]
    return ui.input_numeric(id, label, default, min=lo, max=hi, step=step)


def num(input, id):
    """A number box's value as the app uses it: a whole number in its range; the default if the
    box is empty or holds something else."""
    lo, hi, default, _ = NUMBERS[id]
    try:
        v = float(input[id]())
    except (TypeError, ValueError):
        return default
    if not np.isfinite(v):
        return default
    return int(max(lo, min(hi, round(v))))


def guarded(fn):
    """A reactive effect that must not end the session. Shiny closes the session when an
    effect raises (a run whose database failed its checks did so: found by tools/explore.py,
    2026-12-04); this one prints the error, with its traceback, to the server's log and stops,
    and the outputs that need the same values show the error. Shiny's silent exceptions (from
    req()) pass through. Put it under @reactive.effect (and any @reactive.event)."""
    from shiny.types import SilentCancelOutputException, SilentException

    silent = (SilentException, SilentCancelOutputException)

    def report(e):
        print(f"guarded effect {fn.__name__}: {type(e).__name__}: {e}", file=sys.stderr)
        traceback.print_exc(file=sys.stderr)

    if inspect.iscoroutinefunction(fn):
        @functools.wraps(fn)
        async def run_async(*a, **k):
            try:
                return await fn(*a, **k)
            except silent:
                raise
            except Exception as e:
                report(e)
        return run_async

    @functools.wraps(fn)
    def run(*a, **k):
        try:
            return fn(*a, **k)
        except silent:
            raise
        except Exception as e:
            report(e)
    return run


def keep_numbers(input):
    """Put each number box's clamped value back in the box when it was typed out of range or
    as a fraction, so the box shows what the app uses (once, from app.server)."""
    from shiny import reactive

    def watch(i):
        @reactive.effect
        @reactive.event(input[i], ignore_init=True)
        def _():
            v = input[i]()
            if v is None:
                return
            n = num(input, i)
            if v != n:
                ui.update_numeric(i, value=n)

    for i in NUMBERS:
        watch(i)


def narrow(limit=600):
    """Whether the plot being drawn is narrower than `limit` pixels (a phone)."""
    s = get_current_session()
    try:
        w = s.clientdata.output_width() if s is not None else None
    except Exception:          # not inside a render function
        return False
    return w is not None and w < limit


def legend_cols(n):
    """Columns for a legend below the axes: all n, or two on a narrow screen."""
    return min(n, 2) if narrow() else n


class _Constrained(ConstrainedLayoutEngine):
    """Matplotlib's constrained layout, which Shiny would replace with "tight": it does that to
    every layout engine that is not "adjust compatible", because it maps mouse clicks on a plot
    through the subplot positions. This app reads no clicks on its plots, and its figures are
    designed for constrained layout (legends placed outside the axes, titles of full width):
    under "tight" a legend printed over an axis label and a title was cut (audits 2026-12-06
    and 2026-12-07). So the engine says it is compatible, and Shiny leaves it in place."""

    _adjust_compatible = True


def constrained():
    """A layout engine for one figure: `plt.subplots(..., layout=constrained())`."""
    return _Constrained()


def grid(rows, cols, **kw):
    """plt.subplots(rows, cols) with constrained layout; on a narrow screen the panels are
    stacked in one column (in the same order, row by row) and `axes` keeps its rows × cols
    shape, so the caller indexes it as before."""
    if narrow() and cols > 1:
        fig, axes = plt.subplots(rows * cols, 1, layout=constrained(), **kw)
        return fig, np.asarray(axes).reshape(rows, cols) if rows > 1 else np.asarray(axes)
    return plt.subplots(rows, cols, layout=constrained(), **kw)


def plural(n, word, words=None):
    """"1 run", "10 runs": a count and its noun, singular or plural."""
    return f"{n:,} {word if n == 1 else (words or word + 's')}"


def fmt(x, d=2):
    return "—" if x is None or not np.isfinite(x) else f"{x:,.{d}f}"


def desaturate(hex_color, amount=0.75):
    rgb = np.array([int(hex_color[i:i + 2], 16) for i in (1, 3, 5)], float)
    grey = np.full(3, rgb.mean())
    mixed = (1 - amount) * rgb + amount * (0.55 * grey + 0.45 * 170)
    return "#" + "".join(f"{int(round(v)):02x}" for v in mixed)


def nan_to_none(a):
    a = np.asarray(a, dtype=float)
    return [[None if not np.isfinite(v) else float(v) for v in row] for row in a] if a.ndim == 2 \
        else [None if not np.isfinite(v) else float(v) for v in a]


def plotly_frame(data, layout, height=620):
    """A Plotly chart in a sandboxed iframe (works in shiny and in shinylive)."""
    spec = json.dumps({"data": data, "layout": layout})
    doc = ("<!DOCTYPE html><html><head><meta charset='utf-8'>"
           f"<script src='{PLOTLY_JS}'></script>"
           "<style>html,body{margin:0;height:100%;font-family:sans-serif}#p{width:100%;height:100%}"
           "</style></head><body><div id='p'></div><script>"
           f"var s={spec};Plotly.newPlot('p',s.data,s.layout,"
           "{responsive:true,displaylogo:false});</script></body></html>")
    return ui.tags.iframe(srcdoc=doc, style=f"width:100%;height:{height}px;border:0;")
