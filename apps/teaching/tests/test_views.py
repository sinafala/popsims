"""The SPEHS tab's summary measures by year, on hand-made analyses whose answers are known: the
total fertility rate, the mean age at childbearing and events per 1,000 women
(app/fertility_view.py); the singulate mean age at marriage, polygyny and the share married
(app/nuptiality_view.py). The views only sum the extracts' cells; these check the sums. And the
two Lexis diagrams' proportions: lives at 45 degrees (common.lexis_layout)."""

import io

import numpy as np
import pytest
from matplotlib.figure import Figure
from matplotlib.lines import Line2D

import common
import fertility_view as F
import nuptiality_view as N


def _groups(starts, width=5):
    return {"Age_Group": [f"{a}-{a + width - 1} Years" for a in starts],
            "Start_Age": np.array(starts, float),
            "Stop_Age": np.array(starts, float) + width}


def _table(rows, columns):
    """A table as the analyses return one: {column: values}."""
    return {c: np.array([r[i] for r in rows], dtype=object if isinstance(rows[0][i], str)
                        else float) for i, c in enumerate(columns)}


def _fertility():
    g = _groups([10, 15, 20, 25])
    label = dict(zip(g["Start_Age"], g["Age_Group"]))
    # women: births 0, 10, 30, 0 over 100 woman-years each, none at 25-29; a man's births,
    # which are fathers' and must not count
    rates = [("2025", "Female", label[a], b, py) for a, b, py in
             ((10, 0, 100), (15, 10, 100), (20, 30, 100), (25, 0, 0))]
    rates.append(("2025", "Male", label[20], 50, 100))
    events = [("2025", "Female", label[a], k, n, py) for k, ns in
              (("Conception", (5, 20, 40, 0)), ("Birth", (0, 10, 30, 0)),
               ("Pregnancy loss", (1, 4, 6, 0)))
              for a, n, py in zip((10, 15, 20, 25), ns, (100, 100, 100, 0))]
    return {"AD_Age_Groups": g, "AD_Time_Intervals": {"Time_Interval": ["2025"]},
            "A_Time_Sex_Age_Rates": _table(rates, ("Time_Interval", "Sex", "Age_Group",
                                                   "Births_Observed", "Person_Years_Observed")),
            "A_Time_Sex_Age_Event_Rates": _table(events, ("Time_Interval", "Sex", "Age_Group",
                                                          "Event_Kind", "Events",
                                                          "Person_Years"))}


def test_fertility():
    A = _fertility()
    _, _, f = F.asfr(A, "2025")
    assert np.allclose(f[:3], [0.0, 0.1, 0.3]) and np.isnan(f[3])
    # 5 x (0 + 0.1 + 0.3); the midpoints 17.5 and 22.5 weighted 0.1 and 0.3
    assert F.tfr(A, "2025") == pytest.approx(2.0)
    assert F.mean_age(A, "2025") == pytest.approx((17.5 * 0.1 + 22.5 * 0.3) / 0.4)
    # women 15-49 only: (20 + 40) per 200 woman-years
    assert F.per_1000_women(A, "2025", "Conception") == pytest.approx(300.0)
    assert F.per_1000_women(A, "2025", "Pregnancy loss") == pytest.approx(50.0)
    ys, v = F.by_year(A)
    assert ys == [2025] and v["Birth"][0] == pytest.approx(200.0)
    assert F.lost(A) == pytest.approx(11 / 65)


def test_fertility_empty_year():
    """A year with no woman-years gives missing values, not an error."""
    A = _fertility()
    A["A_Time_Sex_Age_Rates"]["Person_Years_Observed"][:] = 0
    A["A_Time_Sex_Age_Event_Rates"]["Person_Years"][:] = 0
    assert np.isnan(F.tfr(A, "2025")) and np.isnan(F.mean_age(A, "2025"))
    assert np.isnan(F.per_1000_women(A, "2025", "Birth"))


def _marital(single, men=(30, 10)):
    """Women never married in the shares `single` at 15-19 ... 50-54 (100 each, the rest married
    to one spouse); men married to one spouse and to two or more, `men`, at 30-34."""
    starts = list(range(15, 55, 5))
    g = _groups(starts)
    rows = []
    for a, s in zip(starts, single):
        rows += [("2025", "Female", f"{a}-{a + 4} Years", "never married", 100 * s),
                 ("2025", "Female", f"{a}-{a + 4} Years", "married, 1 spouse", 100 * (1 - s))]
    rows += [("2025", "Male", "30-34 Years", "married, 1 spouse", men[0]),
             ("2025", "Male", "30-34 Years", "married, 2+ spouses", men[1])]
    return {"AD_Age_Groups": g, "AD_Time_Intervals": {"Time_Interval": ["2025"]},
            "A_Time_Sex_Age_Marital_Status": _table(rows, ("Time_Interval", "Sex", "Age_Group",
                                                           "Status", "Persons"))}


def test_nuptiality():
    # S = 1 at 15-19, 0.5 at 20-24, 0 after: (15 + 5 x 1.5 - 0) / 1
    A = _marital([1.0, 0.5, 0, 0, 0, 0, 0, 0])
    assert N.smam(A, "2025", "Female") == pytest.approx(22.5)
    assert N.polygyny(A, "2025") == pytest.approx(25.0)
    # 15-49: 550 married of 700
    assert N.share(A, "2025", "Female", N.MARRIED) == pytest.approx(100 * 550 / 700)
    # everyone single at 45-54: S(50) = 1, no singulate mean
    assert np.isnan(N.smam(_marital([1.0] * 8), "2025", "Female"))


# ---------------------------------------------------------------- Lexis diagrams (Sam, 2026-12-10)

def _proportions(fig):
    """What a drawn Lexis diagram shows of its proportions: the angle of a life (one year of age
    a year), pixels per year across and up, the figure's size, and how far the drawing reaches
    past the figure's edges (0 when nothing is cut), all in pixels."""
    ax = fig.axes[0]
    (x0, x1), (y0, y1) = ax.get_xlim(), ax.get_ylim()
    a, b = ax.transData.transform([(x0, y0), (x0 + 1, y0 + 1)])
    box = ax.get_window_extent()
    W, H = fig.get_size_inches() * fig.dpi
    ink = fig.get_tightbbox(fig.canvas.get_renderer()).transformed(fig.dpi_scale_trans)
    past = max(-ink.x0, -ink.y0, ink.x1 - W, ink.y1 - H, 0.0)
    return dict(aspect=ax.get_aspect(), angle=np.degrees(np.arctan2(b[1] - a[1], b[0] - a[0])),
                across=box.width / (x1 - x0), up=box.height / (y1 - y0), W=W, H=H, past=past)


def _check(p, width):
    lo, hi = common.LEXIS_HEIGHT
    assert p["aspect"] == 1.0
    assert p["angle"] == pytest.approx(45.0, abs=0.01)
    assert p["across"] == pytest.approx(p["up"], rel=1e-6)
    assert p["W"] <= width + 0.5 and lo - 0.5 <= p["H"] <= hi + 0.5
    assert p["past"] < 1.0, p


@pytest.mark.parametrize("years, ages, width", [
    (1, 90, 1000), (15, 90, 1000), (60, 90, 1000), (200, 90, 1000),
    (15, 90, 360), (200, 90, 360)])
def test_lexis_layout_fits_every_shape(years, ages, width):
    """A short run is a tall, narrow diagram, its legend beside it; a long one wide and short,
    its legend below; on a phone the legend is always below. Lives are at 45 degrees in every
    case, the figure no wider than the plot nor taller than LEXIS_HEIGHT, and nothing is cut
    (a long title or axis label over a narrow diagram ran past the figure's left edge)."""
    rng = np.random.default_rng(1)
    fig, ax = common.lexis_figure()
    for t0, a0, f in rng.uniform(0, 1, (30, 3)):      # lives from age 0 to `ages`
        t0, a0 = t0 * years, a0 * ages
        d = f * min(years - t0, ages - a0)
        ax.plot([t0, t0 + d], [a0, a0 + d])
    ax.set_xlim(0, years)
    ax.set_ylim(0, ages)
    # Observation's labels (on a phone its axis label is the short one)
    ax.set_xlabel("Years since the start" + (" (2025-01-01)" if width > 600 else "")
                  + "; shaded = fieldwork")
    ax.set_ylabel("Age")
    ax.set_title("Lexis diagram: 40 people from forecast run 1")
    handles = [Line2D([], [], label=f"Living in the area (complete history) {i}")
               for i in range(9)]
    W, H, wide = common.lexis_layout(fig, ax, handles, 3, width=width)
    fig.savefig(io.BytesIO(), format="png")
    p = _proportions(fig)
    _check(p, width)
    assert (W, H) == (round(p["W"]), round(p["H"]))
    beside = ax.get_legend() is not None
    assert beside == (years <= 60 and width > 600), (W, H)
    if years <= 15:
        assert H == common.LEXIS_HEIGHT[1] and W < H
    if years == 200 and width == 1000:
        assert W == width and H < 0.6 * W


@pytest.fixture
def drawn(monkeypatch):
    """The proportions of every figure the app saves (as Shiny draws a plot)."""
    out = []
    save = Figure.savefig

    def spy(self, *a, **k):
        save(self, *a, **k)
        out.append(_proportions(self))

    monkeypatch.setattr(Figure, "savefig", spy)
    return out


def test_the_lexis_diagrams_draw_lives_at_45_degrees(drawn):
    """Both diagrams, SPEHS's (One run) and the forecast's (Observation), for a short and a long
    run: equal scales, so lives at 45 degrees, and a figure that fits the plot's width."""
    from shiny.testserver import test_server

    import app as App
    from test_coherence import show
    from test_guides import _browser_start

    def draw(ts, name, width=1000):
        drawn.clear()
        ts.set_inputs(**{f".clientdata_output_{name}_hidden": False,
                         f".clientdata_output_{name}_width": width})
        out = ts.get_output(name)
        assert out.status == "ok", (name, out.error)
        ts.set_inputs(**{f".clientdata_output_{name}_hidden": True})
        p = drawn[-1]
        _check(p, width)
        # the image is the figure's size
        assert [float(out.value[k].removesuffix("px")) for k in ("width", "height")] == \
            pytest.approx([p["W"], p["H"]])
        return p

    with test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
        ts.set_inputs(**_browser_start())
        shapes = {}
        for years in (2, 40):
            ts.set_inputs(ps_years=years, ps_run=years)
            assert "Done" in show(ts, "ps_status")[0]
            ts.set_inputs(ps_window=(2025, 2025 + years))
            shapes["ps", years] = draw(ts, "ps_lexis")
        for years in (5, 100):
            ts.set_inputs(ob_window=(0.0, float(years)))
            shapes["ob", years] = draw(ts, "ob_lexis")
        for page, short, long in (("ps", 2, 40), ("ob", 5, 100)):
            assert shapes[page, short]["W"] < shapes[page, long]["W"], page
        assert ts.is_ok, ts.error
