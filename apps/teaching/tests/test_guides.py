"""The help and the guided examples of every tab (app/help.py, app/guides.py).

- Every tab has its help, and every text of it fills.
- Every step of every guide is valid: each input it sets is on the page, with a value it can
  hold, and each sub-tab it shows is in its tab's navset.
- Every guide runs in Shiny's test server as a browser runs it: Start, then Next to the end;
  after each step, the test plays the browser (it sets the step's inputs, and presses Run when
  the guide asked for a run), and the step's text must be filled from the tab's results, with
  no "…" left and no `{name}` unfilled. Then Back replays the step before, and Leave closes it.
"""

import re

import pytest
from shiny.testserver import test_server

import app as App
import guides
import help
from popsims import page_inputs, paths
from common import PAGES

PAGE = App.PAGE
# inputs the server draws (ui.output_ui), which a browser sends once they are drawn
DRAWN = {"ob_run": "0", "ob_window": (0.0, 20.0)}


def test_page_reader():
    i = PAGE.inputs
    assert i["s_tfr"].kind == "slider" and i["s_tfr"].value == 3.5
    assert i["ob_found"].kind == "range" and i["ob_found"].value == (70, 90)
    assert i["years"].kind == "numeric" and (i["years"].lo, i["years"].hi) == (5, 300)
    assert i["init"].kind == "select" and i["init"].value == "stable"
    assert i["width"].kind == "radio" and i["width"].choices == ["5", "1"]
    assert i["auto"].kind == "checkbox" and i["auto"].value is True
    assert i["ob_start"].kind == "date" and i["ob_start"].value == "2025-01-01"
    assert i["ps_run"].kind == "action"
    assert PAGE.navsets["ps_tabs"][0] == "Overview"
    assert page_inputs.valid(i["s_tfr"], 6.0) and not page_inputs.valid(i["s_tfr"], 6.05)
    assert page_inputs.valid(i["n0"], 50) and not page_inputs.valid(i["n0"], 5)
    assert page_inputs.same("range", [60, 70], (60, 70))
    assert not page_inputs.same("slider", None, 1.0)


def test_the_layout():
    """Three levels (common.PAGES): the sections in the top bar, each section's pages, and the
    guided pages where the guides say they are."""
    assert PAGE.navsets["main"] == [*PAGES, "Save & load", "About"]
    for section, (navset, pages) in PAGES.items():
        assert PAGE.navsets[navset] == list(pages), section
    for tab, ((section, page), navset, _run) in guides.TABS.items():
        assert page in PAGES[section][1], tab
        assert navset is None or navset in PAGE.navsets, tab


def test_every_page_has_help_and_every_text_fills():
    # every guided page has Help; a page may have Help alone (help.HELP_ONLY: Export)
    assert set(help.HELP) - set(help.HELP_ONLY) == set(guides.GUIDES) == set(guides.TABS)
    for tab, h in help.HELP.items():
        for text in (h.what, h.read, h.limits, *h.how):
            filled = help.fill(text)
            assert filled and "{" not in filled, (tab, filled)
        assert help.summary(tab).endswith("."), tab


def test_every_step_is_valid():
    for tab, g in guides.GUIDES.items():
        _, navset, run = guides.TABS[tab]
        assert run is None or PAGE.inputs[run].kind == "action"
        assert len(set(g.base)) == len(g.base) and 3 <= len(g.steps) <= 5, tab
        for k in g.base:
            assert k in PAGE.inputs and PAGE.inputs[k].kind not in ("action", "file"), (tab, k)
        for i, s in enumerate(g.steps):
            for k, v in s.set.items():
                assert k in g.base, (tab, i, k)        # a step changes only its guide's inputs
                assert page_inputs.valid(PAGE.inputs[k], v), (tab, i, k, v)
            if s.show is not None:
                assert s.show in PAGE.navsets[navset], (tab, i, s.show)
            assert not s.run or run is not None, (tab, i)
            names = set(re.findall(r"\{(\w+)\}", s.text))
            assert names, (tab, i)                      # every step says something of the result


def test_no_step_waits_for_years_of_change_past_the_projection():
    """The browser cuts the "Years of change" sliders to the years projected, so a step that
    asked for 10 to 50 of 20 years waited for ever at "…" (Observation's guide in 1.2.0; and
    Fertility's, Mortality's and Migration's after a projection of under 50 years)."""
    for tab, g in guides.GUIDES.items():
        spans = paths.SPANS & set(g.base)
        assert not spans or "years" in g.base, tab
        for i in range(len(g.steps)):
            values = guides.step_inputs(PAGE, g, i)
            for k in spans:
                assert max(values[k]) <= values["years"], (tab, i, k)


def test_years_of_change_go_with_their_new_upper_end(monkeypatch):
    """A slider's value sent without its new upper end is cut to the old one: a settings file
    of 100 years loaded over a projection of 20 lost its years of change (1.2.0)."""
    sent = {}
    monkeypatch.setattr(guides.ui, "update_slider", lambda id, **kw: sent.update({id: kw}))
    monkeypatch.setattr(guides.ui, "update_numeric", lambda id, **kw: sent.update({id: kw}))
    guides.put(PAGE, {"fx_span": (30, 80), "years": 100, "s_tfr": 5.0})
    assert sent == {"fx_span": {"value": (30, 80), "max": 100}, "years": {"value": 100},
                    "s_tfr": {"value": 5.0}}


def test_only_projection_guides_clear_the_nudges_and_the_first_step_says_so():
    """SPEHS has no nudges; until 2026-12-09 its guides cleared Projection & forecast's."""
    for tab, g in guides.GUIDES.items():
        projection = guides.TABS[tab][0][0] == guides.PF
        assert guides.clears_nudges(g) == projection, tab
        assert ("nudges" in guides.started_note(tab)) == projection, tab
    assert "other pages" not in guides.started_note("sm")


def _browser_start():
    """What a browser sends when the page opens: every input's value at the start (action
    buttons as Shiny's button values, which an event ignores at 0)."""
    out = {(f"{k}:shiny.action" if v.kind == "action" else k): v.value
           for k, v in PAGE.inputs.items() if v.kind != "file"}
    return {**out, **DRAWN}


def _html(value):
    v = value.value
    return "" if v is None else v.get("html", "") if isinstance(v, dict) else str(v)


def _text(ts, tab):
    out = ts.get_output(f"g_{tab}_panel")
    assert out.status == "ok", (tab, out.error, getattr(out, "traceback", ""))
    return _html(out)


def _play(ts, tab, i, clicks):
    """Play the browser after the guide went to step `i`: set the step's inputs, and press Run
    if the guide asked for it (a run the guide does not need is not pressed)."""
    g = guides.GUIDES[tab]
    ts.set_inputs(**guides.step_inputs(PAGE, g, i))
    run = guides.TABS[tab][2]
    if run is not None and "…" in _text(ts, tab):
        clicks[run] = clicks.get(run, 0) + 1
        ts.set_inputs(**{run: clicks[run]})


@pytest.mark.parametrize("tab", list(guides.GUIDES))
def test_every_guide_runs_and_every_text_fills(tab):
    g = guides.GUIDES[tab]
    panel = f"g_{tab}_panel"
    with test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
        ts.set_inputs(**_browser_start())
        ts.set_inputs(**{f".clientdata_output_{panel}_hidden": False})
        assert ts.is_ok, ts.error
        assert _text(ts, tab) == "", "a guide's panel is empty until it starts"
        clicks, texts = {}, []
        ts.set_inputs(**{f"g_{tab}_start": 1})
        for i, s in enumerate(g.steps):
            if i:
                ts.set_inputs(**{f"g_{tab}_next": i})
            _play(ts, tab, i, clicks)
            html = _text(ts, tab)
            assert f"(step {i + 1} of {len(g.steps)})" in html and s.title in html, (tab, i)
            assert "…" not in html and not re.search(r"\{\w+\}", html), (tab, i, html)
            assert "—" not in html and not re.search(r"\bnan\b", html.lower()), (tab, i, html)
            texts.append(html)
        # Back replays the step before (the same inputs, so the same text)
        ts.set_inputs(**{f"g_{tab}_back": 1})
        _play(ts, tab, len(g.steps) - 2, clicks)
        assert _text(ts, tab) == texts[-2], tab
        ts.set_inputs(**{f"g_{tab}_leave": 1})
        assert _text(ts, tab) == ""
        assert ts.is_ok, ts.error
