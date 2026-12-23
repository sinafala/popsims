"""The API (popsims/api.py) and the command line (cli.py): the same runs and files as the app, byte
for byte; inputs checked; large runs refused; no Shiny."""

import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

import app as App
import popsims
from popsims import cli, provenance, resources, scenarios, seeds, settings_file, vocabulary
from popsims.api import _page
from test_download_records import (SPEHS, T1, duck, projection, scenarios as sc_app,
                                   spehs as spehs_app, unzip)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import make_parameters  # noqa: E402

SMALL = dict(years=10, population=100, runs=2)


@pytest.fixture
def now(monkeypatch):
    monkeypatch.setattr(provenance, "now", lambda: T1)


# ------------------------------------------------------------------- in step with the app

def test_the_parameters_are_the_apps():
    """`make parameters` after any change to a control."""
    assert make_parameters.FILE.read_text(encoding="utf-8") == make_parameters.text(App.PAGE)
    page = _page()
    for i, x in App.PAGE.inputs.items():
        if x.kind != "action":
            assert page.inputs[i] == x, i
    assert page.names == App.PAGE.names


def test_every_name_is_an_input():
    for kind, names in vocabulary.KINDS.items():
        assert len(set(names.values())) == len(names), kind
        for name, i in names.items():
            assert i in App.PAGE.inputs, (kind, name)
    for i, more in vocabulary.IMPLIES.items():
        assert i in App.PAGE.inputs
        for j, x in more.items():
            assert App.PAGE.inputs[j].kind == "checkbox" or x in App.PAGE.inputs[j].choices, j
    # every input a run reads has a name, but the choice its name makes
    read = {i for i, x in App.PAGE.inputs.items() if x.kind != "action"
            and i.startswith(("s_", "e_", "k_", "g_", "sm_", "sn_"))}
    named = {i for names in vocabulary.KINDS.values() for i in names.values()}
    assert read <= named


def test_starting_values_are_the_apps():
    s = popsims.Settings()
    for i in settings_file.kept(App.PAGE):
        assert s[i] == App.PAGE.inputs[i].value, i


# ------------------------------------------------------------------------------- parity

def test_forecast_files_are_the_apps(now, tmp_path):
    app = projection(T1, formats=("csv", "txt", "xlsx", "json"))
    f = popsims.forecast(seed=7, years=20, population=300, runs=2, tfr=4.2, out_migration=12.5,
                         rounds_per_year=3, start_date="2020-01-01")
    for k, (name, data) in app.items():
        if k[0] == "spehr":
            path = f.save_database(tmp_path, db=k[1], fmt=k[2], run=2)
        else:
            path = f.save(tmp_path, k[0], k[1], run=2)
        assert path.name == name
        if k[-1] == "duckdb":           # DuckDB's own file differs from one writing to the next
            for t in ("Run_Settings", "A_Observed_Episodes"):
                q = f'SELECT * FROM "{t}" ORDER BY ALL'
                assert duck(path.read_bytes(), q) == duck(data, q), t
        else:
            assert path.read_bytes() == data, k


@pytest.fixture(scope="module")
def small_spehs():
    """The run of test_download_records.SPEHS."""
    named = {i: n for n, i in vocabulary.SPEHS.items()}
    return popsims.spehs(period=1, **{named[i]: v for i, v in SPEHS.items()})


def test_spehs_files_are_the_apps(now, tmp_path, small_spehs):
    app = spehs_app(T1, tables=("episodes", "rates", "networks"))
    r = small_spehs
    for k, (name, data) in app.items():
        if k[0] == "db":
            path = r.save_database(tmp_path, db=k[1], fmt=k[2])
        else:
            table = "year_by_year" if k[0] == "yearly" else k[0]
            db, fmt = ("both", "json") if k[1] == "json" else (
                k[1], "json" if k == ("partners", "both") else "csv")
            path = r.save(tmp_path, table, db, fmt)
        assert path.name == name
        if k[-1] == "duckdb":
            if name.endswith(".duckdb"):
                q = 'SELECT * FROM "Run_Settings"'
                assert duck(path.read_bytes(), q) == duck(data, q)
        else:
            assert path.read_bytes() == data, k


def test_compare_is_the_apps(now, tmp_path):
    c = popsims.compare(years=5, runs=2, seed=11, a={"start": 20},
                        b={"start": 5, "transmission": 0.5, "affairs": 0.5})
    name, data = sc_app(T1)
    assert c.save(tmp_path) == tmp_path / name and (tmp_path / name).read_bytes() == data
    t = c.table()
    assert len(t) == 12 and set(t["scenario"]) == {"A", "B"}


# ------------------------------------------------------------------------------- inputs

def test_a_wrong_input_is_an_error():
    for kwargs, words in (
            ({"tfrr": 3}, "did you mean tfr"), ({"tfr": 30}, "from 0.5 to 8"),
            ({"tfr": "high"}, "cannot be 'high'"), ({"tfr": float("nan")}, "cannot be nan"),
            ({"tfr": True}, "cannot be True"), ({"years": 52.5}, "whole number"),
            ({"years": 52}, "steps of 5"), ({"runs": 0}, "from 1 to 100"),
            ({"found": (90, 60)}, "two numbers"), ({"start_date": "1/1/2025"}, "YYYY-MM-DD"),
            ({"age_structure": "old"}, "'stable'"), ({"fertility_file": "none.csv"}, "no file"),
            ({"fertility_file": {"age": [0], "fx": [1, 2]}}, "not of one length"),
            ({"fertility_file": {"age": [0], "fx": [0.1]}, "tfr": 3}, "cannot be given together"),
            ({"tfr_knots": [(100, 3)]}, "between"), ({"tfr_knots": 3}, "pairs")):
        with pytest.raises(popsims.SettingsError, match=words.replace("(", r"\(")):
            popsims.forecast(**kwargs)
    s = popsims.Settings()
    with pytest.raises(popsims.SettingsError):
        s.set("forecast", tfr=4, runs=0)
    assert s["s_tfr"] == 3.5                    # nothing is set when one is wrong
    with pytest.raises(popsims.SettingsError, match="no lever"):
        popsims.compare(a={"tfr": 3})


def test_a_name_brings_the_choice_it_needs():
    s = popsims.Settings().set("forecast", tfr_end=2, mortality_level_end=1)
    assert (s["fx_time"], s["mx_time"], s["nu_time"]) == ("changes", "changes", "same")
    s.set("forecast", tfr_knots=[(30, 3)])
    assert s["fx_form"] == "curve" and json.loads(s["k_tfr"]) == [[0.5, 3.0]]
    s = popsims.Settings().set("spehs", mortality_level=0.5)
    assert s["sm_src"] == "model" and s["sn_src"] == "model"
    assert s.set("spehs", mortality="gwembe", mortality_level=0.6)["sm_src"] == "gwembe"
    s = popsims.Settings().set("forecast", mystery_code="lab 3")
    assert s["mystery"] is True


def test_years_of_change_stop_at_the_years_projected():
    """As on the page, whose slider ends there: TFR reaches its end value in a short projection."""
    s = popsims.Settings().set("forecast", tfr=6, tfr_end=2, years=20)
    assert s["fx_span"] == s.value("fx_span") == (10, 20)
    assert s.set(years=100)["fx_span"] == (10, 50)      # whatever the order they are set in
    short = popsims.project(years=20, tfr=6, tfr_end=2)
    same = popsims.project(years=20, tfr=6, tfr_end=2, fertility_change_years=(10, 20))
    assert short.table("counts_projection").rows == same.table("counts_projection").rows
    with pytest.raises(popsims.SettingsError, match="past the 20 years projected"):
        popsims.project(years=20, tfr_end=2, fertility_change_years=(10, 50))


def test_values_between_a_sliders_steps():
    a = popsims.project(tfr=3.123, years=10)
    assert a.summary()["tfr"] == pytest.approx(3.123)


def test_schedules_from_a_program(tmp_path):
    """A schedule as columns is the same as the CSV file it would make."""
    t = popsims.project(years=10, tfr=4).table("inputs")
    fx = {"age": t["age"], "fx": t["fx"]}
    path = tmp_path / "fx.csv"
    popsims.Table(list(fx), zip(*fx.values())).to_csv(path)
    a = popsims.project(years=10, fertility_file=fx)
    b = popsims.project(years=10, fertility_file=path)
    c = popsims.project(years=10, tfr=4)
    assert np.array_equal(a.counts(), b.counts())
    assert np.allclose(a.counts(), c.counts())


def test_nudges():
    s = popsims.Settings().nudge("fertility", 27, 5).nudge("mortality", 100, -3, sex="male")
    assert s.nudges["fx"][5] == 5 and s.nudges["mx"][1, 20] == -3 and s.nudges["mx"][0, 20] == 0
    assert popsims.project(s).summary()["tfr"] == pytest.approx(3.5 + 5 * 5 * 0.01)
    assert popsims.Settings(s).nudge("fertility", 27, 100).nudges["fx"][5] == 40
    assert s.nudges["fx"][5] == 5               # a copy is its own
    for age in (0, 9, 55, 100):                 # the app has no fertility buttons there
        with pytest.raises(popsims.SettingsError, match="ages 10 to 54"):
            s.nudge("fertility", age, 1)
    with pytest.raises(popsims.SettingsError):
        s.nudge("births", 20, 1)


@pytest.mark.parametrize("ext", ["json", "xlsx", "csv"])
def test_settings_files_go_both_ways(tmp_path, ext):
    s = popsims.Settings().set("forecast", tfr=4.2, seed="été 日本", found=(60, 80)) \
        .set("spehs", years=8, consent=70).nudge("fertility", 20, 2)
    path = s.save(tmp_path / f"s.{ext}")
    back = popsims.Settings.load(path)
    assert back._values == s._values and back.notes == []
    assert np.array_equal(back.nudges["fx"], s.nudges["fx"])
    # the app takes it too
    values, _, notes, _ = settings_file.parse(path.read_bytes(), App.PAGE)
    assert notes == [] and values["s_tfr"] == 4.2 and values["ps_years"] == 8
    with pytest.raises(popsims.SettingsError):
        popsims.Settings.load(__file__)


# --------------------------------------------------------------------------- seeds, runs

def test_seeds_of_any_kind():
    a, b, c, d = (popsims.forecast(seed=s, **SMALL) for s in
                  ("Lab 3, group B", " lab 3,  group b", 7, "7"))
    assert np.array_equal(a.counts(), b.counts()) and np.array_equal(c.counts(), d.counts())
    assert not np.array_equal(a.counts(), c.counts())
    assert a.seed == seeds.number("Lab 3, group B") and c.seed == 7
    # the number shown for a text gives the same runs
    assert np.array_equal(popsims.forecast(seed=a.seed, **SMALL).counts(), a.counts())


def test_observing_again_does_not_simulate_again(small_spehs):
    f = popsims.forecast(**SMALL)
    g = f.observe(rounds_per_year=4)
    assert g._res is f._res and len(g.table("obs_rounds")) == 4 * len(f.table("obs_rounds"))
    with pytest.raises(popsims.SettingsError, match="without a new run"):
        f.observe(tfr=2)
    r = small_spehs.observe(period=5)
    assert r._pop is small_spehs._pop
    assert len(r.table("rates")) < len(small_spehs.table("rates"))
    assert small_spehs.series()["t"] == list(range(7))


def test_every_table(small_spehs):
    f = popsims.forecast(**SMALL)
    for name in f.tables:
        t = f.table(name, run=2 if name != "summary_runs" else 1)
        assert len(t) > 0 and len(t.rows[0]) == len(t.columns), name
        assert t.to_dict().keys() == set(t.columns) and len(list(t)) == len(t)
    for name in small_spehs.tables:
        for db in ("truth", "observed"):
            t = small_spehs.table(name, db)
            assert len(t) > 0 and all(len(r) == len(t.columns) for r in t.rows), (name, db)
    assert all(isinstance(t, popsims.Table) for t in small_spehs.database().values())


def test_wrong_tables_runs_and_files(tmp_path, small_spehs):
    f = popsims.forecast(**SMALL)
    for bad in (lambda: f.table("nope"), lambda: f.table("micro", run=3),
                lambda: f.table("micro", run=0), lambda: f.save(tmp_path / "x.csv"),
                lambda: f.save(tmp_path, fmt="pdf"), lambda: f.save(tmp_path / "x.doc"),
                lambda: small_spehs.table("rates", db="both"),
                lambda: popsims.project(years=10).table("summary_runs")):
        with pytest.raises(ValueError):
            bad()
    assert f.save(tmp_path / "new" / "all.xlsx").is_file()
    assert set(unzip(f.save(tmp_path / "all.zip").read_bytes())) >= {"README.txt"}


def test_a_run_whose_people_were_not_kept(tmp_path):
    """The forecast keeps the people of its first 20 runs: a later run's database is a clear
    error (it was a KeyError), as its tables' is."""
    f = popsims.forecast(years=5, population=1000, runs=22)
    for ask in (lambda: f.database(run=22), lambda: f.save_database(tmp_path, run=22),
                lambda: f.table("micro", run=22)):
        with pytest.raises(ValueError, match="not kept"):
            ask()


def test_a_table_too_long_for_excel_is_refused(tmp_path, monkeypatch):
    from popsims import exporters
    f = popsims.forecast(**SMALL)
    monkeypatch.setattr(exporters, "EXCEL_ROWS", 50)
    with pytest.raises(ValueError, match="an Excel sheet holds at most 49"):
        f.save(tmp_path / "x.xlsx", table="micro")
    assert not (tmp_path / "x.xlsx").exists()
    assert f.save(tmp_path / "x.zip", table="micro", fmt="csv").is_file()


def test_knots_the_page_would_move_are_refused():
    """Knots stay 4% of the years of change from its ends: one nearer was moved silently."""
    s = popsims.Settings()
    for year in (10.5, 49.5):
        with pytest.raises(popsims.SettingsError, match="between the years 11.6 and 48.4"):
            s.set("forecast", fertility_change_years=(10, 50), tfr_knots=[(year, 3)])
    s.set("forecast", fertility_change_years=(10, 50), tfr_knots=[(11.6, 3), (48.4, 4)])


def test_a_hidden_mystery_population_stays_hidden():
    p = popsims.project(mystery_code="lab 3", years=10)
    assert p.table()["tfr"][0] is None
    for hidden in (p.summary, lambda: p.table("inputs"), lambda: p.table("lifetables")):
        with pytest.raises(ValueError, match="hidden"):
            hidden()
    assert popsims.project(mystery_code="lab 3", years=10, reveal=True).summary()["tfr"] > 0


# ------------------------------------------------------------------------------- limits

def test_large_runs_are_refused(monkeypatch):
    monkeypatch.setattr(popsims.api.spehs_run.Inputs, "simulate",
                        lambda *_: pytest.fail("the run started"))
    with pytest.raises(popsims.TooLarge, match="large=True"):
        popsims.spehs(years=61)
    monkeypatch.setattr(resources, "available_memory_gb", lambda: 0.1)
    for years, large in ((61, True), (15, False)):
        with pytest.raises(popsims.TooLarge, match="memory"):
            popsims.spehs(years=years, large=large)


def test_a_run_is_stopped_when_memory_runs_out(monkeypatch):
    """The failsafe after a year: memory seems to fall below the floor (nothing is filled)."""
    seen = []
    free = resources.available_memory_gb
    monkeypatch.setattr(resources, "available_memory_gb", lambda: 0.01 if seen else free())
    with pytest.raises(popsims.Stopped, match="running out of memory"):
        popsims.spehs(years=5, on_year=lambda year, n: seen.append(year))
    assert seen == [1]


def test_large_databases_are_refused(monkeypatch, tmp_path):
    f = popsims.forecast(**SMALL)
    monkeypatch.setattr(popsims.api, "DB_LIMIT_GB", 0.0)
    for bad in (lambda: f.database(), lambda: f.table("spehr_episodes"),
                lambda: f.save_database(tmp_path)):
        with pytest.raises(popsims.TooLarge, match="large=True"):
            bad()
    f.large = True
    assert f.save_database(tmp_path, fmt="json").is_file()
    monkeypatch.setattr(resources, "available_memory_gb", lambda: 0.01)
    with pytest.raises(popsims.TooLarge, match="cannot be done here"):
        f.save_database(tmp_path, fmt="json")


# --------------------------------------------------------------------- without the page

def test_no_shiny():
    """The API must run where Shiny is not installed."""
    code = ("import sys; sys.modules['shiny'] = None; import popsims; "
            "f = popsims.forecast(years=10, population=100, runs=1); f.table('spehr_episodes'); "
            "popsims.names('spehs'); assert 'matplotlib' not in sys.modules")
    r = subprocess.run([sys.executable, "-c", code], cwd=Path(App.__file__).parent,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr


def test_command_line(tmp_path, capsys):
    out = str(tmp_path)
    assert cli.main(["forecast", "--set", "years=10", "population=100", "runs=1", "found=60,80",
                     "--seed", "my phrase", "--out", out]) == 0
    path = Path(capsys.readouterr().out.strip())
    readme = unzip(path.read_bytes())["README.txt"].decode()
    assert "my phrase" in readme and str(seeds.number("my phrase")) in readme
    assert cli.main(["project", "--set", "tfr_knots=30:3", "--out", out + "/p.xlsx"]) == 0
    assert cli.main(["settings", "--set", "tfr=4", "--out", out + "/s.json"]) == 0
    assert popsims.Settings.load(out + "/s.json")["s_tfr"] == 4
    assert cli.main(["project", out + "/s.json", "--out", out]) == 0
    assert cli.main(["spehs", "--set", "years=2", "--table", "rates", "--out", out]) == 0
    assert cli.main(["compare", "--set", "years=5", "runs=1", "--b", "affairs=0.5", "--out",
                     out]) == 0
    capsys.readouterr()
    assert cli.main(["names", "forecast", "--json"]) == 0
    assert {r["name"] for r in json.loads(capsys.readouterr().out)} == set(vocabulary.FORECAST)
    for bad in (["project", "--set", "tfr=99"], ["project", "--set", "tfr"],
                ["compare", "--a", "tfr=1"], ["project", "none.json"],
                ["spehs", "--set", "years=100"]):
        assert cli.main(bad) == 1
        assert capsys.readouterr().err.startswith("popsims: ")


def test_command_line_prints_where_the_output_is_ascii():
    """The labels hold en dashes, which a pipe on Windows may not."""
    r = subprocess.run([sys.executable, "-m", "popsims", "names", "spehs"], text=True, timeout=60,
                       cwd=Path(App.__file__).parent, capture_output=True,
                       env=dict(os.environ, PYTHONIOENCODING="ascii"))
    assert r.returncode == 0 and "hiv_start" in r.stdout, r.stderr


def test_names_say_what_an_input_takes():
    t = popsims.names("scenarios")
    assert len(t) == len(vocabulary.SCENARIOS) + len(scenarios.LEVERS)
    assert all(r["meaning"] and r["takes"] for r in t)
