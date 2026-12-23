"""The gate in front of large operations (app/popsims/resources.py; Sam, 2026-12-10): SPEHS runs of
more than 60 years and downloads past their usual limit ask twice, are refused where the
computer appears unable to do them, and are refused outright in a limited deployment; a
failsafe stops them as they go; and the engine's yearly callback can stop a run."""

import io
import re
import zipfile

import pytest
from shiny import reactive
from shiny.session import session_context
from shiny.testserver import test_server

import app as App
import common
from popsims import resources, spehs_rust
from test_guides import _browser_start, _html

# ---------------------------------------------------------------- the estimates


def test_the_estimates_grow_with_the_run_and_match_the_measurements():
    py = [resources.spehs_person_years(y, 1) for y in (60, 100, 200)]
    assert py == sorted(py)
    # measured 2026-12-10, the tab's defaults with no HIV at the start (the faster growth):
    # 0.30 million person-years at 60 years, 3.86 million at 200
    assert py[0] == pytest.approx(0.30e6, rel=0.1)
    assert py[2] == pytest.approx(3.86e6, rel=0.1)
    assert resources.spehs_person_years(200, 8) == pytest.approx(8 * py[2])
    # 200 years with 8 copies needs far more memory than a laptop has
    assert resources.spehs_run_need(200, 8).memory_gb > 64
    assert resources.spehs_run_need(60, 1).memory_gb < 2


def test_a_need_is_refused_in_a_limited_deployment_and_where_memory_or_disk_is_short(
        monkeypatch):
    small = resources.Need("the thing", 0.1, 0.01, 1.0)
    monkeypatch.setattr(resources, "available_memory_gb", lambda: 10.0)
    monkeypatch.setattr(resources, "free_disk_gb", lambda: 100.0)
    assert resources.refusal(small) is None
    assert "would need about 9.0 GB of memory" in resources.refusal(
        resources.Need("the thing", 9.0))           # more than 85% of the 10 GB free
    assert "of disk" in resources.refusal(resources.Need("the thing", 0.1, 95.0))
    monkeypatch.setattr(resources, "LIMITED", True)
    assert "cannot go past its limits" in resources.refusal(small)


def test_the_failsafe_stops_on_low_memory_and_on_a_long_overrun(monkeypatch):
    free = {"gb": 10.0}
    monkeypatch.setattr(resources, "available_memory_gb", lambda: free["gb"])
    monkeypatch.setattr(resources, "total_memory_gb", lambda: 16.0)
    clock = {"t": 1000.0}
    monkeypatch.setattr(resources.time, "time", lambda: clock["t"])
    fs = resources.Failsafe(resources.Need("x", 1.0, 0.0, 60.0))
    assert fs.check(0.5) is None
    free["gb"] = 0.5                               # below the floor (0.8 GB here)
    assert "running out of memory" in fs.check(0.5)
    free["gb"] = 10.0
    clock["t"] += 100                              # 10% done in 100 s: 1,000 s in all,
    assert "slower than expected" in fs.check(0.1)  # more than 3 x 60 s
    assert fs.check(0.9) is None                   # 111 s in all: fine


def test_the_run_failsafe_stops_only_a_run_that_outgrows_its_estimate(monkeypatch):
    monkeypatch.setattr(resources, "total_memory_gb", lambda: 16.0)
    # 12 GB free: a 200-year run (about 9.5 GB) passes the check before it
    monkeypatch.setattr(resources, "available_memory_gb", lambda: 12.0)
    assert resources.refusal(resources.spehs_run_need(200, 1)) is None

    def run(growth):
        on_year, state = resources.run_failsafe(200, 1)
        n = float(resources.START_RESIDENTS)
        for year in range(1, 201):
            n *= 1.0 + growth(year)
            if on_year(year, int(n), 0):
                return year, state["why"]
        return None, None

    # as expected, with a year's noise that once made the old rule stop it (2026-12-10)
    year, _ = run(lambda y: (0.035 if y == 15 else resources.GROWTH_EARLY) if y <= 50
                  else resources.GROWTH_LATE)
    assert year is None
    # twice the expected growth: stopped once it is clear
    year, why = run(lambda y: 0.04)
    assert year is not None and 10 <= year < 60 and "growing faster than expected" in why


def test_after_a_run_its_results_are_checked_against_the_memory_free(monkeypatch):
    monkeypatch.setattr(resources, "available_memory_gb", lambda: 4.0)
    assert resources.results_refusal(0.5e6) is None              # about 1.1 GB
    why = resources.results_refusal(3.0e6)                        # about 6.5 GB
    assert "computing its results would need about 6.5 GB more memory" in why
    monkeypatch.setattr(resources, "available_memory_gb", lambda: None)
    assert resources.results_refusal(30e6) is None                # cannot tell: no refusal


def test_checker_raises_stop():
    class Says:
        def check(self, done):
            return "no" if done > 0.4 else None
    check = resources.checker(Says(), 4)
    check()
    check()
    with pytest.raises(resources.Stop, match="no"):
        check()


# ---------------------------------------------------------------- the engine


def test_the_engine_reports_each_year_and_stops_when_asked():
    if not spehs_rust.HAS_ON_YEAR:
        pytest.skip("this engine has no on_year (the browser wheel is older)")
    seen = []

    def on_year(year, residents, lives):
        seen.append((year, residents, lives))
        return year == 3

    with pytest.raises(spehs_rust.Stopped, match="stopped after 3 recorded years"):
        spehs_rust.simulate(model="v0.3", years=10, burnin=0, seed=1, on_year=on_year)
    assert [y for y, *_ in seen] == [1, 2, 3]
    assert all(r > 2000 and n >= r for _, r, n in seen)
    errors = []

    def broken(year, residents, lives):
        errors.append(year)
        raise ValueError("a broken callback")

    with pytest.raises(ValueError, match="a broken callback"):
        spehs_rust.simulate(model="v0.3", years=5, burnin=0, seed=1, on_year=broken)
    assert errors == [1]
    pop = spehs_rust.simulate(model="v0.3", years=4, burnin=0, seed=1,
                              on_year=lambda *a: None)
    assert len(pop.series) == 5


# ---------------------------------------------------------------- the app


def show(ts, *names):
    ts.set_inputs(**{f".clientdata_output_{n}_hidden": False for n in names})
    return [ts.get_output(n) for n in names]


def fetch(ts, name):
    """(file name, bytes) of a download, whether its handler returns a path or yields."""
    sess = ts._async_session._session
    info = sess._downloads[name]
    with session_context(sess), reactive.isolate():
        fname = info.filename() if callable(info.filename) else info.filename
        out = info.handler()
        if isinstance(out, str):
            with open(out, "rb") as f:
                return fname, f.read()
        return fname, b"".join(x if isinstance(x, bytes) else x.encode() for x in out)


def test_a_long_run_asks_twice_and_a_short_one_does_not(monkeypatch):
    with test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
        ts.set_inputs(**_browser_start())
        show(ts, "ps_status")
        ts.set_inputs(ps_years=3, ps_run=1)
        assert "Done in" in _html(show(ts, "ps_status")[0])
        ts.set_inputs(ps_years=62, ps_seed=2, ps_run=2)
        assert "Settings changed" in _html(show(ts, "ps_status")[0])   # not run yet
        ts.set_inputs(ps_long_ok1=1)
        assert "Settings changed" in _html(show(ts, "ps_status")[0])
        ts.set_inputs(ps_long_ok2=1)
        status = _html(show(ts, "ps_status")[0])
        assert "Done in" in status and "Settings changed" not in status
        # where the computer cannot hold it, the run is refused, and the last one stays
        monkeypatch.setattr(resources, "available_memory_gb", lambda: 0.5)
        ts.set_inputs(ps_years=150, ps_run=3)
        ts.set_inputs(ps_long_ok1=2, ps_long_ok2=2)     # no warning was shown: nothing runs
        assert "Settings changed" in _html(show(ts, "ps_status")[0])
        assert ts.is_ok, ts.error


def test_the_failsafe_stops_a_run_in_the_app_and_says_why(monkeypatch):
    if not spehs_rust.HAS_ON_YEAR:
        pytest.skip("this engine has no on_year (the browser wheel is older)")
    stop = lambda self, done: "a test" if done > 0.5 else None  # noqa: E731
    with test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
        ts.set_inputs(**_browser_start())
        monkeypatch.setattr(resources.Failsafe, "check", stop)
        ts.set_inputs(ps_years=5, ps_run=1)
        status = _html(show(ts, "ps_status")[0])
        assert "The run was stopped after 3 recorded years: a test." in status
        assert "last complete run" not in status            # there was none
        monkeypatch.undo()
        ts.set_inputs(ps_run=2)
        assert "Done in 0" in _html(show(ts, "ps_status")[0]) or \
            "Done in" in _html(show(ts, "ps_status")[0])
        people = _html(show(ts, "ps_status")[0])
        # a stopped run keeps the last complete one, and the views show it
        monkeypatch.setattr(resources.Failsafe, "check", stop)
        ts.set_inputs(ps_years=6, ps_run=3)
        status = _html(show(ts, "ps_status")[0])
        assert "stopped after 4 recorded years" in status
        assert "The views show the last complete run." in status
        assert 'id="ps_dl"' in _html(show(ts, "ps_dl_ui")[0])
        monkeypatch.undo()
        ts.set_inputs(ps_years=5, ps_run=4)
        seconds = r"Done in [\d.]+ s"           # which differ from run to run
        assert re.sub(seconds, "", _html(show(ts, "ps_status")[0])) == \
            re.sub(seconds, "", people)
        assert ts.is_ok, ts.error


def test_a_limited_deployment_refuses_a_long_run(monkeypatch):
    monkeypatch.setattr(resources, "LIMITED", True)
    with test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
        ts.set_inputs(**_browser_start())
        ts.set_inputs(ps_years=61, ps_run=1)
        ts.set_inputs(ps_long_ok1=1, ps_long_ok2=1)
        assert "Press Run SPEHS" in _html(show(ts, "ps_status")[0])
        assert ts.is_ok, ts.error


def test_past_the_limit_the_database_and_network_download_after_two_warnings(monkeypatch):
    """The usual limit set to nothing, so that a short run is past it: the note, then the
    button to ask; after the two warnings the file is prepared and offered, and it is the
    same database as the usual download gives."""
    with test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
        ts.set_inputs(**_browser_start())
        ts.set_inputs(ps_years=3, ps_run=1, ps_db="both", ps_fmt="json")
        name, usual = fetch(ts, "ps_dl")
        monkeypatch.setattr(common, "DB_LIMIT_GB", 0.0)
        ts.set_inputs(ps_seed=2, ps_run=2)                      # outputs drawn afresh
        ui_, net = show(ts, "ps_dl_ui", "ps_net_ui")
        assert "too large for a database download" in _html(ui_)
        assert 'id="ps_dl_big_ask"' in _html(ui_) and 'id="ps_net_big_ask"' in _html(net)
        ts.set_inputs(ps_dl_big_ask=1)
        assert 'id="ps_dl_big_file"' not in _html(show(ts, "ps_dl_ui")[0])
        ts.set_inputs(ps_dl_big_ok1=1)
        ts.set_inputs(ps_dl_big_ok2=1)
        assert 'id="ps_dl_big_file"' in _html(show(ts, "ps_dl_ui")[0])
        big_name, big = fetch(ts, "ps_dl_big_file")
        assert big_name == name == "popsims_spehs_both_json.zip"
        with zipfile.ZipFile(io.BytesIO(big)) as z:
            assert sorted(z.namelist()) == ["README.txt", "popsims_spehs_observed.json",
                                            "popsims_spehs_truth.json"]
        with zipfile.ZipFile(io.BytesIO(usual)) as z:
            assert sorted(z.namelist()) == ["README.txt", "popsims_spehs_observed.json",
                                            "popsims_spehs_truth.json"]
        # another choice: the prepared file is not offered for it
        ts.set_inputs(ps_fmt="duckdb")
        assert 'id="ps_dl_big_ask"' in _html(show(ts, "ps_dl_ui")[0])
        # the network the same way
        ts.set_inputs(ps_net_big_ask=1)
        ts.set_inputs(ps_net_big_ok1=1)
        ts.set_inputs(ps_net_big_ok2=1)
        net_name, data = fetch(ts, "ps_net_big_file")
        assert net_name == "popsims_spehs_both_graphml.zip"
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            assert "popsims_spehs_truth.graphml" in z.namelist()
        assert ts.is_ok, ts.error


def test_past_the_limit_nothing_is_offered_in_a_limited_deployment(monkeypatch):
    monkeypatch.setattr(resources, "LIMITED", True)
    monkeypatch.setattr(common, "DB_LIMIT_GB", 0.0)
    with test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
        ts.set_inputs(**_browser_start())
        ts.set_inputs(ps_years=3, ps_run=1)
        ui_, net = show(ts, "ps_dl_ui", "ps_net_ui")
        assert "too large for a database download" in _html(ui_)
        assert "_big_" not in _html(ui_) + _html(net)
        ex = _html(show(ts, "ex_spehr_dl_ui")[0])
        assert "too large" in ex and "_big_" not in ex
        assert ts.is_ok, ts.error


def test_past_the_limit_the_export_database_downloads_after_two_warnings(monkeypatch):
    monkeypatch.setattr(common, "DB_LIMIT_GB", 0.0)
    with test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
        ts.set_inputs(**_browser_start())
        ts.set_inputs(ex_spehr_db="observed", ex_spehr_fmt="json")
        assert 'id="ex_spehr_big_ask"' in _html(show(ts, "ex_spehr_dl_ui")[0])
        ts.set_inputs(ex_spehr_big_ask=1)
        ts.set_inputs(ex_spehr_big_ok1=1)
        ts.set_inputs(ex_spehr_big_ok2=1)
        assert 'id="ex_spehr_big_file"' in _html(show(ts, "ex_spehr_dl_ui")[0])
        name, data = fetch(ts, "ex_spehr_big_file")
        assert name == "popsims_spehr_run1_observed.json" and data.startswith(b"{")
        assert ts.is_ok, ts.error


def test_a_prepared_file_is_offered_only_for_the_choices_it_was_made_from(monkeypatch):
    """The fieldwork, the start date and the periods and ages change the results without a new
    run: a file made before is no longer offered (it was, until 1.3.0)."""
    monkeypatch.setattr(common, "DB_LIMIT_GB", 0.0)
    with test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
        ts.set_inputs(**_browser_start())
        ts.set_inputs(ps_years=2, ps_run=1, ps_fmt="json")
        n = 0
        for change in (dict(ps_consent=50), dict(ps_start="2020-01-01"), dict(ps_ages="single")):
            show(ts, "ps_dl_ui", "ps_net_ui")
            n += 1
            for kind in ("dl", "net"):
                for step in ("ask", "ok1", "ok2"):
                    ts.set_inputs(**{f"ps_{kind}_big_{step}": n})
                assert f'id="ps_{kind}_big_file"' in _html(show(ts, f"ps_{kind}_ui")[0]), kind
            ts.set_inputs(**change)
            for kind in ("dl", "net"):
                assert f'id="ps_{kind}_big_ask"' in _html(show(ts, f"ps_{kind}_ui")[0]), change
        assert ts.is_ok, ts.error


@pytest.mark.parametrize("fault", [OSError(28, "No space left on device"), MemoryError()])
def test_a_download_that_cannot_be_prepared_says_so(monkeypatch, fault):
    """A full disk ended the session (the audit of 1.3.0, 2026-12-23)."""
    monkeypatch.setattr(common, "DB_LIMIT_GB", 0.0)
    said = []
    monkeypatch.setattr(resources, "refused", lambda why, title="": said.append(why))
    with test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
        ts.set_inputs(**_browser_start())
        ts.set_inputs(ps_years=2, ps_run=1, ps_fmt="json")
        show(ts, "ps_dl_ui")

        def fails(*a, **k):
            raise fault
        monkeypatch.setattr(resources.tempfile, "mkstemp", fails) if isinstance(fault, OSError) \
            else monkeypatch.setattr("popsims.provenance.spehr_download", fails)
        for step in ("ask", "ok1", "ok2"):
            ts.set_inputs(**{f"ps_dl_big_{step}": 1})
        assert said and "failed" in said[-1]
        assert 'id="ps_dl_big_file"' not in _html(show(ts, "ps_dl_ui")[0])
        assert ts.is_ok, ts.error


def test_a_refused_download_prepares_nothing(monkeypatch):
    monkeypatch.setattr(common, "DB_LIMIT_GB", 0.0)
    with test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
        ts.set_inputs(**_browser_start())
        ts.set_inputs(ps_years=3, ps_run=1)
        show(ts, "ps_dl_ui")
        monkeypatch.setattr(resources, "available_memory_gb", lambda: 0.1)
        ts.set_inputs(ps_dl_big_ask=1)
        ts.set_inputs(ps_dl_big_ok1=1, ps_dl_big_ok2=1)
        assert 'id="ps_dl_big_file"' not in _html(show(ts, "ps_dl_ui")[0])
        assert ts.is_ok, ts.error
