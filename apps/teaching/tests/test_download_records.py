"""Every download says what made it and what its columns mean (the reviews of 2026-12-06;
app/popsims/provenance.py, app/popsims/dictionary.py), through the app as a browser uses it:

- each download carries the app's version, the date, the seed and its settings, and the
  dictionary of its tables: as `Run_Settings` and `Data_Dictionary` in a workbook, a JSON file
  or a DuckDB database, and as `README.txt` in a zip for everything else;
- the dictionary has a meaning for every column the app writes (so it cannot fall behind the
  code), and the Guide shows the same text;
- a download made twice with the same settings is the same but for the date;
- a mystery population's hidden values are not written; the stochastic tables record the
  last Run, not the screen;
- the Scenarios tab's by-year download; no negative zero; the tables that count people at a
  period's start, which are empty in the observed database with one period (by design).
"""

import csv
import datetime
import io
import json
import re
import tempfile
import zipfile
from pathlib import Path

import duckdb
import numpy as np
import openpyxl
import pytest
from shiny.testserver import test_server

import app as App
from popsims import dictionary, exporters
import guide
from popsims import mystery, provenance
from popsims import scenarios as SC
from popsims import seeds
from spehs import study
from test_downloads import download
from test_guides import _browser_start

T1 = datetime.datetime(2026, 12, 7, 9, 30, 12, tzinfo=datetime.timezone.utc)
T2 = datetime.datetime(2027, 1, 15, 16, 5, 40, tzinfo=datetime.timezone.utc)
MADE_BY = f"popsims {provenance.VERSION}"


def unzip(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {n: z.read(n) for n in z.namelist()}


def rows(data):
    return list(csv.reader(io.StringIO(data.decode())))


def setting(text, name):
    """The value of a setting in a README (the first with that name)."""
    m = re.search(rf"^\s+{re.escape(name)}\s\s+(.*)$", text, re.M)
    assert m, (name, text[:1500])
    return m.group(1).strip()


def table_settings(table):
    """`Run_Settings` rows ((group, setting, value) lists) as {setting: value} (the first)."""
    out = {}
    for _g, s, v in table:
        out.setdefault(s, v)
    return out


def without_date(text):
    return "\n".join(x for x in text.splitlines() if not x.startswith("Made: "))


def described(key, cols):
    """Every column has a meaning in the dictionary, and the dictionary has no column the
    table lacks (but the summary's, which differ between the CCPM and the runs)."""
    _title, what, pairs, _notes = dictionary.describe(key, cols)
    assert what, key
    missing = [c for c, m in pairs if not m]
    assert not missing, (key, missing)
    if dictionary.entry(key).columns:
        assert set(dictionary.columns(key)) <= set(cols), (key, cols)


def duck(data, sql):
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "x.duckdb"
        path.write_bytes(data)
        con = duckdb.connect(str(path), read_only=True)
        try:
            return con.execute(sql).fetchall()
        finally:
            con.close()


# ----------------------------------------------------------------------------- the pieces

def test_version_is_the_release():
    init = Path(__file__).resolve().parents[1] / "desktop/src/popsims_desktop/__init__.py"
    released = re.search(r'__version__ = "([^"]+)"', init.read_text()).group(1)
    assert provenance.VERSION == released


def test_dictionary_is_plain_and_complete():
    for key, t in dictionary.TABLES.items():
        assert t.title and t.rows, key
        for text in (t.title, t.rows, *t.notes, *(m for _, m in t.columns)):
            assert text.isascii() and "|" not in text, (key, text)
        assert all(m for _, m in t.columns), key
    # the yearly tables' columns are the app's headings (not ASCII: left as they are)
    for key in dictionary.PROJECTION + dictionary.SPEHR:
        assert all(c.isascii() for c in dictionary.columns(key)), key


def test_the_guide_shows_the_dictionary():
    text = guide.markdown("Data dictionaries", App.PAGE)
    for key in dictionary.PROJECTION + dictionary.SPEHR + dictionary.OTHER:
        e = dictionary.entry(key)
        assert f"**{e.title}**" in text, key
        for c, m in e.columns:
            assert f"| {', '.join(dictionary._names(c))} | {m} |" in text, (key, c)
    for note in (dictionary.PERSON_ID, dictionary.BIRTHS_TWICE, dictionary.FIRST_INSTANT):
        assert note in text


def test_no_negative_zero():
    tab = (["a"], [[-0.0], [np.float64(-0.0)], [0.5]])
    assert exporters.to_csv(tab).split() == ["a", "0.0", "0.0", "0.5"]
    assert exporters.to_fixed_width(tab).split() == ["a", "0", "0", "0.5"]
    assert "-0" not in exporters.to_json({"t": tab})


def test_zip_is_stamped():
    a = exporters.to_zip({"x.txt": "x"}, T1)
    assert a == exporters.to_zip({"x.txt": "x"}, T1) != exporters.to_zip({"x.txt": "x"}, T2)


class Inputs:
    """Stands in for Shiny's `input`: `input.x()` and `input["x"]()` give the value set."""

    def __init__(self, **values):
        self.values = values

    def __getitem__(self, name):
        return lambda: self.values[name]

    __getattr__ = __getitem__


def test_schedules_record_files_and_nudges():
    k = np.zeros((2, 21), int)
    mx = k.copy()
    mx[:, 0], mx[0, 4] = 2, -1
    fx = np.zeros(21, int)
    fx[5] = 3
    made = provenance.schedule_inputs(
        dict(fx_src="upload", fx_file=[{"name": "my fertility.csv"}], mx_src="model",
               s_zm1=-1.5, s_zm2=0.0, s_zm3=0.5, nu_src="upload", nu_file=None,
               g_out=15.0, g_in=15.0, g_peak=23.0, g_child=0.3, g_ratio=1.0).get,
        None, {"mx": mx, "fx": fx, "nu": k, "nu_in": k}, 1.06, 5)
    rows = {(g, s): v for g, s, v in provenance.schedule_rows(made, hidden=False)}
    assert rows[("Fertility", "Schedule from")] == "my own file"
    assert rows[("Fertility", "File")] == "my fertility.csv"
    assert rows[("Fertility", "Sex ratio at birth (males per female)")] == "1.06"
    assert rows[("Fertility", "Nudges (clicks; each 0.01 births per woman-year)")] == "25-29: +3"
    assert rows[("Mortality", "Level")] == "-1.5"
    assert rows[("Mortality", "Nudges (clicks; each x1.1 or /1.1)")] == "0-4: +2; 20-24: F -1"
    # "My own file" with no file chosen yet: the sliders' schedule is used, and recorded
    assert rows[("Migration", "Schedule from")] == "model (sliders)"
    assert rows[("Migration", "Age at the labour-migration peak")] == "23"
    assert rows[("Migration", "Age groups of the rates (years)")] == "5"
    assert rows[("Migration", "Nudges, in-migration (clicks; each 1 per 1,000 per year)")] \
        == "none"
    # a mystery population: the sliders are not read, and nothing is given while it is hidden
    spec, name = mystery.mystery_pick("abc")
    made = provenance.schedule_inputs(dict(code="abc", nu_src="upload", nu_file=None,
                                           g_out=15.0, g_in=15.0, g_peak=23.0, g_child=0.3,
                                           g_ratio=1.0).get,
                                      (spec, name), {"mx": k, "fx": fx, "nu": k, "nu_in": k},
                                      spec["srb"], 1)
    hidden = provenance.schedule_rows(made, hidden=True)
    assert ("Mystery population", "Mystery code", "abc") in hidden
    assert not any(name in v or provenance.value(spec["tfr"]) == v for _g, _s, v in hidden)
    shown = provenance.schedule_rows(made, hidden=False)
    assert ("Mystery population", "Country and year (revealed)", name) in shown
    assert ("Mystery population", "Total fertility rate", provenance.value(spec["tfr"])) in shown


# ----------------------------------------------------------------------------- the projection

PROJECTION = dict(seed=7, years=20, n0=300, reps=2, s_tfr=4.2, g_out=12.5, ob_rpy=3,
                  ob_start="2020-01-01")
# the Export list (srv_export.DATASETS)
DATA = ("all", "summary_projection", "summary_runs", "counts_projection", "counts_runs", "inputs",
        "lifetables", "micro", "events", "obs_people", "obs_visits", "obs_rounds",
        "spehr_episodes", "spehr_intervals", "spehr_truth_episodes")


def projection(when, formats=("csv",), spehr=True, after=None, data=DATA, **more):
    """The Export tab's downloads for the settings PROJECTION: {(table, format): (name,
    bytes)}, and the SPEHR database's as ("spehr", database, format). `after(ts)` changes the
    session before the downloads."""
    with pytest.MonkeyPatch.context() as mp, \
            test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
        mp.setattr(provenance, "now", lambda: when)
        ts.set_inputs(**_browser_start())
        ts.set_inputs(**dict(PROJECTION, **more))
        ts.set_inputs(ex_run="1")
        assert ts.is_ok, ts.error
        if after:
            after(ts)
        out = {}
        for fmt in formats:
            ts.set_inputs(ex_fmt=fmt)
            for name in data if fmt == "csv" else ("all", "micro"):
                ts.set_inputs(ex_data=name)
                out[(name, fmt)] = download(ts, "ex_dl")
        for db, fmt in (("observed", "duckdb"), ("both", "csv"), ("truth", "json")) \
                if spehr else ():
            ts.set_inputs(ex_spehr_db=db, ex_spehr_fmt=fmt)
            out[("spehr", db, fmt)] = download(ts, "ex_spehr_dl")
        assert ts.is_ok, ts.error
        return out


@pytest.fixture(scope="module")
def proj():
    return projection(T1, formats=("csv", "txt", "xlsx", "json"))


def test_projection_csv_is_a_zip_with_its_readme(proj):
    for k, (fname, blob) in proj.items():
        data, fmt = k[0], k[-1]
        if fmt != "csv" or data in ("all", "spehr"):
            continue
        base = f"popsims_{data}" + ("_run2" if data in ("micro", "events") or
                                   data.startswith(("obs_", "spehr_")) else "")
        assert fname == f"{base}_csv.zip", data
        files = unzip(blob)
        assert list(files) == [f"{base}.csv", "README.txt"], data
        readme = files["README.txt"].decode()
        assert readme.startswith(MADE_BY + ": Projection and forecast: ")
        assert "Made: 2026-12-07 09:30" in readme
        assert f"File: {fname}" in readme
        cols = rows(files[f"{base}.csv"])[0]
        described(data, cols)
        for c in cols:                    # the README names every column
            assert re.search(rf"^\s+(.*, )?{re.escape(c)}(, .*)?\s\s+\S", readme, re.M), (data, c)
        # the settings: the schedules, the projection, and for the runs the seed
        assert setting(readme, "Total fertility rate (level)") == "4.2"
        assert setting(readme, "Peak out-migration rate (per 1,000 per year)") == "12.5"
        assert setting(readme, "Initial population size") == "300"
        assert setting(readme, "Years projected") == "20"
        from_inputs = data in ("summary_projection", "counts_projection", "inputs", "lifetables")
        assert ("Random seed" in readme) == (not from_inputs), data
        if not from_inputs:
            assert setting(readme, "Random seed") == "7"
            assert setting(readme, "Number of forecast runs") == "2"
        one_run = base.endswith("_run2")
        assert ("Run in this file" in readme) == one_run
        assert ("Calendar date of year 0" in readme) == one_run
        fieldwork = data.startswith("obs_") or data in ("spehr_episodes", "spehr_intervals")
        assert ("Rounds per year" in readme) == fieldwork, data
        if fieldwork:
            assert setting(readme, "Rounds per year") == "3"
            assert setting(readme, "Calendar date of year 0") == "2020-01-01"


def test_projection_everything(proj):
    fname, blob = proj[("all", "csv")]
    files = unzip(blob)
    names = ["summary_projection", "summary_runs", "counts_projection", "counts_runs", "inputs",
             "lifetables"]
    assert fname == "popsims_all_csv.zip"
    assert list(files) == [f"{k}.csv" for k in names] + ["README.txt"]
    readme = files["README.txt"].decode()
    for k in names:
        assert f"{k}.csv: {dictionary.entry(k).title}" in readme
    assert setting(readme, "Random seed") == "7"
    # the schedule table's zeros are zeros
    assert not re.search(r"(^|,)-0(\.0)?(,|$)", files["inputs.csv"].decode(), re.M)
    # text: the same, as fixed-width files
    fname, blob = proj[("all", "txt")]
    assert fname == "popsims_all_txt.zip"
    assert list(unzip(blob)) == [f"{k}.txt" for k in names] + ["README.txt"]
    assert " -0 " not in unzip(blob)["inputs.txt"].decode()
    assert list(unzip(proj[("micro", "txt")][1])) == ["popsims_micro_run2.txt", "README.txt"]


def test_projection_workbook_and_json_hold_the_two_tables(proj):
    fname, blob = proj[("all", "xlsx")]
    assert fname == "popsims_all.xlsx"
    wb = openpyxl.load_workbook(io.BytesIO(blob), read_only=True)
    assert wb.sheetnames[0] == "summary_projection" and wb.sheetnames[-2:] == [
        "Run_Settings", "Data_Dictionary"]
    sheet = {n: [[c.value for c in r] for r in wb[n].iter_rows()] for n in wb.sheetnames[-2:]}
    fname, blob = proj[("all", "json")]
    assert fname == "popsims_all.json"
    js = json.loads(blob)
    assert list(js)[-2:] == ["Run_Settings", "Data_Dictionary"]
    for settings, dic, columns in (
            (sheet["Run_Settings"][1:], sheet["Data_Dictionary"][1:],
             {t: sheet_cols(wb, t) for t in wb.sheetnames}),
            ([list(r.values()) for r in js["Run_Settings"]],
             [list(r.values()) for r in js["Data_Dictionary"]],
             {t: list(v[0]) for t, v in js.items()})):
        s = table_settings(settings)
        assert s["Made by"] == MADE_BY and s["Date made"].startswith("2026-12-07 09:30")
        assert s["Random seed"] == "7" and s["Total fertility rate (level)"] == "4.2"
        assert {r[0] for r in dic} == set(columns)
        assert all(r[2] for r in dic)
        have = {(r[0], r[1]) for r in dic}
        for t, cols in columns.items():   # every column of every table has a row
            assert all((t, c) in have for c in cols), t
    one = json.loads(proj[("micro", "json")][1])
    assert list(one) == ["micro", "Run_Settings", "Data_Dictionary"]
    assert table_settings([list(r.values()) for r in one["Run_Settings"]])[
        "Run in this file"] == "2"


def sheet_cols(wb, name):
    return [c.value for c in next(wb[name].iter_rows(max_row=1))]


def test_projection_spehr_database(proj):
    fname, blob = proj[("spehr", "observed", "duckdb")]
    assert fname == "popsims_spehr_run2_observed.duckdb"
    s = table_settings(duck(blob, 'SELECT * FROM "Run_Settings"'))
    assert s["Made by"] == MADE_BY and s["Random seed"] == "7" and s["Run in this file"] == "2"
    assert s["Rounds per year"] == "3" and s["Periods (AD_Time_Intervals)"].startswith("Whole")
    dic = duck(blob, 'SELECT * FROM "Data_Dictionary"')
    tables = {r[0] for r in duck(blob, "SELECT table_name FROM information_schema.tables")}
    named = {r[0] for r in dic}
    plain = {t for t in tables if not t.startswith(("tmp_", "Select_", "Check_", "V_"))}
    assert plain <= named, plain - named
    assert {"tmp_*", "Select_*", "Check_*", "V_Persons"} <= named
    have = {(r[0], r[1]): r[2] for r in dic}
    for t in plain:                       # every column of every table has a meaning
        for (c,) in duck(blob, "SELECT column_name FROM information_schema.columns "
                               f"WHERE table_name = '{t}'"):
            assert have.get((t, c)), (t, c)
    assert dictionary.PERSON_ID in {r[2] for r in dic if r[0] == "A_Observed_Episodes"}

    fname, blob = proj[("spehr", "both", "csv")]
    assert fname == "popsims_spehr_run2_both_csv.zip"
    files = unzip(blob)
    readme = files["README.txt"].decode()
    for db in ("truth", "observed"):
        assert {f"{db}/Run_Settings.csv", f"{db}/Data_Dictionary.csv",
                f"{db}/A_Observed_Episodes.csv"} <= set(files)
        assert rows(files[f"{db}/Run_Settings.csv"])[1] == ["This file", "Made by", MADE_BY]
    for f in files:
        if f.endswith(".csv"):
            described(f.split("/")[1][:-4], rows(files[f])[0])
    assert "Person_Key" in readme and setting(readme, "Random seed") == "7"

    fname, blob = proj[("spehr", "truth", "json")]
    assert fname == "popsims_spehr_run2_truth.json"
    js = json.loads(blob)
    assert list(js)[-2:] == ["Run_Settings", "Data_Dictionary"]
    assert js["Run_Settings"]["Value"][0] == MADE_BY
    # the complete history uses the calendar only, not the fieldwork
    assert "Rounds per year" not in js["Run_Settings"]["Setting"]
    assert "Calendar date of year 0" in js["Run_Settings"]["Setting"]


def test_projection_twice_is_the_same_but_for_the_date(proj):
    again = projection(T1, formats=("csv", "txt", "xlsx", "json"))
    later = projection(T2, formats=("csv", "json"))
    for k, (fname, blob) in proj.items():
        if k[-1] == "duckdb":             # a database file: the same tables
            for t in ("Run_Settings", "Data_Dictionary", "A_Observed_Episodes", "Events"):
                sql = f'SELECT * FROM "{t}"'
                assert duck(blob, sql) == duck(again[k][1], sql), t
        else:
            assert again[k] == (fname, blob), k
    for k, (fname, blob) in later.items():
        assert fname == proj[k][0]
        if k[-1] == "duckdb":
            a = duck(blob, 'SELECT * FROM "Run_Settings"')
            b = duck(proj[k][1], 'SELECT * FROM "Run_Settings"')
            assert [x for x, y in zip(a, b) if x != y] == [("This file", "Date made",
                                                            "2027-01-15 16:05 +0000")]
        elif fname.endswith(".zip"):
            a, b = unzip(blob), unzip(proj[k][1])
            assert list(a) == list(b)
            for f in a:
                if f == "README.txt":
                    assert a[f] != b[f]
                    assert without_date(a[f].decode()) == without_date(b[f].decode())
                elif f.endswith("Run_Settings.csv"):
                    assert [x for x, y in zip(rows(a[f]), rows(b[f])) if x != y] == [
                        ["This file", "Date made", "2027-01-15 16:05 +0000"]]
                else:
                    assert a[f] == b[f], (k, f)
        else:
            a, b = json.loads(blob), json.loads(proj[k][1])
            assert a.pop("Run_Settings") != b.pop("Run_Settings") and a == b


def test_projection_records_the_last_run_not_the_screen():
    def change(ts):
        ts.set_inputs(s_tfr=6.5, n0=900, seed=99)        # no Run pressed: auto is off

    out = projection(T1, spehr=False, after=change, auto=False)
    runs = unzip(out[("summary_runs", "csv")][1])["README.txt"].decode()
    assert setting(runs, "Total fertility rate (level)") == "4.2"
    assert setting(runs, "Initial population size") == "300"
    assert setting(runs, "Random seed") == "7"
    ccpm = unzip(out[("summary_projection", "csv")][1])["README.txt"].decode()
    assert setting(ccpm, "Total fertility rate (level)") == "6.5"
    assert setting(ccpm, "Initial population size") == "900"
    both = unzip(out[("all", "csv")][1])["README.txt"].decode()
    a = both.index("Fertility (the forecast's tables: the inputs when it last ran)")
    b = both.index("Fertility (the projection's tables: the inputs now, changed since the "
                   "forecast last ran)")
    assert setting(both[a:], "Total fertility rate (level)") == "4.2"
    assert setting(both[b:], "Total fertility rate (level)") == "6.5"


def test_mystery_population_is_not_given_away():
    def texts(out):
        return [unzip(blob)["README.txt"].decode() for (data, fmt), (_f, blob) in out.items()
                if fmt == "csv"] + [json.dumps(json.loads(out[("all", "json")][1])[
                    "Run_Settings"])]

    spec, name = mystery.mystery_pick("student42")
    secret = (name, f"{spec['tfr']:.10g}", f"{spec['zm1']:.10g}")
    # while hidden, the schedules and the life tables are not offered at all
    offered = [k for k in DATA if k not in ("inputs", "lifetables")]
    hidden = projection(T1, formats=("csv", "json"), spehr=False, data=offered, mystery=True,
                        code="student42")
    for text in texts(hidden):
        assert "student42" in text and "hidden" in text
        assert "Total fertility rate" not in text and not re.search(r"^\s+Level\s\s", text, re.M)
        assert not any(s in text for s in secret)
    shown = projection(T1, formats=("csv", "json"), spehr=False, mystery=True,
                       code="student42", reveal=True)
    for text in texts(shown):
        assert all(s in text for s in secret)


# ----------------------------------------------------------------------------- SPEHS

# a seed is any text (seeds.py), kept as typed in every record of the settings
SEED = "a@b.org, <no. 7>; \"été\" 日本"
SPEHS = dict(ps_seed=SEED, ps_years=6, ps_scale=1, ps_seedprev=12, ps_outside=2.5, ps_rpy=1,
             ps_sero=1,
             ps_consent=75, ps_va=85, ps_start="2020-01-01")
KEYS = tuple(study.KEY_TABLES)


def spehs(when, period="1", tables=KEYS, databases=True, **more):
    with pytest.MonkeyPatch.context() as mp, \
            test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
        mp.setattr(provenance, "now", lambda: when)
        ts.set_inputs(**_browser_start())
        ts.set_inputs(**dict(SPEHS, ps_period=period, **more))
        ts.set_inputs(**{"ps_run": 1})
        assert ts.is_ok, ts.error
        out = {}
        for db in ("observed", "truth"):
            ts.set_inputs(ps_ytab=db, ps_db=db, ps_tfmt="csv")
            out[("yearly", db)] = download(ts, "ps_ydl")
            for t in tables:
                ts.set_inputs(ps_tab=t)
                out[(t, db)] = download(ts, "ps_tdl")
        ts.set_inputs(ps_db="both", ps_tab="partners", ps_tfmt="json")
        out[("partners", "both")] = download(ts, "ps_tdl")
        for db, fmt in (("observed", "duckdb"), ("both", "duckdb"), ("truth", "json"),
                        ("both", "csv")) if databases else ():
            ts.set_inputs(ps_db=db, ps_fmt=fmt)
            out[("db", db, fmt)] = download(ts, "ps_dl")
        if databases:
            # the network has its own button since 2026-12-09 (it was a "format" of the
            # database: the UI audit, SP-11); the year-by-year table is one of Export's tables
            ts.set_inputs(ps_db="observed", ps_fmt="duckdb")
            out[("db", "observed", "graphml")] = download(ts, "ps_net")
            ts.set_inputs(ps_db="both", ps_tab="year_by_year", ps_tfmt="csv")
            out[("yearly", "both")] = download(ts, "ps_tdl")
            ts.set_inputs(ps_tfmt="json")
            out[("yearly", "json")] = download(ts, "ps_tdl")
        assert ts.is_ok, ts.error
        return out


@pytest.fixture(scope="module")
def run():
    return spehs(T1)


def spehs_settings(text):
    assert text.startswith(MADE_BY + ": SPEHS: ")
    assert setting(text, "Random seed") == SEED
    assert setting(text, "Random seed, as a number") == str(seeds.number(SEED))
    assert setting(text, "Years recorded") == "6"
    assert setting(text, "Starting population (copies of the 2,524 people)") == "1"
    assert setting(text, "HIV at the start, ages 15-49 (%; each person by chance)") == "12"
    # in the slider's unit, a scenario's lever's too (it was "0.00015" a month, or "off")
    assert setting(text, "Infection from outside (per 10,000 a month, ages 15-48)") == "2.5"
    # SPEHS's own rates, by single years of age
    assert setting(text, "Age groups of the rates (years)") == "1"
    assert setting(text, "Background mortality") == "Gwembe table (the model's own)"
    assert setting(text, "Migration") == "from the inputs (below)"
    assert setting(text, "Peak out-migration rate (per 1,000 per year)") == "15"
    assert setting(text, "Calendar date of year 0") == "2020-01-01"


def test_spehs_tables_are_zips_with_their_readme(run):
    for t in KEYS:
        table = study.KEY_TABLES[t]
        for db in ("observed", "truth"):
            fname, blob = run[(t, db)]
            assert fname == f"popsims_spehs_{db}_{t}_csv.zip"
            files = unzip(blob)
            assert list(files) == [f"popsims_spehs_{db}_{t}.csv", "README.txt"]
            cols = rows(files[f"popsims_spehs_{db}_{t}.csv"])[0]
            described(table, cols)
            assert cols == dictionary.columns(table), table
            readme = files["README.txt"].decode()
            spehs_settings(readme)
            assert setting(readme, "Periods (AD_Time_Intervals)") == "1 year"
            assert ("Serosurvey" in readme) == (db == "observed")
            if db == "observed":
                assert setting(readme, "Serosurvey") == "every 1 round(s)"
                assert setting(readme, "Consent to an HIV test (%)") == "75"
                assert setting(readme, "Verbal autopsy done (%)") == "85"
            if "Person_ID" in cols:       # said where a student meets it
                assert "join the two databases on Person_Key, never on Person_ID" in \
                    " ".join(readme.split())
    assert "use the Female rows only" in " ".join(
        unzip(run[("rates", "observed")][1])["README.txt"].decode().split())
    fname, blob = run[("partners", "both")]
    assert fname == "popsims_spehs_partners_json.zip"
    files = unzip(blob)
    assert list(files) == ["popsims_spehs_observed_partners.json", "popsims_spehs_truth_partners.json",
                           "README.txt"]
    assert isinstance(json.loads(files["popsims_spehs_truth_partners.json"]), list)


def test_spehs_person_id_differs_and_person_key_matches(run):
    """What the dictionary says of Person_ID and Person_Key (review B's finding 9)."""
    def people(db):
        r = rows(unzip(run[("intervals", db)][1])[f"popsims_spehs_{db}_intervals.csv"])
        i, k, dob = (r[0].index(c) for c in ("Person_ID", "Person_Key", "DOB"))
        return {x[k]: (x[i], x[dob]) for x in r[1:]}

    truth, observed = people("truth"), people("observed")
    shared = set(truth) & set(observed)
    assert len(shared) > 1000
    assert all(truth[k][1] == observed[k][1] for k in shared)       # the same people
    assert sum(truth[k][0] != observed[k][0] for k in shared) > 0.9 * len(shared)


def test_spehs_year_by_year(run):
    for db, key in (("truth", "yearly_truth"), ("observed", "yearly_observed")):
        fname, blob = run[("yearly", db)]
        assert fname == f"popsims_spehs_{db}_year_by_year_csv.zip"
        files = unzip(blob)
        assert list(files) == [f"popsims_spehs_{db}_year_by_year.csv", "README.txt"]
        cols = rows(files[f"popsims_spehs_{db}_year_by_year.csv"])[0]
        described(key, cols)
        assert cols == dictionary.columns(key)
        readme = files["README.txt"].decode()
        spehs_settings(readme)
        assert setting(readme, "Periods (AD_Time_Intervals)") == "1 year (always, for this table)"
    # Export's copy (the UI audit, D6): for its database choice, here both, the same two tables
    fname, blob = run[("yearly", "both")]
    assert fname == "popsims_spehs_year_by_year_csv.zip"
    files = unzip(blob)
    assert sorted(files) == ["README.txt", "popsims_spehs_observed_year_by_year.csv",
                             "popsims_spehs_truth_year_by_year.csv"]
    for db in ("truth", "observed"):
        name = f"popsims_spehs_{db}_year_by_year.csv"
        assert files[name] == unzip(run[("yearly", db)][1])[name], db
    table = rows(files["popsims_spehs_truth_year_by_year.csv"])
    described("yearly_truth", table[0])
    # and as JSON: the same headings and numbers, null where the CSV is empty
    js = json.loads(unzip(run[("yearly", "json")][1])["popsims_spehs_truth_year_by_year.json"])
    assert [list(r) for r in js] == [table[0]] * (len(table) - 1)
    for a, b in zip(js, table[1:]):
        assert all(v is None if t == "" else v == t if isinstance(v, str) else v == float(t)
                   for v, t in zip(a.values(), b))


def test_spehs_databases(run):
    fname, blob = run[("db", "observed", "duckdb")]
    assert fname == "popsims_spehs_observed.duckdb"
    s = table_settings(duck(blob, 'SELECT * FROM "Run_Settings"'))
    assert s["Made by"] == MADE_BY and s["Random seed"] == SEED and s["Years recorded"] == "6"
    assert s["Consent to an HIV test (%)"] == "75"
    dic = duck(blob, 'SELECT * FROM "Data_Dictionary"')
    have = {(r[0], r[1]): r[2] for r in dic}
    tables = {r[0] for r in duck(blob, "SELECT table_name FROM information_schema.tables")}
    for t in tables:
        if t.startswith(("tmp_", "Select_", "Check_", "V_")):
            continue
        assert have.get((t, "(table)")), t
        for (c,) in duck(blob, "SELECT column_name FROM information_schema.columns "
                               f"WHERE table_name = '{t}'"):
            assert have.get((t, c)), (t, c)

    fname, blob = run[("db", "both", "duckdb")]
    assert fname == "popsims_spehs_both_duckdb.zip"
    files = unzip(blob)
    assert list(files) == ["popsims_spehs_observed.duckdb", "popsims_spehs_truth.duckdb", "README.txt"]
    spehs_settings(files["README.txt"].decode())
    assert duck(files["popsims_spehs_truth.duckdb"], 'SELECT "Value" FROM "Run_Settings" LIMIT 1') \
        == [(MADE_BY,)]

    fname, blob = run[("db", "truth", "json")]
    assert fname == "popsims_spehs_truth.json"
    js = json.loads(blob)
    assert list(js)[-2:] == ["Run_Settings", "Data_Dictionary"]
    d = js["Data_Dictionary"]
    have = {(t, c): m for t, c, m in zip(d["Table"], d["Column"], d["Meaning"])}
    for t, tab in js.items():             # every table and column of the database
        assert have.get((t, "(table)")), t
        for c in tab:
            assert have.get((t, c)), (t, c)
        if dictionary.entry(t).columns:
            assert list(tab) == dictionary.columns(t), t

    fname, blob = run[("db", "both", "csv")]
    assert fname == "popsims_spehs_both_csv.zip"
    files = unzip(blob)
    assert {"observed/Run_Settings.csv", "truth/Data_Dictionary.csv", "observed/A_Rounds.csv",
            "README.txt"} <= set(files)
    spehs_settings(files["README.txt"].decode())

    fname, blob = run[("db", "observed", "graphml")]
    assert fname == "popsims_spehs_observed_graphml.zip"
    files = unzip(blob)
    assert list(files) == ["popsims_spehs_observed.graphml", "README.txt"]
    assert files["popsims_spehs_observed.graphml"].startswith(b"<?xml")
    readme = files["README.txt"].decode()
    spehs_settings(readme)
    assert "person_key" in readme and "union_id" in readme


def test_spehs_twice_is_the_same_but_for_the_date(run):
    again = spehs(T1)
    later = spehs(T2, tables=("episodes",), databases=False)
    for k, (fname, blob) in run.items():
        assert again[k][0] == fname
        if fname.endswith(".duckdb"):
            for t in ("Run_Settings", "Data_Dictionary", "A_Observed_Episodes", "Influences"):
                sql = f'SELECT * FROM "{t}"'
                assert duck(blob, sql) == duck(again[k][1], sql), t
        elif k == ("db", "both", "duckdb"):
            a, b = unzip(blob), unzip(again[k][1])
            assert a["README.txt"] == b["README.txt"] and list(a) == list(b)
        else:
            assert again[k][1] == blob, k
    for k, (fname, blob) in later.items():
        assert fname == run[k][0]
        a, b = unzip(blob), unzip(run[k][1])
        assert list(a) == list(b)
        for f in a:
            if f == "README.txt":
                assert "Made: 2027-01-15 16:05 +0000" in a[f].decode()
                assert without_date(a[f].decode()) == without_date(b[f].decode())
            else:
                assert a[f] == b[f], (k, f)


def test_a_mystery_population_does_not_reach_spehs():
    """SPEHS took a mystery population's mortality, and its record had to hide it (the audit of
    inputs, 2026-12-08). Since 2026-12-09 SPEHS's mortality is its own page's."""
    spec, name = mystery.mystery_pick("student42")
    out = spehs(T1, tables=("rates",), databases=False, mystery=True, code="student42",
                sm_src="model", sm_zm1=1.5)
    readme = unzip(out[("rates", "truth")][1])["README.txt"].decode()
    assert setting(readme, "Background mortality") == "from the inputs (below)"
    assert setting(readme, "Level") == "1.5"
    assert "Mystery" not in readme and "student42" not in readme and name not in readme


def test_period_start_tables_are_empty_only_in_the_observed_first_period(run):
    """By design (docs/spec/spehr-analysis.md 4.14): the tables that count people at each
    period's first instant count no one in the observed database's first period, which
    starts before the first visit; with the period 'Whole HDSS' that is the only period. The
    dictionary says so (dictionary.FIRST_INSTANT)."""
    whole = spehs(T1, period="0", tables=(), databases=True)
    for db, empty in (("observed", True), ("truth", False)):
        files = unzip(whole[("db", "both", "csv")][1])
        for t in ("A_Time_Sex_Age_Population", "A_Time_Age_Mothers",
                  "A_Time_Sex_Age_Marital_Status", "A_Time_Household_Sizes"):
            r = rows(files[f"{db}/{t}.csv"])
            n = sum(int(x[r[0].index("Persons")]) for x in r[1:])
            assert (n == 0) == empty, (db, t, n)
            assert dictionary.FIRST_INSTANT in dictionary.entry(t).notes
    # with 1-year periods the observed database's later years have people
    files = unzip(run[("db", "both", "csv")][1])
    r = rows(files["observed/A_Time_Sex_Age_Population.csv"])
    by_year = {}
    for x in r[1:]:
        by_year[x[0]] = by_year.get(x[0], 0) + int(x[3])
    years = list(by_year)
    assert by_year[years[0]] == 0 and all(by_year[y] > 1500 for y in years[1:])


# ----------------------------------------------------------------------------- Scenarios

def scenarios(when):
    with pytest.MonkeyPatch.context() as mp, \
            test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
        mp.setattr(provenance, "now", lambda: when)
        ts.set_inputs(**_browser_start())
        ts.set_inputs(sc_years=5, sc_reps=2, sc_seed=11, sc_a_start=20, sc_b_start=5,
                      sc_b_transmission=0.5)
        ts.set_inputs(**{"sc_run": 1})
        assert ts.is_ok, ts.error
        ts.set_inputs(sc_b_transmission=1.5)         # after the run: not what made it
        return download(ts, "sc_dl")


def test_scenarios_download():
    fname, blob = scenarios(T1)
    assert fname == "popsims_spehs_scenarios_by_year_csv.zip"
    files = unzip(blob)
    assert list(files) == ["popsims_spehs_scenarios_by_year.csv", "README.txt"]
    r = rows(files["popsims_spehs_scenarios_by_year.csv"])
    cols = r[0]
    described("scenarios", cols)
    assert cols == dictionary.columns("scenarios")
    assert cols[:3] == ["scenario", "year", "runs"]
    assert {f"lever_{k}" for k, *_ in SC.LEVERS} <= set(cols)
    assert {"people_mean", "people_min", "people_max", "hiv_prevalence_15_49_pct_mean",
            "hiv_infections_max", "births_per_1000_mean"} <= set(cols)
    body = [dict(zip(cols, x)) for x in r[1:]]
    assert [x["scenario"] for x in body] == ["A"] * 6 + ["B"] * 6      # 5 years and End
    assert [x["year"] for x in body[:6]] == ["2025", "2026", "2027", "2028", "2029", "End"]
    assert {x["runs"] for x in body} == {"2"}
    assert {x["lever_affairs"] for x in body[:6]} == {"1.0"}
    assert {x["lever_affairs"] for x in body[6:]} == {"0.5"}
    assert {x["lever_transmission"] for x in body[6:]} == {"0.5"}       # the run's, not 1.5
    for x in body:
        if x["year"] != "End":
            assert float(x["people_min"]) <= float(x["people_mean"]) <= float(x["people_max"])
            assert float(x["births_min"]) <= float(x["births_mean"]) <= float(x["births_max"])
        else:
            assert x["births_mean"] == "" and float(x["people_mean"]) > 0
    readme = files["README.txt"].decode()
    assert readme.startswith(MADE_BY + ": Scenarios: ")
    assert setting(readme, "First seed") == "11"
    assert setting(readme, "Seeds of the runs (the same for A and B)") == "11, 12"
    assert setting(readme, "Runs of each scenario") == "2"
    assert setting(readme, "Years") == "5"
    a, b = readme.index("Scenario A: levers"), readme.index("Scenario B: levers")
    # HIV at the start is each scenario's own, with its other levers
    start = "HIV at the start (% of ages 15-49, each person by chance)"
    assert setting(readme[a:b], start) == "20" and setting(readme[b:], start) == "5"
    assert {x["lever_start"] for x in body[:6]} == {"20.0"}
    assert {x["lever_start"] for x in body[6:]} == {"5.0"}
    assert setting(readme[a:b], "Transmission per sex act (x the model's)") == "1"
    assert setting(readme[b:], "Transmission per sex act (x the model's)") == "0.5"
    assert setting(readme[b:], "Affair activity (x the model's)") == "0.5"
    assert setting(readme, "Peak out-migration rate (per 1,000 per year)") == "15"
    # the runs took the rates by single years of age, whatever the projection's age groups
    assert setting(readme, "Age groups of the rates (years)") == "1"
    assert setting(readme, "Calendar date of year 0") == "2025-01-01"
    assert scenarios(T1) == (fname, blob)
    later = unzip(scenarios(T2)[1])
    assert later["popsims_spehs_scenarios_by_year.csv"] == files["popsims_spehs_scenarios_by_year.csv"]
    assert without_date(later["README.txt"].decode()) == without_date(readme)
