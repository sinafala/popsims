"""The Projection tab's stochastic simulator in SPEHR (Rust `spehr::twin`; Sam, 2026-12-05;
docs/design/observed-episodes.md, section 2).

For runs with migration in, out and none, in 1- and 5-year steps:

- the truth database is the run: one observed interval per person, from their entry (the start,
  their birth, their arrival) to their exit (death, departure) or the end of the record, typed
  accordingly;
- the observed database is the fieldwork: one interval per registered person, from the
  fieldwork's first observed day to its last, typed by what the HDSS recorded (a birth
  registered, a recorded death or departure, an arrival before enrollment);
- the Rust analyses equal the SQL's on both (as test_spehr_analysis does for the SPEHS tab).
"""

import numpy as np
import pytest

from popsims import observation as O
from popsims import spehs_spehr as RS
from params import svd_params
from popsims.rust import demog, spehs_rs
from spehs import study
from test_spehr_analysis import check

BORN, DIED, EMIGRATED, IMMIGRATED = demog.BORN, demog.DIED, demog.EMIGRATED, demog.IMMIGRATED
INITIAL = demog.INITIAL


def params(n=5, level=0.0, tfr=3.5):
    p = svd_params(n, tfr, 0.0, 0.0, 0.0, 0.0, 0.0, 1.05)
    p["nu"] = demog.migration_schedule(level, 23.0, 0.3, 0.8, n)
    return p


# (step, migration level, size, years, seed, fieldwork, start date)
RUNS = {
    "5y-out": (5, -10.0, 1200, 30, 5, dict(found=(0.85, 0.95)), "2025-01-01"),
    "5y-in": (5, 8.0, 1200, 30, 6, dict(rounds_per_year=1, round_months=6.0,
                                         found=(0.6, 0.8)), "1999-12-31"),
    "1y-none": (1, 0.0, 800, 20, 7, dict(rounds_per_year=4, round_months=1.0,
                                          found=(0.95, 1.0)), "2000-02-29"),
    "1y-out-sparse": (1, -15.0, 800, 25, 8, dict(rounds_per_year=1, round_months=12.0,
                                                  found=(0.3, 0.5)), "1970-01-01"),
}

_cache = {}


def twin(name):
    if name not in _cache:
        n, level, size, years, seed, fw, start = RUNS[name]
        p = params(n, level)
        K0 = demog.initial_population(p, size, "stable")
        res = demog.run_replicates(p, K0, years // n, 1, seed, keep=(0,))
        micro = res["micro"][0]
        H = O.horizon_years(res["counts"][0], n)
        r_o = O.fieldwork_seed(seed, 0)
        t = O.event_times(micro)
        ob = O.observe(t, micro, H, r_o, **fw)
        T = O.spehr_truth(t, micro, H, start)
        Ob = O.spehr_observed(t, micro, ob, H, start)
        _cache[name] = (micro, t, ob, H, start, T, Ob)
    return _cache[name]


def stamps(years, start):
    return np.asarray(spehs_rs.spehr.timestamps(np.asarray(years, float), start))


@pytest.mark.parametrize("name", list(RUNS))
def test_truth_is_the_run(name):
    micro, t, ob, H, start, T, _ = twin(name)
    A = RS.analyse(T, 0, "five")
    iv = A["A_Observed_Intervals"]
    N = len(micro["sex"])
    assert len(iv["Person_ID"]) == N                       # one interval per person
    key = np.asarray(iv["Person_Key"], np.int64)
    assert np.array_equal(np.sort(key), np.arange(N))
    o = np.argsort(key)
    entry, ext = micro["entry"], micro["exit"]
    gone = np.isfinite(t["exit"]) & (ext != demog.ALIVE)
    start_t = np.where(entry == INITIAL, 0.0, np.where(entry == BORN, t["birth"], t["entry"]))
    stop_t = np.where(gone, t["exit"], H)
    assert np.array_equal(np.asarray(iv["Start"])[o], stamps(start_t, start))
    assert np.array_equal(np.asarray(iv["Stop"])[o], stamps(stop_t, start))
    want_start = np.where(entry == INITIAL, "enrollment",
                          np.where(entry == BORN, "birth", "in-migration"))
    want_stop = np.where(gone & (ext == DIED), "death",
                         np.where(gone & (ext == EMIGRATED), "out-migration", "end of record"))
    assert np.array_equal(np.asarray(iv["Start_Type"])[o], want_start)
    assert np.array_equal(np.asarray(iv["Stop_Type"])[o], want_stop)
    # the mother of a baby born in the area
    mom = np.asarray(iv["Mother_ID"], float)[o]
    born = entry == BORN
    assert np.all(np.isfinite(mom[born])) and np.all(np.isnan(mom[~born]))
    pid = np.asarray(iv["Person_ID"])[o]
    assert np.array_equal(mom[born], pid[micro["mother"][born]])


@pytest.mark.parametrize("name", list(RUNS))
def test_observed_is_the_fieldwork(name):
    micro, t, ob, H, start, _, Ob = twin(name)
    A = RS.analyse(Ob, 0, "five")
    iv = A["A_Observed_Intervals"]
    reg = np.flatnonzero(ob["registered"])
    assert len(iv["Person_ID"]) == len(reg)                # one interval per registered person
    key = np.asarray(iv["Person_Key"], np.int64)
    o = np.argsort(key)
    assert np.array_equal(key[o], reg)
    D = O.DAYS
    assert np.array_equal(np.asarray(iv["Start"])[o], stamps(ob["obs_start"][reg] / D, start))
    assert np.array_equal(np.asarray(iv["Stop"])[o], stamps(ob["obs_end"][reg] / D, start))
    fb, dk, mk = ob["from_birth"][reg], ob["death_known"][reg], ob["move_known"][reg]
    imm = micro["entry"][reg] == IMMIGRATED
    want_start = np.where(fb, "birth", np.where(imm, "first observation after in-migration",
                                                "first observation"))
    want_stop = np.where(dk, "death", np.where(mk, "out-migration", "last observation"))
    assert np.array_equal(np.asarray(iv["Start_Type"])[o], want_start)
    assert np.array_equal(np.asarray(iv["Stop_Type"])[o], want_stop)
    assert len(A["A_Dropped_Influences"]["Event_ID"]) == 0


@pytest.mark.parametrize("name", list(RUNS))
@pytest.mark.parametrize("opt", [(0, "five"), (5, "standard"), (1, "single")])
def test_rust_matches_sql_on_the_twin(name, opt):
    *_, T, Ob = twin(name)
    periods, ages = opt
    for db, tabs in (("truth", T), ("observed", Ob)):
        check(RS.analyse(tabs, periods, ages), study.analyse(tabs, periods, ages),
              f"twin {name}/{db} periods={periods} ages={ages}")
