"""SPEHR: the Structured Population Event History Register (Clark 2006, 2007).

The General Temporal Data Model has three parts:
  states      things that last (a person, a household, a marriage, a residence),
  events      instants of change (a birth, a death, a wedding, a move, an observation),
  influences  links saying how an event affects a state: it starts it, stops it, happens
              during it, or at its beginning or end; and how it changes the state's
              observation status (start, stop-start, stop, no change).
Memberships tie a collection (a household, a marriage) to a member (a person) through a
membership state (a residence, the marriage itself). Only events carry timestamps. Metadata
tables (the *_Types tables) define every kind of state, event, influence, membership and
attribute, so the schema never changes when new kinds are added.

The tables, their columns and the metadata with IDs 1-13 (influence types), 1-5 (event
types, attribute types) and 1-3 (state types) are the same as in the SPEHR 2.0 example
databases (SPEHR-Repeated-Demographic-Survey-OR-Population-Register-2.0.mdb), so the
example databases' queries run unchanged. The household simulator's own kinds of state,
event, influence and attribute come after them.

SPEHS adds partnerships of two kinds (marriages and affairs), pregnancies and HIV
infections (state types 6 and 7), and events for affairs, conceptions, pregnancy losses,
infections and HIV tests (event types 8-13).

This module defines the metadata, a builder for the data tables, the writers for DuckDB,
JSON, CSV and (the persons and their relations) GraphML, and runs the analysis chain of
spehr_sql.py.
"""

import csv
import io
import json
import math
import os
import shutil
import tempfile
import zipfile
from pathlib import Path

import numpy as np

from . import spehr_sql

# ----------------------------------------------------------------------------- metadata
#
# The metadata tables are data, not code: one CSV file per table in data/spehr (see its
# README). They are the only place the database's semantics are defined. The Rust crate
# (engines/rust/crates/spehr) compiles in the same files, and every database carries a copy.

META_DIR = Path(__file__).with_name("data") / "spehr"
# the metadata tables, in the order they are written
META_TABLES = ["State_Types", "Event_Types", "Influence_Actions", "Observation_Actions",
               "Influence_Types", "Membership_Types", "Attribute_Types", "State_Attributes",
               "Event_Attributes", "Analysis_Concepts", "Analysis_Influence_Types",
               "Metadata_Version"]


def _cell(v):
    """A CSV cell: an integer if it is one, None if empty, else the text."""
    if v == "":
        return None
    try:
        return int(v)
    except ValueError:
        return v


def _read_meta(name):
    with open(META_DIR / f"{name}.csv", newline="", encoding="utf-8") as f:
        r = csv.reader(f)
        cols = next(r)
        return [tuple(_cell(v) for v in row) for row in r], cols


META = {name: _read_meta(name) for name in META_TABLES}

# rows as tuples, in the files' column order
STATE_TYPES = META["State_Types"][0]
EVENT_TYPES = META["Event_Types"][0]
INFLUENCE_ACTIONS = META["Influence_Actions"][0]
OBSERVATION_ACTIONS = META["Observation_Actions"][0]
INFLUENCE_TYPES = META["Influence_Types"][0]
MEMBERSHIP_TYPES = META["Membership_Types"][0]
ATTRIBUTE_TYPES = META["Attribute_Types"][0]
STATE_ATTRIBUTES = META["State_Attributes"][0]
EVENT_ATTRIBUTES = META["Event_Attributes"][0]
ANALYSIS_CONCEPTS = META["Analysis_Concepts"][0]
ANALYSIS_INFLUENCE_TYPES = META["Analysis_Influence_Types"][0]
METADATA_VERSION = META["Metadata_Version"][0][0][0]

# the IDs the builders and checks use (tests/test_spehr_metadata.py checks them against the
# files' names)
ST_PLACE, ST_PERSON, ST_HOUSEHOLD, ST_UNION, ST_RESIDENCE, ST_PREGNANCY, ST_INFECTION = \
    1, 2, 3, 4, 5, 6, 7
(ET_INITIATE, ET_OBSERVATION, ET_BIRTH, ET_DEATH, ET_MOVE, ET_WEDDING, ET_SEPARATION,
 ET_AFFAIR_START, ET_AFFAIR_END, ET_CONCEPTION, ET_LOSS, ET_INFECTION, ET_TEST,
 ET_END) = range(1, 15)
A_START, A_DURING, A_STOP, A_REFERS = 1, 2, 3, 6
O_START, O_STOPSTART, O_STOP, O_NONE = 1, 2, 3, 4
M_RESIDENCE, M_WIFE, M_HUSBAND, M_AFFAIR = 1, 2, 3, 4
(AT_NAME, AT_SEX, AT_KEY, AT_ROUND, AT_FOUND, AT_MOVE_KIND, AT_ENTRY, AT_SEX_DRIVE, AT_CIRC,
 AT_CAUSE, AT_VA, AT_RESULT, AT_UNION_TYPE, AT_INFECTIONS) = \
    1, 2, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17
# the text of AT_INFECTIONS on the Initiate event of a record that holds every HIV infection
# of its people (a complete history): the analyses then count no infection as none, not as
# unknown (docs/spec/spehr-analysis.md, 2.2 and Q2)
ALL_RECORDED = "all recorded"

DATA_COLUMNS = {
    "States": ["State_ID", "State_Type_ID"],
    "Events": ["Event_ID", "Event_Type_ID", "Observation_Event_ID", "Event_Timestamp"],
    "Influences": ["Influence_Type_ID", "Event_ID", "State_ID", "Observation_Event_ID",
                   "Observation_Action_ID"],
    "Memberships": ["Collection_State_ID", "Membership_State_ID", "Member_State_ID",
                    "Membership_Percent", "Membership_Type_ID", "Observation_Event_ID"],
    "State_Numbers": ["State_ID", "State_Type_ID", "Attribute_Type_ID", "Observation_Event_ID",
                      "State_Number"],
    "State_Texts": ["State_ID", "State_Type_ID", "Attribute_Type_ID", "Observation_Event_ID",
                    "State_Text"],
    "Event_Numbers": ["Event_ID", "Event_Type_ID", "Attribute_Type_ID", "Observation_Event_ID",
                      "Event_Number"],
    "Event_Texts": ["Event_ID", "Event_Type_ID", "Attribute_Type_ID", "Observation_Event_ID",
                    "Event_Text"],
}


def influence_name(itype):
    return _INFLUENCE_NAME[int(itype)]


_INFLUENCE_NAME = {r[0]: r[1] for r in INFLUENCE_TYPES}


# ----------------------------------------------------------------------------- builder

def _vec(x, k, dtype=np.int64):
    return np.broadcast_to(np.asarray(x, dtype), (k,)).copy()


class Builder:
    """Collects rows of the SPEHR data tables in numpy chunks.

    An Observation_Event_ID left out (None) means: for an event, the event itself (it was
    recorded as it happened); for an influence, the Observation_Event_ID of its event."""

    def __init__(self):
        self.n_states = 0
        self.n_events = 0
        self.chunks = {k: [] for k in DATA_COLUMNS}

    def states(self, stype, k):
        ids = np.arange(self.n_states + 1, self.n_states + 1 + k, dtype=np.int64)
        self.n_states += k
        self.chunks["States"].append(dict(State_ID=ids, State_Type_ID=_vec(stype, k)))
        return ids

    def events(self, etype, t_years, obs_event=None):
        t = np.atleast_1d(np.asarray(t_years, float))
        k = len(t)
        ids = np.arange(self.n_events + 1, self.n_events + 1 + k, dtype=np.int64)
        self.n_events += k
        oe = ids.copy() if obs_event is None else _vec(obs_event, k)
        self.chunks["Events"].append(dict(Event_ID=ids, Event_Type_ID=_vec(etype, k),
                                          Observation_Event_ID=oe, t=t))
        return ids

    def influences(self, events, states, itype, obs_action=O_NONE, obs_event=None):
        e, s = np.broadcast_arrays(np.atleast_1d(np.asarray(events, np.int64)),
                                   np.atleast_1d(np.asarray(states, np.int64)))
        k = len(e)
        if not k:
            return
        oe = np.full(k, -1, np.int64) if obs_event is None else _vec(obs_event, k)
        self.chunks["Influences"].append(dict(
            Influence_Type_ID=np.full(k, itype, np.int64), Event_ID=e.copy(),
            State_ID=s.copy(), Observation_Event_ID=oe,
            Observation_Action_ID=_vec(obs_action, k)))

    def memberships(self, mtype, collection, membership, member, obs_event, percent=100.0):
        m = np.atleast_1d(np.asarray(membership, np.int64))
        k = len(m)
        if not k:
            return
        self.chunks["Memberships"].append(dict(
            Collection_State_ID=_vec(collection, k), Membership_State_ID=m,
            Member_State_ID=_vec(member, k), Membership_Percent=_vec(percent, k, float),
            Membership_Type_ID=np.full(k, mtype, np.int64),
            Observation_Event_ID=_vec(obs_event, k)))

    def attribute(self, table, ids, type_id, atype, values, obs_event):
        """A row per id in State_Numbers, State_Texts, Event_Numbers or Event_Texts;
        type_id is the state's or event's type."""
        ids = np.atleast_1d(np.asarray(ids, np.int64))
        k = len(ids)
        if not k:
            return
        cols = DATA_COLUMNS[table]
        val = np.broadcast_to(np.asarray(values), (k,)).copy()
        if table.endswith("Texts"):
            val = val.astype(object)
        self.chunks[table].append({cols[0]: ids, cols[1]: _vec(type_id, k),
                                   cols[2]: np.full(k, atype, np.int64),
                                   cols[3]: _vec(obs_event, k), cols[4]: val})

    def tables(self, start_date="2025-01-01", extra=None):
        """All tables as {name: {column: numpy array}}, metadata included."""
        out = {name: _meta(rows, cols) for name, (rows, cols) in META.items()}
        ev_obs = np.zeros(0, np.int64)
        for name, cols in DATA_COLUMNS.items():
            chunks = self.chunks[name]
            if name == "Events":
                cols = cols[:-1] + ["t"]
            if not chunks:
                tab = {c: np.zeros(0, object if c.endswith("_Text") else
                                   (float if c in ("t", "Membership_Percent") else np.int64))
                       for c in cols}
            else:
                tab = {c: np.concatenate([ch[c] for ch in chunks]) for c in cols}
            if name == "Events":
                order = np.argsort(tab["Event_ID"], kind="stable")
                tab = {c: v[order] for c, v in tab.items()}
                tab["Event_Timestamp"] = timestamps(tab.pop("t"), start_date)
                ev_obs = tab["Observation_Event_ID"]
            out[name] = tab
        inf = out["Influences"]
        miss = inf["Observation_Event_ID"] < 0
        inf["Observation_Event_ID"][miss] = ev_obs[inf["Event_ID"][miss] - 1]
        if extra:
            out.update(extra)
        return out


def _meta(rows, cols):
    """A metadata table as numpy columns: text as object, integers as int64, and integers with
    empty cells as float with NaN (written as NULL)."""
    out = {}
    for i, c in enumerate(cols):
        v = [r[i] for r in rows]
        if any(isinstance(x, str) for x in v):
            out[c] = np.array(["" if x is None else x for x in v], dtype=object)
        elif any(x is None for x in v):
            out[c] = np.array([np.nan if x is None else x for x in v], dtype=float)
        else:
            out[c] = np.array(v, dtype=np.int64)
    return out


def timestamps(t_years, start="2025-01-01"):
    """Years since the start -> numpy datetime64[s] (NaT where t is NaN)."""
    t = np.asarray(t_years, float)
    out = np.full(len(t), np.datetime64("NaT", "s"), dtype="datetime64[s]")
    ok = np.isfinite(t)
    secs = np.round(t[ok] * 365.25 * 86400).astype(np.int64)
    out[ok] = np.datetime64(start, "s") + secs.astype("timedelta64[s]")
    return out


# ----------------------------------------------------------------------------- DuckDB

VIEWS = {
    "V_Person_Event_History": """
        SELECT s.State_ID AS Person_ID, k.Person_Key,
               e.Event_ID, et.Event_Name, it.Influence_Name, oa.Observation_Action_Name,
               e.Event_Timestamp, e.Observation_Event_ID,
               oe.Event_Timestamp AS Recorded_Timestamp
        FROM Influences i
        JOIN States s ON s.State_ID = i.State_ID AND s.State_Type_ID = 2
        JOIN Events e ON e.Event_ID = i.Event_ID
        LEFT JOIN Events oe ON oe.Event_ID = e.Observation_Event_ID
        JOIN Event_Types et ON et.Event_Type_ID = e.Event_Type_ID
        JOIN Influence_Types it ON it.Influence_Type_ID = i.Influence_Type_ID
        JOIN Observation_Actions oa ON oa.Observation_Action_ID = i.Observation_Action_ID
        LEFT JOIN Select_Person_Keys k ON k.State_ID = s.State_ID
        ORDER BY s.State_ID, e.Event_Timestamp, e.Event_ID""",
    "V_Persons": """
        SELECT s.State_ID AS Person_ID, k.Person_Key, p.Person_Name, p.Person_Sex, p.DOB, p.DOD
        FROM States s
        LEFT JOIN Select_Person_Keys k ON k.State_ID = s.State_ID
        LEFT JOIN tmp_Persons p ON p.Person_ID = s.State_ID
        WHERE s.State_Type_ID = 2""",
}

BASE_TABLES = list(META) + list(DATA_COLUMNS)


def _write(con, tables):
    """Create a DuckDB table for each numpy table."""
    for name, tab in tables.items():
        cols = {}
        for c, v in tab.items():
            v = np.asarray(v)
            if v.dtype == object:
                v = np.array(["" if x is None else str(x) for x in v], dtype=str)
            if c.endswith("Event_ID") and c != "Event_ID" and np.issubdtype(v.dtype,
                                                                            np.integer):
                v = np.where(v < 0, np.nan, v.astype(float))      # NULL where unknown
            cols[c] = v
        con.register("_tmp", cols)
        sel = []
        for c, v in cols.items():
            if v.dtype.kind in "US":
                sel.append(f'CAST("{c}" AS VARCHAR) AS "{c}"')
            elif c.endswith("_ID") and v.dtype.kind == "f":      # an ID, NULL where unknown
                sel.append(f'CAST("{c}" AS BIGINT) AS "{c}"')
            elif v.dtype.kind == "M":
                sel.append(f'CAST("{c}" AS TIMESTAMP) AS "{c}"')
            else:
                sel.append(f'"{c}"')
        con.execute(f'CREATE OR REPLACE TABLE "{name}" AS SELECT {", ".join(sel)} FROM _tmp')
        con.unregister("_tmp")


def _seconds(t):
    """datetime64 values floored to the whole second (spec 2.4)."""
    us = np.asarray(t, "datetime64[us]").view(np.int64)
    return (us // 1_000_000).astype("datetime64[s]")


def default_ad(tables, period_years=0, ages="standard"):
    """AD_Time_Intervals and AD_Age_Groups rows for a database (spec 3): calendar periods of
    period_years (0 = one period) from the earliest Initiate event to the latest event."""
    ev = tables["Events"]
    t = _seconds(ev["Event_Timestamp"])
    ok = ~np.isnat(np.asarray(ev["Event_Timestamp"], "datetime64[us]"))
    init = ok & (np.asarray(ev["Event_Type_ID"]) == ET_INITIATE)
    if not init.any():
        raise ValueError("no Initiate event with a timestamp: the periods have no start")
    t0, t1 = t[init].min(), t[ok].max()
    return (spehr_sql.default_periods(t0, t1, int(period_years)),
            spehr_sql.ad_age_groups(ages))


def build_duckdb(con, tables, ad=None):
    """Write the tables into a DuckDB connection, add AD_ tables, run the analysis chain and
    create the views."""
    _write(con, tables)
    time_rows, age_rows = ad or default_ad(tables)
    spehr_sql.set_ad_tables(con, time_rows, age_rows)
    spehr_sql.run_chain(con)
    for name, sql in VIEWS.items():
        con.execute(f'CREATE OR REPLACE VIEW "{name}" AS {sql}')


# the retired types that one role shared, and the types of the woman's and the man's roles
SPLIT_BY_SEX = {8: (70, 71), 32: (72, 73), 41: (74, 75), 55: (76, 77)}
# metadata tables keyed by more than their first column
_META_KEYS = {"State_Attributes": 2, "Event_Attributes": 2, "Analysis_Influence_Types": 2}
# earlier versions of these metadata that upgrade() brings forward
OLDER_VERSIONS = ("SPEHS-2", "SPEHS-3", "SPEHS-4", "SPEHS-5")


def upgrade(con):
    """Bring an older SPEHR database (a SPEHR 2.0 example, one written by SPEHS before the
    metadata had a version, or one of OLDER_VERSIONS) up to these metadata, in place: add the
    missing metadata tables, columns and rows, bring the rows it has up to ours (their names
    must be ours: a row means what ours means), give each retired shared influence type its
    role's type by the person's sex (SPLIT_BY_SEX), and give the end of the record its own event
    type (END_OF_RECORD). A SPEHS-4 database gains the attribute "HIV infections" (17) of the
    Initiate event as rows of metadata only: nothing in it says whether it holds every HIV
    infection, so no such text is written and it is analysed as before. A SPEHS-5 database gains
    the influence type 80 and its concept the same way. Returns False if it is already current."""
    have = {r[0] for r in con.execute("SELECT table_name FROM information_schema.tables")
            .fetchall()}
    if "Metadata_Version" in have:
        v = con.execute("SELECT Metadata_Version FROM Metadata_Version").fetchone()[0]
        if v == METADATA_VERSION:
            return False
        if v not in OLDER_VERSIONS:
            raise ValueError(f"metadata version {v!r}: no upgrade to {METADATA_VERSION!r}")
    con.begin()                                      # all of it, or none
    try:
        _upgrade(con, have)
    except BaseException:
        con.rollback()
        raise
    con.commit()
    return True


def _upgrade(con, have):
    if "Metadata_Version" in have:
        con.execute("DELETE FROM Metadata_Version")
    if "Influence_Types" in have:
        ours = {r[0]: r[1] for r in INFLUENCE_TYPES}
        bad = [(i, n) for i, n in con.execute(
            "SELECT Influence_Type_ID, Influence_Name FROM Influence_Types").fetchall()
               if ours.get(i) != n]
        if bad:
            raise ValueError(f"influence types differ from these metadata: {bad[:5]}")
    for name, (rows, cols) in META.items():
        if name not in have:
            _write(con, {name: _meta(rows, cols)})
            continue
        _write(con, {"_ours": _meta(rows, cols)})
        key = cols[:_META_KEYS.get(name, 1)]
        on = " AND ".join(f't."{k}" = o."{k}"' for k in key)
        theirs = {r[1] for r in con.execute(f"PRAGMA table_info('{name}')").fetchall()}
        types = {r[1]: r[2] for r in con.execute("PRAGMA table_info('_ours')").fetchall()}
        for c in cols:
            if c not in theirs:
                con.execute(f'ALTER TABLE "{name}" ADD COLUMN "{c}" {types[c]}')
        names = [c for c in cols if c.endswith("_Name")]
        if names:                                    # a row it has must mean what ours means
            n = names[0]
            bad = con.execute(f'SELECT t."{n}", o."{n}" FROM "{name}" t JOIN _ours o ON {on} '
                              f'WHERE t."{n}" IS DISTINCT FROM o."{n}"').fetchall()
            if bad:
                raise ValueError(f"{name}: names differ from these metadata: {bad[:5]}")
        rest = [c for c in cols if c not in key]
        if rest:                                     # the rows it has, as ours
            sets = ", ".join(f'"{c}" = o."{c}"' for c in rest)
            con.execute(f'UPDATE "{name}" t SET {sets} FROM _ours o WHERE {on}')
        cs = ", ".join(f'"{c}"' for c in cols)
        con.execute(f'INSERT INTO "{name}" ({cs}) SELECT {cs} FROM _ours o '
                    f'WHERE NOT EXISTS (SELECT 1 FROM "{name}" t WHERE {on})')
        con.execute("DROP TABLE _ours")
    # before SPEHS-4 the end of the record was an Observation event named "End of record", its
    # influences "Observation, observes, person" (5); the name was its only mark, so it is read
    # here, once, to give the event its type (14) and its influences theirs (79)
    if {"Events", "Event_Texts", "Influences"} <= have:
        con.execute(f"""
            CREATE OR REPLACE TEMP TABLE _ends AS
            SELECT DISTINCT e.Event_ID FROM Event_Texts x
            JOIN Events e ON e.Event_ID = TRY_CAST(x.Event_ID AS BIGINT)
            WHERE e.Event_Type_ID = {ET_OBSERVATION}
              AND TRY_CAST(x.Attribute_Type_ID AS BIGINT) = {AT_NAME}
              AND x.Event_Text = 'End of record'""")
        # (an empty table read from a CSV file may have text columns: cast the IDs)
        for table in ("Events", "Event_Texts", "Event_Numbers"):
            if table in have:
                con.execute(f"UPDATE {table} SET Event_Type_ID = {ET_END} "
                            "WHERE TRY_CAST(Event_ID AS BIGINT) IN (SELECT Event_ID FROM _ends)")
        con.execute("UPDATE Influences SET Influence_Type_ID = 79 WHERE Influence_Type_ID = 5 "
                    "AND Event_ID IN (SELECT Event_ID FROM _ends)")
        con.execute("DROP TABLE _ends")
    for old, (female, male) in SPLIT_BY_SEX.items():
        con.execute(f"""
            UPDATE Influences SET Influence_Type_ID =
                CASE WHEN n.State_Number = 0 THEN {female} ELSE {male} END
            FROM State_Numbers n
            WHERE n.State_ID = Influences.State_ID AND n.State_Type_ID = {ST_PERSON}
              AND n.Attribute_Type_ID = {AT_SEX} AND n.State_Number IN (0, 1)
              AND Influences.Influence_Type_ID = {old}""")


ANALYSIS_TABLES = spehr_sql.RESULTS


def analyse(tables, ad=None):
    """Run the analysis chain on the tables in memory; returns the AD_ and A_ tables
    (ANALYSIS_TABLES) as numpy tables."""
    import duckdb

    con = duckdb.connect()
    try:
        build_duckdb(con, tables, ad)
        return {name: fetch_numpy(con, name) for name in ANALYSIS_TABLES}
    finally:
        con.close()


def fetch_numpy(con, table, order=None):
    sql = f'SELECT * FROM "{table}"' + (f" ORDER BY {order}" if order else "")
    raw = con.execute(sql).fetchnumpy()
    out = {}
    for c, v in raw.items():
        if isinstance(v, np.ma.MaskedArray):
            m = np.ma.getmaskarray(v)
            d = np.asarray(v.data)
            if d.dtype.kind == "M":
                d = d.copy()
                d[m] = np.array("NaT", dtype=d.dtype)
            elif d.dtype.kind == "f":
                d = np.where(m, np.nan, d)
            elif d.dtype.kind in "iu":
                d = np.where(m, None, d.astype(object)) if m.any() else d
            else:
                d = np.where(m, None, d.astype(object))
            v = d
        out[c] = np.asarray(v)
    return out


def to_duckdb(tables, path=None, ad=None):
    """Write the tables, the AD_ tables, the analysis chain's tmp_ and A_ tables, and the
    views to a DuckDB database file. Returns the file's bytes."""
    import duckdb

    tmpdir = None
    if path is None:
        tmpdir = tempfile.mkdtemp()
        path = os.path.join(tmpdir, "spehr.duckdb")
    if os.path.exists(path):
        os.remove(path)
    con = duckdb.connect(path)
    try:
        build_duckdb(con, {k: v for k, v in tables.items() if not k.startswith("AD_")
                           and k not in ANALYSIS_TABLES}, ad)
        con.close()
        with open(path, "rb") as f:
            data = f.read()
    finally:
        con.close()                 # also after a failure (closing twice is harmless)
        if tmpdir:
            # the whole folder: a failed build can leave DuckDB's .wal file beside the database
            shutil.rmtree(tmpdir, ignore_errors=True)
    return data


# ----------------------------------------------------------------------------- CSV and JSON

def _clean(v):
    if isinstance(v, (np.bool_, bool)):
        return bool(v)
    if isinstance(v, np.integer):
        return int(v)
    if isinstance(v, (np.floating, float)):
        v = float(v)
        return None if math.isnan(v) or math.isinf(v) else v
    if isinstance(v, np.str_):
        return str(v)
    return v


def _to_csv(table):
    cols, rows = table
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    for r in rows:
        w.writerow(["" if (c := _clean(v)) is None else c for v in r])
    return buf.getvalue()


def _as_records_table(tab):
    cols = list(tab.keys())
    data = []
    for c in cols:
        v = np.asarray(tab[c])
        if v.dtype.kind == "M":
            s = np.datetime_as_string(v.astype("datetime64[s]"), unit="s")
            v = np.where(np.isnat(v), None, np.char.replace(s, "T", " ").astype(object))
        elif c.endswith("Event_ID") and v.dtype.kind in "iu":
            v = np.where(v < 0, None, v.astype(object))
        elif c.endswith("_ID") and v.dtype.kind == "f":      # IDs with some missing (_meta)
            v = np.array([None if np.isnan(x) else int(x) for x in v], dtype=object)
        data.append(v)
    return cols, [list(r) for r in zip(*data)]


def table_rows(tab):
    """One table as (columns, rows) of plain Python values: timestamps as "YYYY-MM-DD hh:mm:ss",
    missing values None (for the app's other writers: CSV, Excel, fixed-width text, JSON)."""
    cols, rows = _as_records_table(tab)
    return cols, [[_clean(v) for v in r] for r in rows]


def to_csv_zip(tables):
    return zip_files({f"{k}.csv": _to_csv(_as_records_table(v))
                             for k, v in tables.items()})


def to_json(tables):
    """One JSON object: {table: {column: [values]}} (column-oriented, to keep it compact)."""
    out = {}
    for k, v in tables.items():
        cols, rows = _as_records_table(v)
        out[k] = {c: [_clean(r[j]) for r in rows] for j, c in enumerate(cols)}
    return json.dumps(out, separators=(",", ":"))


def table_csv(tab):
    """One table as CSV text."""
    return _to_csv(_as_records_table(tab))


def table_json(tab):
    """One table as a JSON array of row objects."""
    cols, rows = _as_records_table(tab)
    return json.dumps([{c: _clean(v) for c, v in zip(cols, r)} for r in rows],
                      separators=(",", ":"))


def zip_files(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


def _xml(v):
    return (str(v).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def to_graphml(tables, analysis):
    """The persons of a SPEHR database and the relations between them as GraphML, for Gephi or
    Cytoscape (docs/design/spehr-graph.md): `tables` the database (its metadata names the
    relations), `analysis` its analysis tables. Nodes are the persons in the graph extracts and
    in A_Observed_Intervals: key and sex from State_Numbers, name, DOB and DOD from
    A_Observed_Intervals where the person has an interval. Edges: each row of A_Relations,
    directed from the person to the other person and named by both influence types; each
    partnership of A_Partners once, undirected, named by both membership types."""
    n = tables["State_Numbers"]
    key, sex = {}, {}
    for s_, a, v, t in zip(np.asarray(n["State_ID"]).tolist(),
                           np.asarray(n["Attribute_Type_ID"]).tolist(),
                           np.asarray(n["State_Number"]).tolist(),
                           np.asarray(n["State_Type_ID"]).tolist()):
        if t != 2:   # persons only: households have keys of their own
            continue
        if a == AT_KEY:
            key[s_] = int(v)
        elif a == AT_SEX:
            sex[s_] = {0: "Female", 1: "Male"}.get(int(v), "?")
    iv = analysis["A_Observed_Intervals"]
    known = {}
    for pid, name, dob, dod in zip(iv["Person_ID"].tolist(), iv["Person_Name"], iv["DOB"],
                                   iv["DOD"]):
        known.setdefault(int(pid), (name, dob, dod))
    rel, par = analysis["A_Relations"], analysis["A_Partners"]
    ids = set(known)
    for c, t in (("Person_ID", rel), ("Other_Person_ID", rel), ("Person_ID", par),
                 ("Partner_ID", par)):
        ids.update(int(x) for x in t[c].tolist())
    it = tables["Influence_Types"]
    inf = dict(zip(it["Influence_Type_ID"].tolist(), it["Influence_Name"]))
    mt = tables.get("Membership_Types") or {}
    mem = dict(zip(np.asarray(mt.get("Membership_Type_ID", [])).tolist(),
                   mt.get("Membership_Name", [])))

    def when(t):
        s = str(t)
        return None if s in ("NaT", "None", "nan") else s[:19]

    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">']
    keys = [("label", "node", "label", "string"), ("key", "node", "person_key", "long"),
            ("name", "node", "name", "string"), ("sex", "node", "sex", "string"),
            ("dob", "node", "dob", "string"), ("dod", "node", "dod", "string"),
            ("kind", "edge", "kind", "string"), ("rel", "edge", "relation", "string"),
            ("event", "edge", "event_id", "long"), ("time", "edge", "time", "string"),
            ("union", "edge", "union_id", "long")]
    out += [f'  <key id="{i}" for="{f}" attr.name="{n}" attr.type="{t}"/>' for i, f, n, t in keys]
    out.append('  <graph id="spehr" edgedefault="directed">')

    def data(k, v):
        return "" if v is None else f'<data key="{k}">{_xml(v)}</data>'

    for pid in sorted(ids):
        name, dob, dod = known.get(pid, (None, None, None))
        k = key.get(pid)
        out.append(f'    <node id="p{pid}">' + data("label", pid if k is None else k)
                   + data("key", k) + data("name", name) + data("sex", sex.get(pid))
                   + data("dob", when(dob)) + data("dod", when(dod)) + "</node>")
    for e, t, a, ai, b, bi in zip(rel["Event_ID"].tolist(), rel["Event_Timestamp"],
                                  rel["Person_ID"].tolist(), rel["Influence_Type_ID"].tolist(),
                                  rel["Other_Person_ID"].tolist(),
                                  rel["Other_Influence_Type_ID"].tolist()):
        out.append(f'    <edge source="p{a}" target="p{b}">' + data("kind", "relation")
                   + data("rel", f"{inf.get(ai, ai)} / {inf.get(bi, bi)}") + data("event", e)
                   + data("time", when(t)) + "</edge>")
    for u, a, at, b, bt in zip(par["Union_ID"].tolist(), par["Person_ID"].tolist(),
                               par["Membership_Type_ID"].tolist(), par["Partner_ID"].tolist(),
                               par["Partner_Membership_Type_ID"].tolist()):
        if a < b:
            out.append(f'    <edge source="p{a}" target="p{b}" directed="false">'
                       + data("kind", "partner")
                       + data("rel", f"{mem.get(at, at)} / {mem.get(bt, bt)}")
                       + data("union", u) + "</edge>")
    out += ["  </graph>", "</graphml>"]
    return "\n".join(out) + "\n"


def counts(tables):
    return {k: len(next(iter(v.values()))) if v else 0 for k, v in tables.items()}


__all__ = ["Builder", "to_duckdb", "to_json", "to_csv_zip", "timestamps", "analyse"]
