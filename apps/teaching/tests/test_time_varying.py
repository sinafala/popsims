"""Inputs that change over the projection and the forecast (Sam, 2026-12-08;
docs/design/time-varying-inputs.md): the app's side. The series themselves are in
test_paths.py, and the engine's side in the Rust tests (demog::stochastic, hdss::dates)."""

import csv
import io
import json
import re

import numpy as np
import pytest
from shiny.testserver import test_server

import app as App
from popsims import paths
from popsims import settings_file as settings
from test_coherence import show
from test_downloads import download, table
from test_guides import _browser_start

PAGE = App.PAGE


def server():
    return test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600)


def start(ts, **inputs):
    ts.set_inputs(**_browser_start())
    # a browser sends a file input as null until a file is chosen
    ts.set_inputs(**{f"{p}_values": None for p in paths.SERIES}, ex_fmt="csv", ex_run="0")
    if inputs:
        ts.set_inputs(**inputs)


def exported(ts, name):
    """An Export table as rows of text: (header, rows)."""
    ts.set_inputs(ex_data=name)
    rows = list(csv.reader(io.StringIO(table(download(ts, "ex_dl"))[1].decode())))
    return rows[0], rows[1:]


def column(ts, name, col):
    head, rows = exported(ts, name)
    return [r[head.index(col)] for r in rows]


def test_a_page_that_changes_to_the_same_values_changes_nothing():
    """ "Changes" with the end's values at the start's is the projection and the forecast as
    they were, to the last digit: the engine by step is the engine."""
    with server() as ts:
        start(ts, years=60)
        was = {n: exported(ts, n) for n in ("summary_projection", "summary_runs")}
        ts.set_inputs(fx_time="changes", mx_time="changes", nu_time="changes")
        assert show(ts, "fx_changes", "mx_changes", "nu_changes") == ["yes"] * 3
        for n in was:
            assert exported(ts, n) == was[n], n
        assert ts.is_ok, ts.error


@pytest.mark.parametrize("width", ["5", "1"])
def test_a_fertility_decline_is_followed_step_by_step(width):
    n = int(width)
    with server() as ts:
        start(ts, width=width, years=100, s_tfr=6.0)
        before = column(ts, "summary_projection", "population")
        ts.set_inputs(fx_time="changes", e_tfr=2.1, fx_span=(10, 50))
        want = paths.series("line", 6.0, 2.1, 10, 50, n, 100 // n)
        got = [float(v) for v in column(ts, "summary_projection", "tfr") if v]
        np.testing.assert_allclose(got, want, rtol=1e-9)
        after = column(ts, "summary_projection", "population")
        assert after[:10 // n + 1] == before[:10 // n + 1]       # the same until year 10
        assert float(after[-1]) < 0.5 * float(before[-1])
        # the forecast follows it too: each run's TFR by step is near the series
        head, rows = exported(ts, "summary_runs")
        tfr = np.array([float(r[head.index("tfr")]) for r in rows if r[head.index("tfr")]])
        runs = tfr.reshape(-1, 100 // n)
        assert abs(runs[:, :10 // n].mean() - 6.0) < 0.4
        assert abs(runs[:, 50 // n:].mean() - 2.1) < 0.2
        # the readouts give both ends
        readout, fx = show(ts, "readout", "fx_readout")
        assert "In the first step" in readout and "TFR 2.10" in readout
        assert "first step: TFR 6.00" in fx and "last step: TFR 2.10" in fx
        assert ts.is_ok, ts.error


def test_a_drawn_curve_is_followed():
    """A curve you draw (Sam, 2026-12-09): the knots, as the editor sends them, make each
    step's value, and so its schedule; knots outside the range are brought into it."""
    kn = [[0.25, 1.8], [0.6, -1.5]]
    with server() as ts:
        start(ts, years=80, s_zm1=-1.0, mx_time="changes", mx_form="curve", e_zm1=1.0,
              mx_span=(0, 60), k_zm1=json.dumps(kn))
        z = paths.series("curve", -1.0, 1.0, 0, 60, 5, 16, knots=tuple(map(tuple, kn)))
        assert z.max() > 1.0 and z.min() < -1.0                  # it swings past both ends
        head, rows = exported(ts, "inputs")
        years = sorted({int(r[head.index("year")]) for r in rows})
        assert years == list(range(0, 65, 5))
        from popsims.rust import demog
        for year in (0, 15, 35, 60):
            mx = [float(r[head.index("mx_female")]) for r in rows
                  if int(r[head.index("year")]) == year]
            np.testing.assert_allclose(mx, demog.svd_mx([z[year // 5], 0.0, 0.0], 5)[0],
                                       rtol=1e-12)
        # the same knots on "A straight line": not used (kept for when the curve comes back)
        ts.set_inputs(mx_form="line")
        line = paths.series("line", -1.0, 1.0, 0, 60, 5, 16)
        head, rows = exported(ts, "inputs")
        mx = [float(r[head.index("mx_female")]) for r in rows if int(r[head.index("year")]) == 30]
        np.testing.assert_allclose(mx, demog.svd_mx([line[6], 0.0, 0.0], 5)[0], rtol=1e-12)
        # a knot beyond the model's range, or junk, cannot break it
        ts.set_inputs(mx_form="curve", k_zm1='[[0.5, 99], "junk"]')
        assert show(ts, "readout")[0] and "problem" not in show(ts, "readout")[0].lower()
        assert ts.is_ok, ts.error


def test_values_from_a_file_and_back(tmp_path):
    with server() as ts:
        start(ts, years=40, s_tfr=5.0, fx_time="changes", e_tfr=2.0, fx_span=(0, 40))
        # the template is the page's values now: the line
        name, data = download(ts, "fx_values_dl")
        assert name == "popsims_fertility_values.csv"
        rows = list(csv.DictReader(io.StringIO(data.decode())))
        assert [int(r["year"]) for r in rows] == list(range(0, 40, 5))
        np.testing.assert_allclose([float(r["tfr"]) for r in rows],
                                   paths.series("line", 5.0, 2.0, 0, 40, 5, 8), rtol=1e-5)
        line = column(ts, "summary_projection", "population")
        # the same values from the file: the same projection (to the file's six figures)
        f = tmp_path / "mine.csv"
        f.write_bytes(data)
        ts.set_inputs(fx_form="file", fx_values=None)
        assert "No file yet" in show(ts, "fx_series_note")[0]
        flat = column(ts, "summary_projection", "population")
        assert flat != line                                   # no file: the start's values
        ts.set_inputs(fx_values=[{"name": "mine.csv", "datapath": str(f)}])
        assert "it changes tfr" in show(ts, "fx_series_note")[0]
        np.testing.assert_allclose([float(v) for v in column(ts, "summary_projection",
                                                             "population")],
                                   [float(v) for v in line], rtol=1e-5)
        # a boom: values of the user's own, three rows that hold until the next
        f.write_text("year,tfr\n0,2.5\n10,4.5\n20,2.5\n", encoding="utf-8")
        ts.set_inputs(fx_values=[{"name": "boom.csv", "datapath": str(f)}])
        tfr = [float(v) for v in column(ts, "summary_projection", "tfr") if v]
        np.testing.assert_allclose(tfr, [2.5, 2.5, 4.5, 4.5, 2.5, 2.5, 2.5, 2.5], rtol=1e-9)
        assert ts.is_ok, ts.error


def test_a_values_file_with_a_fault_says_so_and_does_not_stop_spehs(tmp_path):
    f = tmp_path / "bad.csv"
    f.write_text("year,level\n0,0\n10,99\n", encoding="utf-8")
    with server() as ts:
        start(ts, mx_time="changes", mx_form="file",
              mx_values=[{"name": "bad.csv", "datapath": str(f)}], sm_src="model")
        note, readout, uses = show(ts, "mx_series_note", "readout", "ps_uses")
        assert "row 2, column level: 99 is outside the model's range" in note
        assert "Input problem" in readout
        assert "model (sliders); e₀" in uses and "Input problem" not in uses  # SPEHS's own
        assert ts.is_ok, ts.error


def test_spehs_is_not_moved_by_inputs_that_change():
    """SPEHS's rates do not change over a run. Until 2026-12-09 it took Mortality's and
    Migration's values at the start while they changed, or its own from a SPEHS tab there;
    now it has a page of its own (Sam: "fully separate"), and the projection's pages have no
    SPEHS tab."""
    with server() as ts:
        start(ts, sm_src="model")
        was, = show(ts, "ps_uses")
        ts.set_inputs(mx_time="changes", e_zm1=2.0, nu_time="changes", e_out=30.0,
                      s_zm1=1.0, g_out=25.0)
        assert show(ts, "ps_uses") == [was]
        assert not any(i.startswith(("p_", "mx_ps", "nu_ps")) for i in App.PAGE.inputs)
        assert ts.is_ok, ts.error


def test_the_schedule_plots_keep_their_own_height():
    """A card fills its row, so a plot grew with the controls beside it: to some 870 px with
    the curves of a page that changes (Sam, 2026-12-09: "a reasonable set vertical
    dimension"). The plots' cards do not fill; a browser measured them at the same height with
    the controls short (one value) and long (a drawn curve)."""
    html = str(App.app_ui)
    for plot in ("fx_plot", "mx_plot", "nu_plot", "sm_plot", "sn_plot"):
        at = html.index(f'id="{plot}"')
        card = html[html.rfind('<div class="card bslib-card', 0, at):at]
        assert "html-fill-item" not in card.split(">", 1)[0], plot


def _cells(html):
    rows = re.findall(r"<tr>(.*?)</tr>", html, re.S)
    return [re.findall(r"<td[^>]*>(.*?)</td>", r) for r in rows[1:]]   # the first is the header


def test_fertility_and_migration_show_their_rates_under_the_plot():
    """Mortality had its life tables under the plot; Fertility and Migration now show their
    rates as used too (Sam, 2026-12-09), the first step's when they change."""
    with server() as ts:
        start(ts)
        ts.set_inputs(fx_up_5=1)                       # 25-29, +0.01 births per woman-year
        # in-migration +1 per 1,000 at 25-29, so the net is not zero there (by default out and
        # in are equal, and a check of the net against them held whatever the columns' order)
        ts.set_inputs(nu_dir="in", nu_up_5=1)
        fx, nu = (_cells(h) for h in show(ts, "fx_table", "nu_table"))
        by_age = {r[0]: r for r in fx}
        assert [r[0] for r in fx] == [f"{a}-{a + 4}" for a in range(10, 55, 5)] + ["TFR"]
        assert float(by_age["25-29"][2]) == pytest.approx(float(by_age["25-29"][1]) + 0.01,
                                                          abs=1e-4)
        assert float(by_age["TFR"][2]) == pytest.approx(float(by_age["TFR"][1]) + 0.05, abs=1e-3)
        assert sum(float(r[3]) for r in fx[:-1]) == pytest.approx(100, abs=0.3)
        assert not any(c.startswith("-0.0000") for r in fx for c in r)
        for r in nu:                    # the net first (the audit's decision 4): in - out
            n_f, n_m, o_f, o_m, i_f, i_m = map(float, r[1:])
            assert n_f == pytest.approx(i_f - o_f, abs=0.011)
            assert n_m == pytest.approx(i_m - o_m, abs=0.011)
        net = {r[0]: float(r[1]) for r in nu}
        assert net["25-29"] == pytest.approx(1.0, abs=0.011) and net["40-44"] == 0
        ts.set_inputs(mystery=True)
        assert "Hidden in mystery mode" in show(ts, "fx_table")[0]
        assert ts.is_ok, ts.error


def test_a_table_shows_the_step_chosen_and_the_life_tables_download_each_change():
    """While a page changes, its table shows the step chosen beside its title, and the life
    tables' download has a block for each change of mortality (the UI audit, PF-4: until
    2026-12-09 both were the first step's alone, under titles that said "used")."""
    with server() as ts:
        start(ts, years=100, s_tfr=6.0)
        assert show(ts, "fx_step_ui") == [""]                  # no choice while it stays
        ts.set_inputs(fx_time="changes", e_tfr=2.1, fx_span=(10, 50))
        choice = show(ts, "fx_step_ui")[0]
        assert "years 0–5 (the first step)" in choice and "years 95–100 (the last step)" in choice
        tfr = lambda: float({r[0]: r for r in _cells(show(ts, "fx_table")[0])}["TFR"][2])
        assert tfr() == pytest.approx(6.0, abs=1e-3)           # the first step until chosen
        ts.set_inputs(fx_step="19")
        assert tfr() == pytest.approx(2.1, abs=1e-3)
        ts.set_inputs(fx_step="4")                              # years 20-25: 6 - 3.9 * 12.5/40
        assert tfr() == pytest.approx(paths.series("line", 6.0, 2.1, 10, 50, 5, 20)[4], abs=1e-3)
        # mortality: a block of life tables from each year it changes, and only then
        head, rows = exported(ts, "lifetables")
        assert head[0] == "year" and {r[0] for r in rows} == {"0"}
        ts.set_inputs(mx_time="changes", e_zm1=-1.0, mx_span=(0, 20))
        head, rows = exported(ts, "lifetables")
        years = sorted({int(r[0]) for r in rows})
        assert years == list(range(0, 25, 5))                   # 0, 5, …, 20, then the same
        e0 = {int(r[0]): float(r[head.index("ex")]) for r in rows
              if r[1] == "F" and r[2] == "0"}
        assert abs(e0[20] - e0[0]) > 1                          # a different life table
        ts.set_inputs(mx_step="19")
        lt = _cells(show(ts, "lt_table")[0])
        assert float(lt[0][4]) == pytest.approx(e0[20], abs=0.01)   # F ex at 0, the last step
        assert ts.is_ok, ts.error


def test_a_file_or_a_mystery_population_does_not_change(tmp_path):
    with server() as ts:
        start(ts, fx_time="changes", mx_time="changes", nu_time="changes", e_tfr=6.0)
        ts.set_inputs(mystery=True, reveal=True)
        assert show(ts, "fx_changes", "mx_changes", "nu_changes") == ["no", "no", "yes"]
        tfr = {v for v in column(ts, "summary_projection", "tfr") if v}
        assert len({round(float(v), 9) for v in tfr}) == 1    # one TFR: the mystery's
        assert ts.is_ok, ts.error


def test_a_version_1_settings_file_loads_with_nothing_changing():
    old = {"format": settings.FORMAT, "format_version": 1, "inputs": {"s_tfr": 4.2},
           "nudges": {}, "files": {}}
    values, _, notes, _ = settings.parse(json.dumps(old), PAGE)
    assert values["s_tfr"] == 4.2
    assert all(values[f"{p}_time"] == "same" for p in paths.SERIES)
    assert any("before inputs could change" in n for n in notes)
    assert not any("At the end" in n or "Knots" in n for n in notes)   # new: not "missing"
    # SPEHS then took Projection & forecast's mortality and migration: its own page gets them
    old["inputs"] |= {"s_zm1": 1.2, "g_out": 22.0, "nu_src": "upload", "ps_mort": "tab",
                      "sc_mig": False}
    old["files"] = {"nu": "moves.csv"}
    old["nudges"] = {"nu": [[0] * 21, [2] + [0] * 20]}
    values, _, notes, _ = settings.parse(json.dumps(old), PAGE)
    assert (values["sm_zm1"], values["sn_out"], values["sn_src"]) == (1.2, 22.0, "upload")
    assert values["sm_src"] == "model"            # One run took the page's: Mortality's model
    text = " ".join(notes)
    assert "SPEHS › Mortality & migration inputs is set to" in text
    assert "moves.csv" in text and "Mortality & migration inputs (its migration)" in text
    assert "is set to One run's choices" in text and "Scenarios had migration off" in text
    assert "not a setting of this version" not in text     # the old choices are read
    assert "no longer do" in text                              # the nudges'
    missing, = [n for n in notes if n.startswith("Not in the file")]
    names = missing.removesuffix(".").split(": ", 1)[1].split("; ")
    assert "Level" not in names                       # SPEHS's: copied, not missing
    assert names.count("Child vs. adult") == 1        # Mortality's only
    # a version-2 file keeps them, and names a values file it cannot hold
    new = {"format": settings.FORMAT, "format_version": 2,
           "inputs": {"fx_time": "changes", "fx_form": "file", "e_tfr": 2.1, "fx_span": [10, 50],
                      "k_tfr": "[[0.3, 7.5], [0.75, 1.0]]"},
           "nudges": {}, "files": {}, "values_files": {"fx": "boom.csv"}}
    values, _, notes, _ = settings.parse(json.dumps(new), PAGE)
    assert values["fx_time"] == "changes" and values["fx_span"] == (10, 50)
    assert values["k_tfr"] == "[[0.3, 7.5], [0.75, 1.0]]"           # the curve's knots
    assert any("boom.csv" in n and "Fertility" in n for n in notes)


def test_a_download_records_how_its_inputs_changed():
    import zipfile
    with server() as ts:
        start(ts, years=40, s_tfr=6.0, fx_time="changes", fx_form="curve", e_tfr=2.1,
              fx_span=(5, 30), k_tfr="[[0.4, 7.0]]", ex_data="summary_projection")
        _, data = download(ts, "ex_dl")
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            readme = z.read("README.txt").decode()
        for said in ("Over the projection", "changes", "a curve you draw",
                     "Years of change (from, to)", "5, 30",
                     "Total fertility rate (level): knots (year: value)", "15: 7",
                     "Timing: knots (year: value)", "none (the line)",
                     "Total fertility rate (level): first step, last step", "2.1"):
            assert said in readme, said
        # a page that does not change says nothing of it
        assert readme.count("Over the projection") == 1
        assert ts.is_ok, ts.error


def test_observation_dates_a_run_whose_rates_change():
    """The HDSS dates each event with the rates of its step (hdss::dates, "Rates by step"):
    the page's views draw, name both ends of the inputs, and nobody alive at the end of the
    run has a date of death."""
    with server() as ts:
        start(ts, years=40, s_tfr=6.0, s_zm1=-1.0, fx_time="changes", e_tfr=2.1,
              fx_span=(5, 30), mx_time="changes", mx_form="curve", e_zm1=1.0, mx_span=(5, 30),
              k_zm1="[[0.5, 2.0]]",
              ob_run="0", ex_data="obs_people")
        summary, note = show(ts, "ob_summary", "ob_rates_note")
        assert summary and "between the first step's and the last's" in note
        for plot in ("ob_mx", "ob_fx", "ob_coverage", "ob_lexis"):
            ts.set_inputs(**{f".clientdata_output_{plot}_hidden": False,
                             f".clientdata_output_{plot}_width": 700,
                             f".clientdata_output_{plot}_height": 450})
            assert ts.get_output(plot).status == "ok", (plot, ts.get_output(plot).errors)
        assert len(table(download(ts, "ex_dl"))[1]) > 1000
        assert ts.is_ok, ts.error
