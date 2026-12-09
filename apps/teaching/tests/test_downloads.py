"""The downloads students use for their analyses, through the app as a browser uses it (Shiny's
test server; Sam, 2026-12-05):

- the Projection tab: a mystery population from a code and a seed; the Export tab's observed
  people and its SPEHR observed event history are the same for the same code and seed, and
  differ for another; the SPEHR database (DuckDB) holds the same episodes as the table;
- the SPEHS tab: the observed event history and the observed intervals from a seed, the same
  for the same seed.

A table comes as a zip: the CSV, named as the zip without its ending, and README.txt (what
made it and what its columns mean; tests/test_download_records.py). `table` takes the CSV out.
"""

import csv
import io
import tempfile
import zipfile
from pathlib import Path

import duckdb
import pytest
from shiny import reactive
from shiny.session import session_context
from shiny.testserver import test_server

import app as App
from test_guides import _browser_start

EPISODE_COLUMNS = ["Person_ID", "Person_Key", "Sex", "DOB", "Mother_ID", "Interval", "Episode",
                   "Start", "Start_Event", "Stop", "Stop_Event", "Other_Person_ID", "Age_Start",
                   "Age_Stop", "Years"]


def download(ts, name):
    """What the browser receives from a download button: (file name, bytes)."""
    sess = ts._async_session._session
    info = sess._downloads[name]
    with session_context(sess), reactive.isolate():
        fname = info.filename() if callable(info.filename) else info.filename
        data = b"".join(x if isinstance(x, bytes) else x.encode() for x in info.handler())
    return fname, data


def rows(data):
    return list(csv.reader(io.StringIO(data.decode())))


def table(download):
    """(the CSV's name, its bytes) from a table's download, a zip of the CSV and README.txt."""
    fname, data = download
    assert fname.endswith("_csv.zip"), fname
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert z.namelist() == [fname[:-8] + ".csv", "README.txt"]
        return z.namelist()[0], z.read(z.namelist()[0])


def projection(code, seed, **inputs):
    """The Export tab's downloads for a mystery population from `code` and `seed`."""
    with test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
        ts.set_inputs(**_browser_start())
        ts.set_inputs(mystery=True, code=code, seed=seed, years=40)
        ts.set_inputs(ex_fmt="csv", ex_run="0", **inputs)
        assert ts.is_ok, ts.error
        out = {}
        for data in ("obs_people", "spehr_episodes"):
            ts.set_inputs(ex_data=data)
            out[data] = table(download(ts, "ex_dl"))
        ts.set_inputs(ex_spehr_db="observed", ex_spehr_fmt="duckdb")
        out["duckdb"] = download(ts, "ex_spehr_dl")
        assert ts.is_ok, ts.error
        return out


@pytest.fixture(scope="module")
def runs():
    return {k: projection(*k) for k in (("student42", 7), ("student42", 8), ("student43", 7))}


def test_projection_same_code_and_seed_same_files(runs):
    again = projection("student42", 7)
    for k in ("obs_people", "spehr_episodes"):
        assert again[k] == runs[("student42", 7)][k], k
    for k in ("obs_people", "spehr_episodes"):
        assert runs[("student42", 8)][k][1] != runs[("student42", 7)][k][1], k
        assert runs[("student43", 7)][k][1] != runs[("student42", 7)][k][1], k


def test_projection_observed_event_history(runs):
    fname, data = runs[("student42", 7)]["spehr_episodes"]
    assert fname == "popsims_spehr_episodes_run1.csv"
    r = rows(data)
    assert r[0] == EPISODE_COLUMNS and len(r) > 100
    starts = {x[8] for x in r[1:]}
    stops = {x[10] for x in r[1:]}
    assert {"Born", "first observation"} <= starts
    assert {"Birth", "Death", "last observation"} <= stops
    # the people the HDSS registered are the persons of the event history
    people = rows(runs[("student42", 7)]["obs_people"][1])
    assert len({x[1] for x in r[1:]}) == len(people) - 1


def test_projection_spehr_database_has_the_same_episodes(runs):
    fname, data = runs[("student42", 7)]["duckdb"]
    assert fname == "popsims_spehr_run1_observed.duckdb"
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "x.duckdb"
        path.write_bytes(data)
        con = duckdb.connect(str(path), read_only=True)
        n, years = con.execute("SELECT COUNT(*), SUM(Years) FROM A_Observed_Episodes").fetchone()
        n_iv, years_iv = con.execute(
            "SELECT COUNT(*), SUM(Years) FROM A_Observed_Intervals").fetchone()
        con.close()
    r = rows(runs[("student42", 7)]["spehr_episodes"][1])
    assert n == len(r) - 1                       # the SQL's episodes are the Rust's
    assert abs(years - sum(float(x[14]) for x in r[1:])) < 1e-6 * years
    assert abs(years - years_iv) < 1e-6 * years and n >= n_iv


def spehs(seed):
    with test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
        ts.set_inputs(**_browser_start())
        ts.set_inputs(ps_seed=seed, ps_db="observed", ps_tfmt="csv")
        ts.set_inputs(**{"ps_run": 1})
        assert ts.is_ok, ts.error
        out = {}
        for t in ("episodes", "intervals"):
            ts.set_inputs(ps_tab=t)
            out[t] = table(download(ts, "ps_tdl"))
        return out


def test_spehs_observed_event_history_and_intervals():
    a, b, c = spehs(7), spehs(7), spehs(8)
    assert a == b
    fname, data = a["episodes"]
    assert fname == "popsims_spehs_observed_episodes.csv"
    r = rows(data)
    assert r[0] == EPISODE_COLUMNS and len(r) > 100
    assert {"Birth", "Marriage", "Death"} <= {x[10] for x in r[1:]}
    assert a["intervals"][0] == "popsims_spehs_observed_intervals.csv"
    assert c["episodes"][1] != data
