"""The SPEHS tab's SPEHR tables in Rust (`spehs_rs.spehr`, engines/rust/crates/spehr). They
were ported from `spehs/output.py` (`build_truth`, `build_observed`, `rounds_table`) with the
table definitions and builder of `spehs/spehr.py`, and are now **the reference** (Sam,
2026-12-03): the observed database fixes the Python's oddities, so it no longer matches it
(the truth database does but for fix 12). The fixes (details in the crate's docs):

6. "visit missed the household" (influence 17) only after the household's first successful
   visit;
7. no one observed gives valid, empty tables, not an error;
8. influence 45 ("Separation, stops, household") is never written: no household empties at a
   separation (its metadata row stays);
9. "Move kind" is what the HDSS knows: a returner it never saw before is a first arrival to it
   (intended, documented);
10. a period observed once (no birth, death or departure recorded) gets a Stop as well as a
    Start at that visit, so no observation is left open (likewise a residence observed once);
    the SQL's observed intervals are unchanged;
11. a household's observation starts at the first visit that found it and stops at the last;
12. the complete history holds every marriage of every person in the record, also one that
    ended before the record began (Sam, 2026-12-07): a union state with its wedding and its
    end before the record, so that a person widowed or separated before it is formerly
    married from the first day. The observed database does not: an HDSS cannot know of them.

(1-5 are the household HDSS's, `spehs_hdss`.) These tables feed the analyses.

`record(sim)` takes the arrays the tables read from any simulation object (the Python engine's
`Population` or the Rust adapter's `RustPopulation`): the household HDSS's (`spehs_hdss.record`,
so the record serves both) and the rest. The functions take the Python's arguments and give
its tables (names, columns and dtypes):

    T, states = spehs_spehr.build_truth(pop, "2025-01-01")          # was output.build_truth
    O, states = spehs_spehr.build_observed(pop, ob, "2025-01-01")   # was output.build_observed
    rounds = spehs_spehr.rounds_table(ob)                           # was output.rounds_table

`ob` is the household HDSS's result, `spehs_hdss.observe(...)` (the dict of
`spehs.hdss.observe(...)` is read too). Pass `rec=record(sim)` to reuse the arrays across calls.

The SPEHR analyses run in Rust (`spehr::analysis`, the reference; docs/spec/spehr-analysis.md);
the SQL (`spehr.analyse`, run by DuckDB) keeps an equivalent, equal by test
(tests/test_spehr_analysis.py). `analyse` takes the arguments of `study.analyse` and returns its
tables (19 `A_` tables and the two `AD_` ones), among them the graph extracts (A_Relations, A_Kin, A_Partners,
A_Partner_Networks; docs/design/spehr-graph.md) and the structure (A_Time_Sex_Age_Population,
A_Time_Household_Sizes, A_Time_Age_Mothers; docs/design/structure.md):

    A = spehs_spehr.analyse(T, periods=5, ages="five")              # as study.analyse
"""

import itertools

import numpy as np

from popsims.rust import spehs_rs

_rs = spehs_rs.spehr

# Integer columns the Python builds from numpy index arrays, so of numpy's index type `intp`:
# int64 natively, int32 in the browser (Pyodide is 32-bit). The Rust gives int64.
_INTP_ROUNDS = ("round", "households_visited", "households_found", "people_observed",
                "tests_offered", "tests_done")
_INTP_A_ROUNDS = ("Round", "Households_Visited", "Households_Found", "People_Observed",
                  "Tests_Offered", "Tests_Done")


def _intp(tab, cols):
    for c in cols:
        tab[c] = tab[c].astype(np.intp, copy=False)
    return tab


def _tables(tabs):
    _intp(tabs["State_Numbers"], ("State_Number",))
    if "A_Rounds" in tabs:
        _intp(tabs["A_Rounds"], _INTP_A_ROUNDS)
    return tabs


def _rows(x, width):
    """A list of `width`-tuples as an int64 array (k, width); faster than np.array on tuples."""
    flat = itertools.chain.from_iterable(x)
    return np.fromiter(flat, np.int64, count=len(x) * width).reshape(-1, width)


def _log(sim):
    """The event log as int64 arrays (`ev_time` float64): a Rust run's own
    (`RustPopulation.log_arrays`, read-only: no lists are made), or else made from the Python
    engine's lists; the same arrays either way."""
    log = getattr(sim, "log_arrays", None)
    if log is not None:
        return log
    return dict(ev_type=np.asarray(sim.ev_type, np.int64),
                ev_time=np.asarray(sim.ev_time, float),
                moves=_rows(sim.moves, 4), roles=_rows(sim.roles, 3),
                uevents=_rows(sim.uevents, 3), ev_cause=_rows(sim.ev_cause.items(), 2),
                ev_pregnancy=_rows(sim.ev_pregnancy, 3))


def _earlier(sim):
    """`sim.earlier` (a Rust run's: the marriages that ended before the record began of which
    one partner died before the run, `spehs_rust`), or none: the Python engine keeps no such
    marriages."""
    e = getattr(sim, "earlier", None)
    if e is None:
        return dict(person=np.zeros(0, np.intp), partner_id=np.zeros(0, np.int64),
                    start=np.zeros(0), end=np.zeros(0), end_type=np.zeros(0, np.int8))
    return e


def _lost_mothers(sim):
    """`sim.lost_mothers` (a Rust run's: the mothers who died before the record began), or
    none, as `_earlier`."""
    m = getattr(sim, "lost_mothers", None)
    if m is None:
        return dict(child=np.zeros(0, np.intp), mother=np.zeros(0, np.intp),
                    mother_id=np.zeros(0, np.int64), died=np.zeros(0))
    return m


def record(sim):
    """The arrays the SPEHR tables read from `sim`: those of `spehs_hdss.record(sim)` (with
    roles; the same keys, so the record serves both) and people's sex drive, circumcision,
    father and entry; households' end events; the unions; the union, cause-of-death and
    pregnancy logs; the rest of the record's start; and the earlier marriages that are not
    unions of `U` (`e_...`, from `sim.earlier`) and the mothers who died before the record
    (`m_...`, from `sim.lost_mothers`), which the complete history alone reads. The logs as
    `_log` gives them."""
    P, H, U, r0 = sim.P, sim.H, sim.U, sim.rec0
    log = _log(sim)
    e, m = _earlier(sim), _lost_mothers(sim)
    return dict(
        horizon=float(sim.horizon),
        mother=P.view("mother"), dob=P.view("dob"), sex=P.view("sex"), hiv=P.view("hiv"),
        doi=P.view("doi"), cause=P.view("cause"),
        h_pos=H.view("pos"), h_start=H.view("start"), h_end=H.view("end"),
        h_start_ev=H.view("start_ev"),
        persons0=r0["persons"], hh0=r0["hh"], status0=r0["status"],
        households0=r0["households"],
        ev_type=log["ev_type"], ev_time=log["ev_time"], moves=log["moves"], roles=log["roles"],
        sex_drive=P.view("sex_drive"), circ=P.view("circ"), father=P.view("father"),
        entry=P.view("entry"), h_end_ev=H.view("end_ev"),
        u_female=U.view("female"), u_male=U.view("male"), u_type=U.view("type"),
        u_start=U.view("start"), u_end=U.view("end"), u_end_type=U.view("end_type"),
        u_start_ev=U.view("start_ev"), pregnancies=int(sim.G.n),
        uevents=log["uevents"], ev_cause=log["ev_cause"], ev_pregnancy=log["ev_pregnancy"],
        n_persons0=int(r0["n_persons"]), unions0=r0["unions"],
        pregnancies0=r0["pregnancies"], hiv0=r0["hiv"],
        e_person=e["person"], e_partner_id=e["partner_id"], e_start=e["start"],
        e_end=e["end"], e_end_type=e["end_type"],
        m_child=m["child"], m_mother=m["mother"], m_mother_id=m["mother_id"], m_died=m["died"],
    )


def build_truth(sim, start_date="2025-01-01", rec=None):
    """The complete history (was `output.build_truth`): (tables, dict of person_state,
    household_state, union_state)."""
    tabs, states = _rs.build_truth(rec if rec is not None else record(sim), str(start_date))
    return _tables(tabs), states


def build_observed(sim, ob, start_date="2025-01-01", rec=None):
    """What the HDSS recorded (was `output.build_observed`): (tables with A_Rounds, dict of
    the state IDs)."""
    tabs, states = _rs.build_observed(rec if rec is not None else record(sim), ob,
                                      str(start_date))
    return _tables(tabs), states


def rounds_table(ob):
    """Per round: found rate, households, people, tests (was `output.rounds_table`)."""
    return _intp(_rs.rounds_table(ob), _INTP_ROUNDS)


def timestamps(t_years, start="2025-01-01"):
    """Years since the start as numpy datetime64[s], rounded half to even (NaT where t is not
    finite), as `spehr.timestamps`."""
    return _rs.timestamps(np.asarray(t_years, float), str(start))


def _ad_columns(ad):
    """The parameter rows of `study.ad` / `spehr.default_ad` ((time rows, age rows)) as the
    dict of column dicts the Rust reads."""
    times, ages = ad
    t = list(zip(*times)) if times else [[], [], [], []]
    a = list(zip(*ages)) if ages else [[], [], [], [], [], []]
    return {
        "AD_Time_Intervals": {
            "ID": np.asarray(t[0], np.int64), "Time_Interval": np.asarray(t[1], object),
            "Start_Date": np.asarray(t[2], "datetime64[us]"),
            "Stop_Date": np.asarray(t[3], "datetime64[us]")},
        "AD_Age_Groups": {
            "ID": np.asarray(a[0], np.int64), "Age_Group": np.asarray(a[1], object),
            "Start_Age": np.asarray(a[2], float), "Start_Age_Unit": np.asarray(a[3], object),
            "Stop_Age": np.asarray(a[4], float), "Stop_Age_Unit": np.asarray(a[5], object)},
    }


def analyse(tables, periods=0, ages="standard", ad=None):
    """The SPEHR analyses in Rust, in place of `study.analyse(tables, periods, ages)`: its
    tables, with the SQL's columns and dtypes. `ages`: "standard", "five" or "single" (the SQL's
    driver reads any other name as "standard"; this raises). `ad`, if given, replaces the
    default parameters: the (time rows, age rows) of `study.ad`, or a dict holding
    `AD_Time_Intervals` and `AD_Age_Groups` as returned here."""
    if ad is not None and not isinstance(ad, dict):
        ad = _ad_columns(ad)
    return _rs.analyse(tables, int(periods), str(ages), ad)
