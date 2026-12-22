"""The app's guards against user input and failing computations (common.py), found needed by
tools/explore.py on 2026-12-04: number boxes clamped to their ranges, and effects that do not end
the session when they fail."""

import asyncio

import pytest
from shiny.types import SilentException

from popsims import seeds
from common import NUMBERS, guarded, num, seed_text

MY_PHRASE = 309553846804499       # SHA-256 of "my phrase", modulo 10^15


class Inputs:
    """Shiny's input object, as num() reads it: input[id]() gives the value."""

    def __init__(self, **values):
        self.values = values

    def __getitem__(self, k):
        return lambda: self.values.get(k)


@pytest.mark.parametrize("typed, used", [(-1, 10), (5, 10), (1000, 1000), (250.6, 251),
                                         (10**9, 200_000), (None, 1000), ("", 1000),
                                         ("abc", 1000), (float("nan"), 1000),
                                         (float("inf"), 1000)])
def test_num_clamps_and_defaults(typed, used):
    assert num(Inputs(n0=typed), "n0") == used


def test_every_box_has_a_sensible_range():
    for k, (lo, hi, default, step) in NUMBERS.items():
        assert lo <= default <= hi and step > 0, k


@pytest.mark.parametrize("typed", [None, "", "-5", "1.5", "x" * 10_000, "\x00\ud800", "9" * 5000,
                                   "work@samclark.net", "Zażółć gęślą 日本 🎲", 7])
def test_any_seed_is_a_number_the_simulators_take(typed):
    """A negative seed ended the session (2026-12-04); since 2026-12-22 a seed is any text."""
    t = seed_text(Inputs(seed=typed), "seed")
    n = seeds.number(typed)
    assert n == seeds.number(t) == seeds.number(n) and 0 <= n < 10**15    # the number is a seed
    assert t and len(t) <= seeds.LENGTH and t.isprintable()


def test_seeds():
    n = seeds.number
    assert [n(s) for s in (None, " ", 7, "7", " 007 ", 7.0, "0", "2147483647")] == \
        [1, 1, 7, 7, 7, 7, 0, 2147483647]                     # a number is itself
    assert n("Lusaka 2026") == n("  lusaka\t2026 ") == n("ＬＵＳＡＫＡ 2026")
    assert len({n(s) for s in ("lusaka 2026", "lusaka 2027", "lusaka2026", "-7", "7.5", 7)}) == 6
    # fixed for good: a class's phrase must give the same runs in every version
    assert n("my phrase") == MY_PHRASE
    assert seeds.rows(7) == [("Random seed", 7)] and seeds.describe("7") == "7"
    assert seeds.rows("My  phrase") == [("Random seed", "My phrase"),
                                       ("Random seed, as a number", MY_PHRASE)]
    assert seeds.run_number("5", 2) == 7 and seeds.run_number(10**15 - 1, 1) == 0


def test_guarded_effects_survive_errors_but_not_silence(capsys):
    @guarded
    def fails():
        raise ValueError("the database breaks its metadata's rules")

    @guarded
    async def fails_async():
        raise ValueError("async too")

    @guarded
    def silent():
        raise SilentException()

    assert fails() is None and asyncio.run(fails_async()) is None
    err = capsys.readouterr().err
    assert "guarded effect fails: ValueError" in err and "Traceback" in err
    assert "async too" in err
    with pytest.raises(SilentException):
        silent()


def test_a_database_too_large_is_refused_with_its_size():
    """A SPEHR database is built whole in memory: above the limit the app offers a note in
    place of the download button (review 2026-12-06: the largest sizes took 7 to 11 GB)."""
    import common
    # the default SPEHS run and the default projection are well inside the limit
    assert common.database_refused(43_000, "") is None
    assert common.database_refused(252_000, "") is None
    # a large SPEHS run (8 copies, 60 years: 2.0 million person-years) is not
    note = common.database_refused(2_020_000, "Use fewer copies.")
    text = str(note)
    assert "too large" in text and "2,020,000 person-years" in text and "Use fewer copies." in text
    assert common.database_gb(2_020_000) > common.DB_LIMIT_GB >= common.database_gb(252_000)
    # the sizes allowed here (a desktop run from the source: not a browser)
    assert not common.IN_BROWSER and common.NUMBERS["n0"][1] == 200_000
    # (more than 60 years ask first: resources.PS_YEARS_USUAL, tests/test_resources.py)
    assert common.NUMBERS["ps_years"][1] == 200 and common.PS_SCALE_MAX == 8


def test_a_table_read_from_the_database_is_refused_as_a_table():
    """The Export's one-run SPEHR tables build the run's database: the same limit, and a note
    that says which tables remain (2026-12-07: they had no guard)."""
    import common
    assert common.database_refused(252_000, "", table=True) is None
    text = str(common.database_refused(2_020_000, "Run again.", table=True))
    assert "too large for this table" in text and "not SPEHR's" in text and "Run again." in text


def test_a_run_too_large_to_observe_in_a_browser(monkeypatch):
    """The Observation tab on a run past common.OB_LIMIT_PY exhausted the browser's memory and
    stopped the page for good (measured 2026-12-07 at 20,000 people over 300 years): a note
    instead. No limit in the desktop program."""
    import numpy as np
    import common
    assert common.OB_LIMIT_PY is None and common.observation_refused(1e9) is None
    monkeypatch.setattr(common, "OB_LIMIT_PY", 10e6)
    assert common.observation_refused(9.9e6) is None and common.observation_refused(None) is None
    text = str(common.observation_refused(23_529_184))
    assert "too large to observe" in text and "23,529,184 person-years" in text
    assert "10,000,000" in text
    # person-years of a run: each step's mean of its two ends, over the steps it reached
    counts = np.full((2, 4, 2, 3), 10.0)        # runs, times, sexes, ages: 60 alive throughout
    counts[1, 3] = np.nan                        # run 2 stopped a step early
    res = {"counts": counts, "params": {"n": 5}}
    assert common.run_person_years(res, 0) == 5 * 3 * 60
    assert common.run_person_years(res, 1) == 5 * 2 * 60
    assert common.run_person_years(res, 2) is None


def test_the_observation_note_stands_in_for_the_outputs(monkeypatch):
    """Past the limit the Observation tab shows the note and nothing else, and the Export
    offers the HDSS tables' note in place of the Download button; the other tables keep it."""
    from shiny.testserver import test_server
    import app as App
    import common
    from test_guides import _browser_start, _html

    def show(ts, *names):
        ts.set_inputs(**{f".clientdata_output_{n}_hidden": False for n in names})
        return [ts.get_output(n) for n in names]

    with test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
        ts.set_inputs(**_browser_start())
        ts.set_inputs(ob_run="0", ex_run="0", ex_fmt="csv", ex_data="obs_people")
        note, summary, button = show(ts, "ob_refused", "ob_summary", "ex_dl_ui")
        assert _html(note) == "" and "Rounds" in _html(summary)
        assert 'id="ex_dl"' in _html(button)
        monkeypatch.setattr(common, "OB_LIMIT_PY", 1000.0)
        ts.set_inputs(seed=2)                      # a new forecast, read with the limit in place
        note, summary, button = show(ts, "ob_refused", "ob_summary", "ex_dl_ui")
        assert "too large to observe in a browser" in _html(note)
        assert summary.status != "ok" or _html(summary) == ""
        assert "too large to observe" in _html(button) and 'id="ex_dl"' not in _html(button)
        ts.set_inputs(ex_data="micro")
        assert 'id="ex_dl"' in _html(ts.get_output("ex_dl_ui"))
        assert ts.is_ok, ts.error


def test_a_mystery_population_is_named_only_when_revealed():
    """The sidebar's readout: nothing of a hidden mystery population; revealed, its country and
    year (the Guide's "Reveal" row says so) with its measures."""
    from shiny.testserver import test_server
    import app as App
    from popsims import mystery
    from test_guides import _browser_start, _html

    name = mystery.mystery_pick("student42")[1]
    with test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
        ts.set_inputs(**_browser_start())
        ts.set_inputs(**{".clientdata_output_readout_hidden": False})
        assert "Mystery" not in _html(ts.get_output("readout"))
        ts.set_inputs(mystery=True, code="student42")
        hidden = _html(ts.get_output("readout"))
        assert "hidden" in hidden and name not in hidden and "TFR" not in hidden
        ts.set_inputs(reveal=True)
        shown = _html(ts.get_output("readout"))
        assert f"Mystery population: {name}" in shown and "TFR" in shown
        assert ts.is_ok, ts.error


def test_the_rates_title_names_no_input_tfr():
    """SPEHS › One run › Rates drew the projection's fertility for comparison, and its title gave
    that TFR: a hidden mystery population's, until the audit of inputs (2026-12-08). SPEHS now
    reads nothing of Projection & forecast (2026-12-09), so the title gives SPEHS's own TFRs."""
    import spehs_tab

    title = spehs_tab.fertility_title("2025-2039", 5.9, 5.8)
    assert title == "Fertility rates, 2025-2039. TFR: complete history 5.90, recorded 5.80"


def test_the_record_gives_the_fieldwork_used():
    """Both HDSSs cut a round's fieldwork to the time between rounds. The record gives the
    months used, and the slider's too when it was cut (it gave only the slider's)."""
    from popsims import provenance

    assert provenance._fieldwork_months(3.0, 2) == [("Fieldwork per round (months)", 3.0)]
    cut = dict(provenance._fieldwork_months(3.0, 12))
    assert cut["Fieldwork per round (months)"] == 1.0
    assert cut["Fieldwork per round as set (months; cut to the time between rounds)"] == 3.0
    rows = provenance.observation_rows((6, 3.0, 0.7, 0.9), "2025-01-01")
    assert ("Fieldwork per round (months)", provenance.value(2.0)) in [r[-2:] for r in rows]



def test_excel_is_refused_a_table_longer_than_a_sheet(monkeypatch):
    """An Excel sheet holds 1,048,576 rows with its header; a longer table (the export audit,
    2026-12-10: obs_visits at 6,000 people, counts_runs over 300 one-year steps) gets a note in
    place of the button, and the other formats keep it. The limit is lowered here to test."""
    from shiny.testserver import test_server
    import app as App
    from popsims import exporters
    from test_guides import _browser_start, _html

    monkeypatch.setattr(exporters, "EXCEL_ROWS", 50)

    def button(ts):
        ts.set_inputs(**{".clientdata_output_ex_dl_ui_hidden": False})
        return _html(ts.get_output("ex_dl_ui"))

    with test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
        ts.set_inputs(**_browser_start())
        ts.set_inputs(ex_data="counts_runs", ex_fmt="xlsx")
        html = button(ts)
        assert "Too many rows for Excel" in html and 'id="ex_dl"' not in html
        ts.set_inputs(ex_fmt="csv")
        assert 'id="ex_dl"' in button(ts)
        ts.set_inputs(ex_data="summary_projection", ex_fmt="xlsx")
        assert 'id="ex_dl"' in button(ts)
        assert ts.is_ok, ts.error
