"""The integrity of the downloads (Sam, 2026-12-10: "have we tested integrity of the exports?").

test_downloads.py and test_download_records.py check that each download is named, zipped,
described and recorded as it should be; test_spehr_analysis.py and test_twin_spehr.py that the
Rust and the SQL analyses agree in memory. These tests check the files themselves, through the
app as a browser uses it, on one small Projection run and one small SPEHS run:

- **it opens in the tool it is for**: CSV is rectangular and DuckDB's own CSV reader reads it;
  JSON parses strictly (no NaN or Infinity, which JavaScript and R refuse); a workbook opens in
  openpyxl with numbers as numbers; fixed-width text reads by column position; GraphML parses
  as XML, its typed values as their types; a DuckDB file opens read-only;
- **the same table is the same in every format**: cell by cell and row by row, CSV, Excel, JSON
  and text (text to 6 significant figures: `exporters._txt`); a SPEHR database as DuckDB (its
  analyses the SQL's) and as CSV and JSON (the Rust's); a single table and the database's copy;
- **its numbers are the run's**: the numbers the app shows (Observation's summary, Results' note,
  SPEHS Export's counts, the Rounds view) equal the files'; the one-run tables agree with each
  other and with the summary and counts (people, births, deaths, moves, the population by sex
  and age from the exact times, person-years); the dictionary's definitions hold (rates per
  1,000 person-years, ratios, dates within their stated years);
- **keys and dates are whole**: every reference in a SPEHR database points to a row, the
  database's own Check_ views are empty, IDs are unique, every date lies in the run;
- **large values survive** (CSV, JSON and Excel exactly; text to 6 significant figures, and a
  large number whole, not in an exponent).
"""

import csv
import datetime
import io
import json
import math
import re
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from pathlib import Path

import duckdb
import numpy as np
import openpyxl
import pytest
from shiny.testserver import test_server

import app as App
from popsims import exporters, provenance
from spehs import spehr, study
from test_coherence import show
from test_download_records import KEYS, SPEHS, T1
from test_downloads import download
from test_guides import _browser_start

YEAR = datetime.timedelta(days=365.25)
SECOND = 1 / (365.25 * 86400)                  # a second, in years

# ----------------------------------------------------------------------------- readers


def unzip(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert z.testzip() is None
        return {n: z.read(n) for n in z.namelist()}


def member(data):
    """The data file of a one-table zip (the other is README.txt)."""
    files = unzip(data)
    (name,) = [n for n in files if n != "README.txt"]
    return files[name]


def _no_constant(name):
    raise ValueError(f"not JSON: {name}")


def strict_json(data):
    """JSON as JavaScript's JSON.parse and R's jsonlite read it: NaN and Infinity refused."""
    return json.loads(data, parse_constant=_no_constant)


def from_csv(data):
    """(columns, rows of text); every row as long as the header."""
    r = list(csv.reader(io.StringIO(data.decode())))
    assert all(len(x) == len(r[0]) for x in r), "a row of another length"
    return r[0], r[1:]


def from_txt(data):
    """Fixed-width text read by position: each column ends where its right-aligned name ends,
    and starts two characters after the one before."""
    lines = data.decode().split("\n")
    assert lines[-1] == ""
    head, body = lines[0], lines[1:-1]
    ends, i = [], 0
    for name in head.split():
        i = head.index(name, i) + len(name)
        ends.append(i)
    starts = [0] + [e + 2 for e in ends[:-1]]
    assert all(len(x) == len(head) for x in body), "a line of another width"
    return head.split(), [[x[a:b].strip() for a, b in zip(starts, ends)] for x in body]


def from_xlsx(data, sheet):
    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True)
    r = [[c.value for c in row] for row in wb[sheet].iter_rows()]
    wb.close()
    # (a row's empty cells at its end are not written)
    return r[0], [x + [None] * (len(r[0]) - len(x)) for x in r[1:]]


def sheets(data):
    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True)
    try:
        return wb.sheetnames
    finally:
        wb.close()


def csv_by_duckdb(data, folder):
    """(columns, number of rows) as DuckDB's CSV reader reads the file."""
    path = Path(tempfile.mkstemp(suffix=".csv", dir=folder)[1])
    path.write_bytes(data)
    rel = duckdb.read_csv(str(path), header=True)
    return list(rel.columns), len(rel.fetchall())


class Duck:
    """A downloaded DuckDB file, opened read-only from a temp folder."""

    def __init__(self, data):
        self.dir = tempfile.TemporaryDirectory()
        path = Path(self.dir.name) / "x.duckdb"
        path.write_bytes(data)
        self.con = duckdb.connect(str(path), read_only=True)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.con.close()
        self.dir.cleanup()

    def sql(self, q):
        return self.con.execute(q).fetchall()

    def one(self, q):
        return self.con.execute(q).fetchone()[0]

    def table(self, name):
        cur = self.con.execute(f'SELECT * FROM "{name}"')
        return [c[0] for c in cur.description], cur.fetchall()


# ----------------------------------------------------------------------------- comparisons


def same(text, value, figures=None):
    """A CSV cell (text) and the same cell from another format: a number, text, a bool or
    None. `figures`: numbers need agree only to so many significant figures."""
    if text == "":
        return value is None
    if isinstance(value, bool):
        return text == str(value)
    if isinstance(value, datetime.datetime):
        return text == str(value)
    if isinstance(value, (int, float)):
        try:
            x = float(text)
        except ValueError:
            return False
        if figures is None:
            return float(value) == x
        return abs(float(value) - x) <= 0.5 * 10 ** (1 - figures) * abs(x) * (1 + 1e-9)
    return value == text


def kind(v):
    """A value's kind, as a reader sees it: missing, bool, number or text."""
    return "missing" if v is None else "bool" if isinstance(v, bool) else \
        "number" if isinstance(v, (int, float)) else "text"


def txt_value(t):
    """A cell of the fixed-width text as the value it stands for ('.' is missing)."""
    if t == ".":
        return None
    if t in ("TRUE", "FALSE"):
        return t == "TRUE"
    try:
        return int(t)
    except ValueError:
        try:
            return float(t)
        except ValueError:
            return t


def differences(cols, rows, other_rows, figures=None, label=""):
    """The cells where `other_rows` (typed values, in the same order) differ from `rows`
    (CSV text): a list of a few (row, column, csv, other)."""
    assert len(other_rows) == len(rows), (label, len(other_rows), len(rows))
    bad = []
    for i, (a, b) in enumerate(zip(rows, other_rows)):
        for c, x, y in zip(cols, a, b):
            if not same(x, y, figures):
                bad.append((i, c, x, y))
    return bad[:5]


def number(text):
    """The first number in a cell of the app's tables ("544 (99.8%)" -> 544)."""
    return float(re.match(r"-?[\d,]+(\.\d+)?", text).group().replace(",", ""))


def shown_rows(html):
    """An html_table's body as lists of cell texts."""
    return [[c.strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", r, re.S)]
            for r in re.findall(r"<tr>(.*?)</tr>", html, re.S) if "<td" in r]


def day(text):
    return datetime.date.fromisoformat(text[:10])


def stamp(text):
    return datetime.datetime.fromisoformat(text)


# ----------------------------------------------------------------------------- the projection

START = datetime.datetime(2020, 1, 1)
# small, with deaths and departures (net out-migration), three rounds a year
PROJECTION = dict(seed=7, years=20, n0=300, reps=2, s_tfr=4.2, g_out=12.5, g_in=5.0, ob_rpy=3,
                  ob_start="2020-01-01")
END = START + 20 * YEAR
TABLES = ("summary_projection", "summary_runs", "counts_projection", "counts_runs", "inputs",
          "lifetables", "micro", "events", "obs_people", "obs_visits", "obs_rounds",
          "spehr_episodes", "spehr_intervals", "spehr_truth_episodes")
FORMATS = ("csv", "xlsx", "txt", "json")


@pytest.fixture(scope="module")
def proj():
    """Export's downloads for run 2 of PROJECTION: every table in every format, "Every table"
    in each, the run's SPEHR databases in each format; and what the app shows of the run."""
    out = {}
    with pytest.MonkeyPatch.context() as mp, \
            test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
        mp.setattr(provenance, "now", lambda: T1)      # one moment for every file
        ts.set_inputs(**_browser_start())
        ts.set_inputs(**PROJECTION)
        ts.set_inputs(ex_run="1")
        assert ts.is_ok, ts.error
        for fmt in FORMATS:
            ts.set_inputs(ex_fmt=fmt)
            for name in TABLES + ("all",):
                ts.set_inputs(ex_data=name)
                out[(name, fmt)] = download(ts, "ex_dl")
        for db in ("truth", "observed"):
            for fmt in ("duckdb", "csv", "json"):
                ts.set_inputs(ex_spehr_db=db, ex_spehr_fmt=fmt)
                out[("spehr", db, fmt)] = download(ts, "ex_spehr_dl")
        out["ob_summary"], out["total_note"] = show(ts, "ob_summary", "total_note")
        assert ts.is_ok, ts.error
    return out


def csv_table(proj, name):
    return from_csv(member(proj[(name, "csv")][1]))


def records(proj, name):
    cols, rows = csv_table(proj, name)
    return [dict(zip(cols, r)) for r in rows]


def test_projection_tables_open_and_agree_in_every_format(proj, tmp_path):
    """Each table of Export in CSV, Excel, JSON and fixed-width text: the same columns, the
    same rows in the same order, the same values (text to 6 significant figures, '.' for
    missing); and "Every table" holds the same tables as their own downloads."""
    for name in TABLES:
        cols, rows = csv_table(proj, name)
        assert rows, name
        # (the life table's lx and Lx differ only in case: a reader whose names ignore case,
        # as DuckDB's, SAS's and SPSS's do, renames the second; R and pandas keep both)
        read_as = ["Lx_1" if (name, c) == ("lifetables", "Lx") else c for c in cols]
        assert csv_by_duckdb(member(proj[(name, "csv")][1]), tmp_path) == (read_as, len(rows)), \
            name
        # Excel
        blob = proj[(name, "xlsx")][1]
        assert sheets(blob) == [name, "Run_Settings", "Data_Dictionary"]
        x_cols, x_rows = from_xlsx(blob, name)
        assert x_cols == cols, name
        assert not differences(cols, rows, x_rows, label=name), (name, "xlsx")
        # JSON: and a whole number stays a whole number
        js = strict_json(proj[(name, "json")][1])
        assert list(js) == [name, "Run_Settings", "Data_Dictionary"]
        assert all(list(r) == cols for r in js[name]), name
        j_rows = [list(r.values()) for r in js[name]]
        assert not differences(cols, rows, j_rows, label=name), (name, "json")
        assert all(isinstance(v, int) == bool(re.fullmatch(r"-?\d+", t))
                   for a, b in zip(rows, j_rows) for t, v in zip(a, b)
                   if v is not None and not isinstance(v, (bool, str))), name
        # a number in the workbook is a number, not text that looks like one (JSON's types)
        assert all(kind(x) == kind(j) for a, b in zip(x_rows, j_rows) for x, j in zip(a, b)), \
            name
        # fixed-width text
        t_cols, t_rows = from_txt(member(proj[(name, "txt")][1]))
        assert t_cols == cols, name
        t_rows = [[txt_value(v) for v in r] for r in t_rows]
        assert not differences(cols, rows, t_rows, figures=6, label=name), (name, "txt")
    # "Every table": the projection's and the forecast's tables, as their own downloads
    whole = [k for k in TABLES if k not in ("micro", "events") and not k.startswith(("obs_",
                                                                                      "spehr_"))]
    files = unzip(proj[("all", "csv")][1])
    assert [f for f in files if f != "README.txt"] == [f"{k}.csv" for k in whole]
    for k in whole:
        assert files[f"{k}.csv"] == member(proj[(k, "csv")][1]), k
    txt = unzip(proj[("all", "txt")][1])
    for k in whole:
        assert txt[f"{k}.txt"] == member(proj[(k, "txt")][1]), k
    blob = proj[("all", "xlsx")][1]
    assert sheets(blob) == list(whole) + ["Run_Settings", "Data_Dictionary"]
    js = strict_json(proj[("all", "json")][1])
    for k in whole:
        cols, rows = csv_table(proj, k)
        assert not differences(cols, rows, from_xlsx(blob, k)[1], label=k), k
        assert not differences(cols, rows, [list(r.values()) for r in js[k]], label=k), k


def test_projection_one_run_tables_are_the_run(proj):
    """The one-run tables say what the app shows of the run (Observation's summary), and agree
    with one another and with the forecast's summary and counts: no person lost or counted
    twice, every id joined."""
    shown = {r[0]: r[1] for r in shown_rows(proj["ob_summary"])}
    M, E, P = records(proj, "micro"), records(proj, "events"), records(proj, "obs_people")
    V, R = records(proj, "obs_visits"), records(proj, "obs_rounds")
    entry, exit_ = Counter(m["entry"] for m in M), Counter(m["exit"] for m in M)
    assert exit_["died"] and exit_["emigrated"] and entry["born"]   # the cases are there
    # people: unique ids, from 0, and every reference to one is to one of them
    ids = [int(m["person_id"]) for m in M]
    assert ids == list(range(len(M)))
    assert {int(m["mother_id"]) for m in M} <= set(ids) | {-1}
    assert len(M) == number(shown["People who ever lived in the area"])
    assert entry["born"] == number(shown["Births in the area"])
    assert exit_["died"] == number(shown["Deaths in the area"])
    assert exit_["emigrated"] == number(shown["Departures from the area"])
    # the complete history's events: one birth each, and an entry and an exit as the person's
    events = Counter(e["event"] for e in E)
    assert {int(e["person_id"]) for e in E} == set(ids)
    assert events["birth"] == len(M) and events["present at start"] == entry["initial"]
    assert events["in-migration"] == entry["immigrated"] and events["death"] == exit_["died"]
    assert events["out-migration"] == exit_["emigrated"]
    assert events["present at end"] == exit_["alive"]
    keys = [(int(e["person_id"]), float(e["time_years"])) for e in E]
    assert keys == sorted(keys)                                     # by person and date
    # the HDSS's register
    reg = [int(p["person_id"]) for p in P]
    assert len(set(reg)) == len(reg) and set(reg) <= set(ids)
    assert len(P) == number(shown["Registered (enrolled or registered at birth)"])
    assert len(M) - len(P) == number(shown["Never registered (left or died before being found)"])
    assert sum(p["observed_from"] == "birth" for p in P) == number(
        shown["… of whom registered from birth"])
    end = Counter(p["end_type"] for p in P)
    assert end["died"] == number(shown["Deaths recorded"]) == sum(
        int(r["deaths_recorded"]) for r in R)
    assert end["moved out"] == number(shown["Departures recorded"]) == sum(
        int(r["departures_recorded"]) for r in R)
    assert {int(p["mother_id"]) for p in P} <= set(reg) | {-1}
    born = {int(m["person_id"]): m for m in M}
    assert all(p["sex"] == born[int(p["person_id"])]["sex"]
               and p["birth_date"] == born[int(p["person_id"])]["birth_date"] for p in P)
    visits = Counter(int(v["person_id"]) for v in V)
    assert set(visits) == set(reg)
    assert all(visits[int(p["person_id"])] == int(p["visits"]) for p in P)
    assert len(R) == number(shown["Rounds"]) and [int(r["round"]) for r in R] == list(range(len(R)))
    observed = sum(float(p["observed_years"]) for p in P)
    assert abs(observed - number(shown["Person-years observed"])) <= 0.5 + 1e-3
    # the forecast's summary and counts for this run (run 2)
    S = [s for s in records(proj, "summary_runs") if s["run"] == "2"]
    C = [c for c in records(proj, "counts_runs") if c["run"] == "2"]
    for k, s in enumerate(S[:-1]):
        for col, m_col, kind, step in (("births", "entry", "born", "entry_interval"),
                                       ("deaths", "exit", "died", "exit_interval"),
                                       ("emigrants", "exit", "emigrated", "exit_interval")):
            assert float(s[col]) == sum(m[m_col] == kind and int(m[step]) == k for m in M), \
                (col, k)
    assert float(S[-1]["population"]) == exit_["alive"]
    # the population by sex and age at every step's start, from the events' exact times
    life = {}
    for e in E:
        p, t = int(e["person_id"]), float(e["time_years"])
        b, a, z = life.get(p, (None, None, None))
        if e["event"] == "birth":
            b = t
        if e["event"] in ("present at start", "in-migration") or (
                e["event"] == "birth" and born[p]["entry"] == "born"):
            a = t
        if e["event"] in ("death", "out-migration", "present at end"):
            z = t
        life[p] = (b, a, z)
    ages = sorted({int(c["age"]) for c in C})
    for s in S[:-1]:
        y = int(s["year"])
        want = Counter()
        for p, (b, a, z) in life.items():
            if a <= y < z:
                group = max(g for g in ages if g <= y - b)
                want[(born[p]["sex"], group)] += 1
        got = {(c["sex"], int(c["age"])): float(c["count"]) for c in C if int(c["year"]) == y}
        assert {k: v for k, v in got.items() if v} == want, y
        assert float(s["population"]) == sum(want.values())


def test_projection_columns_mean_what_the_dictionary_says(proj):
    """The dictionary's definitions (Guide › Data dictionaries) hold in the files: the summary's
    ratios and rates from its own columns and from the counts; the person records' dates within
    their stated years; the events' dates, times and ages; the observed years; every date in the
    run."""
    for summary, counts in (("summary_runs", "counts_runs"),
                            ("summary_projection", "counts_projection")):
        S, C = records(proj, summary), records(proj, counts)
        by = {}
        for c in C:
            key = (c.get("run"), int(c["year"]))
            group = "child" if int(c["age"]) < 15 else "old" if int(c["age"]) >= 65 else "work"
            by.setdefault(key, Counter())[group] += float(c["count"])
            by[key][c["sex"]] += float(c["count"])
        for s, nxt in zip(S, S[1:] + [None]):
            k = by[(s.get("run"), int(s["year"]))]
            P0 = float(s["population"])
            assert float(s["females"]) == pytest.approx(k["F"], rel=1e-12)
            assert float(s["males"]) == pytest.approx(k["M"], rel=1e-12)
            assert P0 == pytest.approx(k["F"] + k["M"], rel=1e-12)
            assert float(s["sex_ratio"]) == pytest.approx(100 * k["M"] / k["F"], rel=1e-12)
            assert float(s["child_dependency"]) == pytest.approx(100 * k["child"] / k["work"],
                                                                 rel=1e-12)
            assert float(s["old_age_dependency"]) == pytest.approx(100 * k["old"] / k["work"],
                                                                   rel=1e-12)
            assert float(s["dependency_ratio"]) == pytest.approx(
                100 * (k["child"] + k["old"]) / k["work"], rel=1e-12)
            if s["births"] == "":                         # each run's (or the projection's) end
                assert nxt is None or nxt.get("run") != s.get("run")
                continue
            P1 = float(nxt["population"])
            n = int(s["step_to_year"]) - int(s["year"])
            assert int(nxt["year"]) == int(s["step_to_year"])
            py = n * (P0 + P1) / 2
            for rate, flow in (("cbr", "births"), ("cdr", "deaths"),
                               ("net_migration_rate", "net_migrants")):
                assert float(s[rate]) == pytest.approx(1000 * float(s[flow]) / py, rel=1e-9,
                                                       abs=1e-12), (summary, rate)
            assert float(s["growth_rate_pct"]) == pytest.approx(100 * math.log(P1 / P0) / n,
                                                                rel=1e-9, abs=1e-12)
            if "immigrants" in s:
                assert float(s["net_migrants"]) == float(s["immigrants"]) - float(s["emigrants"])

    first, last = START.date(), END.date()

    def date_at(years):
        """The date `years` after year 0, as the app writes it (observation.iso_dates)."""
        return first + datetime.timedelta(days=math.floor(years * 365.25))

    # person records: each date within the step its columns name
    for m in records(proj, "micro"):
        b = day(m["birth_date"])
        assert date_at(float(m["birth_from"])) <= b <= date_at(float(m["birth_to"])), m
        assert int(m["birth_interval"]) * 5 == float(m["birth_from"])   # 5-year steps
        if m["entry"] == "born":
            assert m["entry_date"] == m["birth_date"]
            assert m["entry_interval"] == m["birth_interval"]
        elif m["entry"] == "initial":
            assert day(m["entry_date"]) == first and b <= first
        else:
            assert first <= day(m["entry_date"]) <= last
        if m["exit"] == "alive":
            assert m["exit_date"] == m["exit_from"] == m["exit_to"] == ""
            assert m["exit_interval"] == "-1"
        else:
            x = day(m["exit_date"])
            assert date_at(float(m["exit_from"])) <= x <= date_at(float(m["exit_to"])), m
            assert first <= x <= last
    # events: the date is year 0 plus the time; the age is the time since the person's birth
    birth = {}
    for e in records(proj, "events"):
        t = float(e["time_years"])
        assert day(e["date"]) == date_at(t)
        if e["event"] == "birth":
            birth[e["person_id"]] = t
            assert float(e["age_years"]) == 0.0
        else:
            assert float(e["age_years"]) == t - birth[e["person_id"]]
            assert 0.0 <= t <= 20.0
    # the HDSS's dates: in the run; observed years = the observed interval
    for p in records(proj, "obs_people"):
        a, b = day(p["obs_start_date"]), day(p["obs_end_date"])
        assert first <= day(p["enrollment_date"]) and a <= b <= last
        assert abs(float(p["observed_years"]) * 365.25 - (b - a).days) <= 1
        assert (p["end_type"] == "died") == (p["death_date"] != "")
        assert (p["end_type"] == "moved out") == (p["departure_date"] != "")
    for v in records(proj, "obs_visits"):
        assert day(v["date"]) == first + datetime.timedelta(days=int(v["day"]))
        assert first <= day(v["date"]) <= last
    for r in records(proj, "obs_rounds"):
        assert first <= day(r["start_date"]) <= day(r["end_date"]) <= last
        assert int(r["found"]) <= int(r["people_to_visit"])
        assert 0.0 <= float(r["found_rate"]) <= 1.0


# ----------------------------------------------------------------------------- SPEHR databases

# the objects only a DuckDB file holds: the SQL's working tables and views (dictionary.py)
DUCKDB_ONLY = ("tmp_", "Select_", "Check_", "V_")
# (table, column, the table and column it refers to)
REFERENCES = [
    ("Influences", "Event_ID", "Events", "Event_ID"),
    ("Influences", "State_ID", "States", "State_ID"),
    ("Influences", "Influence_Type_ID", "Influence_Types", "Influence_Type_ID"),
    ("Influences", "Observation_Event_ID", "Events", "Event_ID"),
    ("Influences", "Observation_Action_ID", "Observation_Actions", "Observation_Action_ID"),
    ("Events", "Event_Type_ID", "Event_Types", "Event_Type_ID"),
    ("Events", "Observation_Event_ID", "Events", "Event_ID"),
    ("States", "State_Type_ID", "State_Types", "State_Type_ID"),
    ("Memberships", "Collection_State_ID", "States", "State_ID"),
    ("Memberships", "Membership_State_ID", "States", "State_ID"),
    ("Memberships", "Member_State_ID", "States", "State_ID"),
    ("Memberships", "Membership_Type_ID", "Membership_Types", "Membership_Type_ID"),
    ("Memberships", "Observation_Event_ID", "Events", "Event_ID"),
    ("State_Numbers", "State_ID", "States", "State_ID"),
    ("State_Numbers", "Attribute_Type_ID", "Attribute_Types", "Attribute_Type_ID"),
    ("State_Texts", "State_ID", "States", "State_ID"),
    ("State_Texts", "Attribute_Type_ID", "Attribute_Types", "Attribute_Type_ID"),
    ("Event_Numbers", "Event_ID", "Events", "Event_ID"),
    ("Event_Numbers", "Attribute_Type_ID", "Attribute_Types", "Attribute_Type_ID"),
    ("Event_Texts", "Event_ID", "Events", "Event_ID"),
    ("Event_Texts", "Attribute_Type_ID", "Attribute_Types", "Attribute_Type_ID"),
    ("A_Observed_Intervals", "Person_ID", "States", "State_ID"),
    ("A_Observed_Intervals", "Mother_ID", "States", "State_ID"),
    ("A_Observed_Episodes", "Person_ID", "A_Observed_Intervals", "Person_ID"),
    ("A_Observed_Episodes", "Other_Person_ID", "States", "State_ID"),
    ("A_Observed_Event_Histories", "Event_ID", "Events", "Event_ID"),
    ("A_Observed_Event_Histories", "Person_ID", "A_Observed_Intervals", "Person_ID"),
    ("A_Relations", "Event_ID", "Events", "Event_ID"),
    ("A_Relations", "Person_ID", "States", "State_ID"),
    ("A_Relations", "Other_Person_ID", "States", "State_ID"),
    ("A_Partners", "Union_ID", "States", "State_ID"),
    ("A_Partners", "Person_ID", "States", "State_ID"),
    ("A_Partners", "Partner_ID", "States", "State_ID"),
    ("A_Kin", "Person_ID", "States", "State_ID"),
    ("A_Kin", "Ancestor_ID", "States", "State_ID"),
]


def database_is_whole(db, start, end, before):
    """A downloaded SPEHR database (`Duck`): its keys unique, every reference to a row, its own
    checks (the Check_ views) empty, every date in the run but those of the kinds `before`
    (the history of the people there at the start), every interval and episode in order."""
    for table, key in (("States", "State_ID"), ("Events", "Event_ID")):
        assert db.one(f"SELECT COUNT(*) - COUNT(DISTINCT {key}) FROM {table}") == 0, table
    for table, col, parent, key in REFERENCES:
        orphans = db.one(f'SELECT COUNT(*) FROM "{table}" t WHERE t."{col}" IS NOT NULL AND '
                         f'NOT EXISTS (SELECT 1 FROM "{parent}" p WHERE p."{key}" = t."{col}")')
        assert orphans == 0, (table, col)
    for (view,) in db.sql("SELECT table_name FROM information_schema.tables "
                          "WHERE table_name LIKE 'Check_%'"):
        assert db.one(f'SELECT COUNT(*) FROM "{view}"') == 0, view
    # a person has one key, and a key one person
    assert db.one("SELECT COUNT(*) FROM (SELECT Person_ID FROM A_Observed_Intervals "
                  "GROUP BY 1 HAVING COUNT(DISTINCT Person_Key) <> 1)") == 0
    assert db.one("SELECT COUNT(*) FROM (SELECT Person_Key FROM A_Observed_Intervals "
                  "GROUP BY 1 HAVING COUNT(DISTINCT Person_ID) <> 1)") == 0
    # dates: the record starts at the Initiate event; observation within the run
    types = dict(db.sql("SELECT Event_Name, Event_Type_ID FROM Event_Types"))
    assert db.sql(f"SELECT Event_Timestamp FROM Events WHERE Event_Type_ID = "
                  f"{types['Initiate']}") == [(start,)]
    lo, hi = db.sql("SELECT MIN(Event_Timestamp), MAX(Event_Timestamp) FROM Events")[0]
    assert start - 120 * YEAR < lo and hi <= end
    early = {name for (name,) in db.sql(
        f"SELECT DISTINCT t.Event_Name FROM Events e JOIN Event_Types t USING (Event_Type_ID) "
        f"WHERE e.Event_Timestamp < TIMESTAMP '{start}'")}
    assert early <= set(before), early
    assert db.one("SELECT COUNT(*) FROM A_Observed_Intervals WHERE NOT (DOB <= Start AND "
                  f"Start <= Stop AND Start >= TIMESTAMP '{start}' AND "
                  f"Stop <= TIMESTAMP '{end}' AND (DOD IS NULL OR DOD >= DOB))") == 0
    assert db.one("SELECT COUNT(*) FROM A_Observed_Episodes e WHERE NOT EXISTS (SELECT 1 FROM "
                  "A_Observed_Intervals i WHERE i.Person_ID = e.Person_ID AND "
                  "i.Interval = e.Interval AND i.Start <= e.Start AND e.Start <= e.Stop AND "
                  "e.Stop <= i.Stop)") == 0


def database_formats_agree(duck_data, csv_files, js, name, tmp_path):
    """One SPEHR database as a DuckDB file, a zip of CSV files (`csv_files`: {table: bytes})
    and a JSON object: the same tables, columns and rows, in order, cell by cell. The DuckDB
    file's analyses are the SQL's, the others' the Rust's: those agree to 1e-12 (as in
    test_spehr_analysis.py); the rest exactly. The DuckDB file also has the SQL's working
    objects and their lines in Data_Dictionary; the "File" setting names each file. Returns the
    row counts."""
    assert list(js) == list(csv_files), name
    counts = {}
    with Duck(duck_data) as db:
        objects = [t for (t,) in db.sql("SELECT table_name FROM information_schema.tables")]
        assert {t for t in objects if not t.startswith(DUCKDB_ONLY)} == set(csv_files), name
        for table, data in csv_files.items():
            cols, rows = from_csv(data)
            assert list(js[table]) == cols, (name, table)
            j_rows = [list(r) for r in zip(*js[table].values())] if cols else []
            if table == "Run_Settings":                  # all but the file's own name
                keep = [i for i, r in enumerate(rows) if r[1] != "File"]
                rows, j_rows = [rows[i] for i in keep], [j_rows[i] for i in keep]
            d_cols, d_rows = db.table(table)
            if table == "Run_Settings":
                d_rows = [r for r in d_rows if r[1] != "File"]
            assert d_cols == cols, (name, table)
            assert not differences(cols, rows, j_rows, label=table), (name, table, "json")
            if table == "Data_Dictionary":               # and the SQL's objects
                assert [r for r in d_rows if not r[0].startswith(DUCKDB_ONLY)] == \
                    [tuple(r) for r in rows if not r[0].startswith(DUCKDB_ONLY)], name
                continue
            if table.startswith("A_"):
                bad = [(i, c, x, y) for i, (a, b) in enumerate(zip(rows, d_rows))
                       for c, x, y in zip(cols, a, b)
                       if not (same(x, y) or isinstance(y, float) and x != "" and
                               math.isclose(float(x), y, rel_tol=1e-12, abs_tol=1e-300))]
                assert len(d_rows) == len(rows) and not bad, (name, table, bad[:5])
            else:
                assert not differences(cols, rows, d_rows, label=table), (name, table, "duckdb")
            counts[table] = len(rows)
        # and a second CSV reader reads what the first does
        for table in ("States", "Events", "Influences", "A_Observed_Episodes",
                      "A_Observed_Intervals", "Run_Settings"):
            cols, rows = from_csv(csv_files[table])
            assert csv_by_duckdb(csv_files[table], tmp_path) == (cols, len(rows)), table
    return counts


def database_files(out, key_csv, key_json, db):
    files = unzip(out[key_csv][1])
    csv_files = {n.split("/")[1][:-4]: v for n, v in files.items() if n.startswith(f"{db}/")}
    assert set(files) == {f"{db}/{t}.csv" for t in csv_files} | {"README.txt"}
    return csv_files, strict_json(out[key_json][1])


def test_projection_spehr_databases_open_and_agree(proj, tmp_path):
    """The run's SPEHR databases (Export › One forecast run): DuckDB, CSV and JSON hold the same
    tables; each database is whole; they are the run (its people and registered people, their
    keys, dates and person-years, what the app shows); Export's SPEHR tables are the database's."""
    shown = {r[0]: r[1] for r in shown_rows(proj["ob_summary"])}
    M, P = records(proj, "micro"), records(proj, "obs_people")
    for db in ("truth", "observed"):
        csv_files, js = database_files(proj, ("spehr", db, "csv"), ("spehr", db, "json"), db)
        database_formats_agree(proj[("spehr", db, "duckdb")][1], csv_files, js, db, tmp_path)
        with Duck(proj[("spehr", db, "duckdb")][1]) as d:
            database_is_whole(d, START, END, before={"Birth"})
        cols, rows = from_csv(csv_files["A_Observed_Intervals"])
        iv = [dict(zip(cols, r)) for r in rows]
        stops = Counter(x["Stop_Type"] for x in iv)
        years = sum(float(x["Years"]) for x in iv)
        if db == "truth":
            people = {int(m["person_id"]): m for m in M}
            assert sorted(int(x["Person_Key"]) for x in iv) == sorted(people)
            assert stops["death"] == sum(m["exit"] == "died" for m in M)
            assert stops["out-migration"] == sum(m["exit"] == "emigrated" for m in M)
            assert all(x["DOB"][:10] == people[int(x["Person_Key"])]["birth_date"] for x in iv)
            assert abs(years - number(shown["Person-years lived in the area"])) <= 0.5 + 1e-3
        else:
            people = {int(p["person_id"]): p for p in P}
            assert sorted(int(x["Person_Key"]) for x in iv) == sorted(people)
            assert stops["death"] == sum(p["end_type"] == "died" for p in P)
            assert stops["out-migration"] == sum(p["end_type"] == "moved out" for p in P)
            for x in iv:
                p = people[int(x["Person_Key"])]
                assert (x["Start"][:10], x["Stop"][:10]) == (p["obs_start_date"],
                                                             p["obs_end_date"])
                assert abs(float(x["Years"]) - float(p["observed_years"])) <= 2 * SECOND
            assert abs(years - number(shown["Person-years observed"])) <= 0.5 + 1e-3
    # Export's SPEHR tables are the databases' (written by another writer)
    for name, db, table in (("spehr_episodes", "observed", "A_Observed_Episodes"),
                            ("spehr_intervals", "observed", "A_Observed_Intervals"),
                            ("spehr_truth_episodes", "truth", "A_Observed_Episodes")):
        files = unzip(proj[("spehr", db, "csv")][1])
        assert member(proj[(name, "csv")][1]) == files[f"{db}/{table}.csv"], name


def test_projection_numbers_shown_are_the_files(proj):
    """Results' note on the population at the end: the projection's and the forecast runs'
    final sizes (mean and range) are the summaries'."""
    note = re.sub(r"<[^>]+>", "", proj["total_note"])
    m = re.search(r"projection gives ([\d,]+) people\. The 2 forecast runs give an average of "
                  r"([\d,]+) \(s\.d\. [\d,]+, range ([\d,]+)–([\d,]+)\)", note)
    assert m, note
    det = records(proj, "summary_projection")[-1]
    final = [float(s["population"]) for s in records(proj, "summary_runs")
             if int(s["year"]) == 20]
    assert len(final) == 2
    assert m.groups() == (f"{float(det['population']):,.0f}", f"{np.mean(final):,.0f}",
                          f"{min(final):,.0f}", f"{max(final):,.0f}")


# ----------------------------------------------------------------------------- SPEHS

SPEHS_START = datetime.datetime(2020, 1, 1)
SPEHS_END = SPEHS_START + 6 * YEAR
# the events dated before the record: the start population's births and marriages, as the HDSS
# asks them; the complete history also has its earlier marriages' ends (spehr::truth, "Earlier
# marriages") and the affairs and HIV infections current at the start
EARLIER = {"observed": {"Birth", "Wedding"},
           "truth": {"Birth", "Wedding", "Separation", "Death", "Affair begins",
                     "HIV infection"}}


@pytest.fixture(scope="module")
def run():
    """SPEHS › One run's downloads (the settings of test_download_records.py, 1-year periods):
    each database in each format, each table in each format, the network and the year-by-year
    table; and what Export and the Rounds view show."""
    out = {}
    with pytest.MonkeyPatch.context() as mp, \
            test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
        mp.setattr(provenance, "now", lambda: T1)
        ts.set_inputs(**_browser_start())
        ts.set_inputs(**dict(SPEHS, ps_period="1"))
        ts.set_inputs(ps_run=1)
        assert ts.is_ok, ts.error
        for db in ("truth", "observed"):
            ts.set_inputs(ps_db=db, ps_ytab=db)
            for fmt in ("duckdb", "csv", "json"):
                ts.set_inputs(ps_fmt=fmt)
                out[("db", db, fmt)] = download(ts, "ps_dl")
            out[("net", db)] = download(ts, "ps_net")
            out[("yearly", db)] = download(ts, "ps_ydl")
            for fmt in ("csv", "json"):
                ts.set_inputs(ps_tfmt=fmt)
                for t in KEYS:
                    ts.set_inputs(ps_tab=t)
                    out[(t, db, fmt)] = download(ts, "ps_tdl")
        out["note"], out["rounds"] = show(ts, "ps_export_note", "ps_rounds")
        assert ts.is_ok, ts.error
    return out


def test_spehs_databases_open_and_agree(run, tmp_path):
    """SPEHS › Export's databases: DuckDB, CSV and JSON hold the same tables; each is whole;
    their sizes are the ones Export shows."""
    note = re.sub(r"<[^>]+>", "", run["note"])
    for db, label in (("truth", "Complete history"), ("observed", "HDSS record")):
        csv_files, js = database_files(run, ("db", db, "csv"), ("db", db, "json"), db)
        counts = database_formats_agree(run[("db", db, "duckdb")][1], csv_files, js, db,
                                        tmp_path)
        m = re.search(rf"{label}: ([\d,]+) states, ([\d,]+) events, ([\d,]+) influences", note)
        assert m, note
        assert [int(x.replace(",", "")) for x in m.groups()] == [
            counts["States"], counts["Events"], counts["Influences"]]
        with Duck(run[("db", db, "duckdb")][1]) as d:
            database_is_whole(d, SPEHS_START, SPEHS_END, before=EARLIER[db])


def test_spehs_tables_are_the_databases(run):
    """Each table downloaded alone, as CSV and as JSON, is the database's table."""
    for db in ("truth", "observed"):
        files = unzip(run[("db", db, "csv")][1])
        js = strict_json(run[("db", db, "json")][1])
        for t in KEYS:
            table = study.KEY_TABLES[t]
            assert member(run[(t, db, "csv")][1]) == files[f"{db}/{table}.csv"], (db, t)
            rows = strict_json(member(run[(t, db, "json")][1]))
            assert rows == [dict(zip(js[table], r)) for r in zip(*js[table].values())], (db, t)


def test_spehs_network_is_the_database(run):
    """The GraphML file parses as XML, its typed values parse as their types, and it is the
    database's graph: a node for each person of the intervals and the graph extracts, an edge
    for each row of A_Relations and one for each partnership of A_Partners, no edge to a
    missing node, each node's key the person's."""
    ns = {"g": "http://graphml.graphdrawing.org/xmlns"}
    cast = {"long": int, "string": str, "double": float}

    def data(el, keys):
        """An element's data, by name, each value as its declared type."""
        return {keys[d.get("key")][0]: keys[d.get("key")][1](d.text)
                for d in el.findall("g:data", ns)}

    for db in ("truth", "observed"):
        root = ET.fromstring(member(run[("net", db)][1]))
        keys = {k.get("id"): (k.get("attr.name"), cast[k.get("attr.type")])
                for k in root.findall("g:key", ns)}
        graph = root.find("g:graph", ns)
        nodes = {}
        for el in graph.findall("g:node", ns):
            assert el.get("id") not in nodes
            nodes[el.get("id")] = data(el, keys)
        edges = [(e.get("source"), e.get("target"), data(e, keys))
                 for e in graph.findall("g:edge", ns)]
        js = strict_json(run[("db", db, "json")][1])
        R, P, iv = js["A_Relations"], js["A_Partners"], js["A_Observed_Intervals"]
        people = set(iv["Person_ID"]) | set(R["Person_ID"]) | set(R["Other_Person_ID"]) | \
            set(P["Person_ID"]) | set(P["Partner_ID"])
        assert {int(n[1:]) for n in nodes} == people, db
        assert all(a in nodes and b in nodes for a, b, _ in edges), db
        key = dict(zip(iv["Person_ID"], iv["Person_Key"]))
        assert all(nodes[f"p{p}"]["person_key"] == k for p, k in key.items()), db
        rel = Counter((a, b, d["event_id"]) for a, b, d in edges if d["kind"] == "relation")
        assert rel == Counter((f"p{a}", f"p{b}", e) for a, b, e in zip(
            R["Person_ID"], R["Other_Person_ID"], R["Event_ID"])), db
        pairs = sorted((a, b, d["union_id"]) for a, b, d in edges if d["kind"] == "partner")
        assert pairs == sorted({(f"p{a}", f"p{b}", u) for a, b, u in zip(
            P["Person_ID"], P["Partner_ID"], P["Union_ID"]) if a < b}), db
        assert len(pairs) == len(P["Person_ID"]) / 2 > 0, db


def test_spehs_year_by_year_and_rounds_are_the_databases(run):
    """The year-by-year table (1-year periods, as the databases here) adds up to the
    database's rates table year by year; the Rounds view shows the database's A_Rounds."""
    for db in ("truth", "observed"):
        cols, rows = from_csv(member(run[("yearly", db)][1]))
        y = [dict(zip(cols, r)) for r in rows if r[0] != "End"]
        js = strict_json(run[("db", db, "json")][1])
        rates = js["A_Time_Sex_Age_Rates"]
        assert [r["Year"] for r in y] == js["AD_Time_Intervals"]["Time_Interval"]
        for r in y:
            k = [i for i, t in enumerate(rates["Time_Interval"]) if t == r["Year"]]
            births = sum(rates["Births_Observed"][i] for i in k if rates["Sex"][i] == "Female")
            assert float(r["Births"]) == births, (db, r["Year"])
            assert float(r["Deaths"]) == sum(rates["Deaths_Observed"][i] for i in k)
            py = sum(rates["Person_Years_Observed"][i] for i in k)
            assert abs(float(r["Person-years"]) - py) <= 5e-4, (db, r["Year"])
            assert float(r["Birth rate (per 1,000)"]) == pytest.approx(
                1000 * births / py, abs=5e-4)
    shown = shown_rows(run["rounds"])
    R = strict_json(run[("db", "observed", "json")][1])["A_Rounds"]
    assert len(shown) == len(R["Round"]) > 0
    for i, s in enumerate(shown):
        assert number(s[0]) == R["Round"][i]
        assert s[1] == R["Start_Timestamp"][i][:10] and s[2] == R["End_Timestamp"][i][:10]
        assert s[3] == f"{100 * R['Found_Rate'][i]:.1f}%"
        assert [number(x) for x in (s[4], s[5], s[7], s[8], s[9])] == [
            R[c][i] for c in ("Households_Visited", "Households_Found", "People_Observed",
                              "Tests_Offered", "Tests_Done")]


# ----------------------------------------------------------------------------- large values

def test_large_and_awkward_values_survive(tmp_path):
    """The writers keep every digit (CSV, JSON, Excel; text to 6 significant figures), write
    missing as missing, never NaN or Infinity, never a negative zero, and keep text with
    commas, quotes, line breaks and XML's special characters."""
    ints = [2**53 - 1, -(2**53 - 1), 0, 7, 10**15]
    floats = [0.1 + 0.2, 1.2345678901234567e300, 5e-324, -1.2345678901234567e-7,
              123456789.12345679]
    texts = ['a, "quoted"\nline', "<&>\"'", "", "é ü", "=1+1"]
    tab = (["id", "x", "s", "y"],
           [[i, f, s, v] for i, f, s, v in zip(ints, floats, texts,
                                               [np.nan, np.inf, -0.0, np.float64(2.5), None])])
    want_y = [None, None, 0.0, 2.5, None]
    # CSV
    cols, rows = from_csv(exporters.to_csv(tab).encode())
    assert [int(r[0]) for r in rows] == ints and [float(r[1]) for r in rows] == floats
    assert [r[2] for r in rows] == texts
    assert [r[3] for r in rows] == ["", "", "0.0", "2.5", ""]
    # JSON
    js = strict_json(exporters.to_json({"t": tab}))["t"]
    assert [r["id"] for r in js] == ints and [r["x"] for r in js] == floats
    assert [r["s"] for r in js] == texts and [r["y"] for r in js] == want_y
    assert all(math.copysign(1, r["y"]) == 1 for r in js if r["y"] is not None)
    # Excel: every number a number, every text as written (none a formula)
    path = tmp_path / "t.xlsx"
    path.write_bytes(exporters.to_xlsx({"t": tab}))
    wb = openpyxl.load_workbook(path)
    got = [[c.value for c in r] for r in wb["t"].iter_rows(min_row=2)]
    assert [r[0] for r in got] == ints and [r[1] for r in got] == floats
    assert [r[2] for r in got] == texts
    assert [r[3] for r in got] == want_y
    assert wb["t"]["C6"].data_type == "s"
    # fixed-width text (the numbers only: a line break in a text cell would break its lines)
    num = (["id", "x", "y"], [[i, f, v] for i, f, v in zip(ints, floats, want_y)])
    cols, rows = from_txt(exporters.to_fixed_width(num).encode())
    assert [int(r[0]) for r in rows] == ints
    for r, f in zip(rows, floats):
        assert same(r[1], f, figures=6)
    assert [txt_value(r[2]) for r in rows] == [None, None, 0, 2.5, None]
    # a population of more than a million is written whole (it was 1.23457e+06 until the
    # audit found it, 2026-12-10)
    assert exporters.to_fixed_width((["n", "py"], [[1234567.0, 2345678.25]])).split() == \
        ["n", "py", "1234567", "2345678.25"]
    # the SPEHR writers: IDs, timestamps far from today, missing values (an event ID below 0
    # is unknown: missing)
    t = {"Person_ID": np.array([1, 2**40, 3], np.int64),
         "Event_ID": np.array([5, -1, 2**40], np.int64),
         "When": np.array(["1800-03-01T00:00:01", "NaT", "2199-12-31T23:59:59"],
                          "datetime64[s]"),
         "Years": np.array([1 / 3, np.nan, 1e-9]),
         "Name": np.array(["P1", "a, \"b\"", "<&>"], dtype=object)}
    want = [[1, 5, "1800-03-01 00:00:01", 1 / 3, "P1"],
            [2**40, None, None, None, 'a, "b"'],
            [3, 2**40, "2199-12-31 23:59:59", 1e-9, "<&>"]]
    cols, rows = from_csv(spehr.table_csv(t).encode())
    assert cols == list(t) and not differences(cols, rows, want)
    assert strict_json(spehr.table_json(t)) == [dict(zip(cols, r)) for r in want]
    assert strict_json(spehr.to_json({"T": t}))["T"] == {c: [r[j] for r in want]
                                                        for j, c in enumerate(cols)}
