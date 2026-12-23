"""The adapter's record computed in Rust (`spehs_rs.spehs.Run.population()`, the `population`
crate) against the numpy it was ported from (tests/reference/spehs_rust_build.py), on the same
runs: every array and list `spehs_rust.RustPopulation` exposes is identical, value for value
(NaN where NaN, the sign of zero included), with the same dtypes and Python types.

The runs: explicit edge cases (no events at all, burn-in only, one year, 30 years, scale 4, no
HIV, v0.0's phantom conceptions, A2, high mortality), then a seeded random sample of the tab's
options (model v0.3, v0.1 or v0.0, scale 1-4, years 0-30, burn-in 0-3, seed prevalence 0 or 0.1,
migration, random incidence, background mortality). v0.2 is left out: its parameters are not in
the app's engine data. `SPEHS_ADAPTER_RUNS=n` sets the sample's size (default 16)."""

import os
import types

import numpy as np
import pytest

from popsims import spehs_rust as SR
import spehs_rust_build as REF          # tests/reference
from popsims.rust import demog

OUT, INR = demog.migration_rates(20, 16, 23, 0.3, 1.0, 5)
MIG = (5, OUT, INR)
HIGH_MX = (5, np.full((2, 21), 0.04))

EDGES = {
    "no-events": dict(model="v0.3", years=0, seed=1),
    "burnin-only": dict(model="v0.3", years=0, burnin=1, seed=2),
    "burnin-only-v0.1-seeded": dict(model="v0.1", years=0, burnin=2, seed=3,
                                    seed_prevalence=0.1),
    "one-year": dict(model="v0.1", years=1, seed=4),
    "one-year-migration-seeded": dict(model="v0.3", years=1, seed=5, seed_prevalence=0.1,
                                      migration=MIG),
    # seed 22: from the v0.3 starting population an affair that becomes a marriage (A2) is
    # rare, 0 to 3 in a run of 30 years; this run has 3 (seed 7, used until 2026-12-07, has 1)
    "30-years-v0.3": dict(model="v0.3", years=30, seed=22, seed_prevalence=0.1, migration=MIG),
    "30-years-v0.1": dict(model="v0.1", years=30, seed=7),
    "scale-4": dict(model="v0.3", years=15, burnin=3, scale=4, seed=8, seed_prevalence=0.1,
                    migration=MIG),
    "scale-3-v0.1-no-random": dict(model="v0.1", years=20, scale=3, seed=9,
                                   random_incidence=False),
    "no-hiv": dict(model="v0.3", years=10, seed=10, random_incidence=False),
    "v0.0": dict(model="v0.0", years=10, burnin=1, seed=11, seed_prevalence=0.1),
    "high-mortality": dict(model="v0.3", years=10, seed=13, background=HIGH_MX,
                           seed_prevalence=0.1),
}


def random_cases(n, seed=2026):
    rng = np.random.default_rng(seed)
    out = {}
    for i in range(n):
        kw = dict(model=str(rng.choice(["v0.3", "v0.1", "v0.3", "v0.1", "v0.0"])),
                  years=int(rng.integers(0, 31)), burnin=int(rng.choice([0, 0, 1, 2, 3])),
                  scale=int(rng.choice([1, 1, 1, 2, 2, 3, 4])),
                  seed=int(rng.integers(1, 10**6)),
                  seed_prevalence=float(rng.choice([0.0, 0.1])),
                  random_incidence=bool(rng.random() < 0.8))
        if rng.random() < 0.5:
            kw["migration"] = MIG
        if rng.random() < 0.2:
            kw["background"] = (5, np.full((2, 21), float(rng.uniform(0.005, 0.05))))
        out[f"random-{i}"] = kw
    return out


CASES = {**EDGES, **random_cases(int(os.environ.get("SPEHS_ADAPTER_RUNS", "16")))}


def differs(a, b):
    """Why two arrays differ (None if identical): shape, NaNs, values or signs of zero."""
    a, b = np.asarray(a), np.asarray(b)
    if a.shape != b.shape:
        return f"shapes {a.shape} and {b.shape}"
    if a.dtype.kind == "f" or b.dtype.kind == "f":
        a, b = a.astype(float), b.astype(float)
        na, nb = np.isnan(a), np.isnan(b)
        if not np.array_equal(na, nb):
            return f"NaN at {np.flatnonzero(na != nb)[:5]}"
        a, b = a[~na], b[~na]
        if not np.array_equal(np.signbit(a), np.signbit(b)):
            return "signs"
    bad = np.flatnonzero(a.ravel() != b.ravel())
    if len(bad):
        return f"{len(bad)} values, first at {bad[:5]}: {a.ravel()[bad[:3]]} vs {b.ravel()[bad[:3]]}"
    return None


def compare(pop, ref):
    """Every array and list of `pop` (the Rust build) against `ref` (the reference's): a list of
    differences, and the number of arrays compared."""
    out, n = [], 0
    for t in ("P", "U", "H", "G"):
        a, b = getattr(pop, t), getattr(ref, t)
        assert [f for f, _ in a._fields] == [f for f, _ in b._fields]
        if a.n != b.n:
            out.append(f"{t}.n: {a.n} and {b.n}")
            continue
        for name, _ in a._fields:
            x, y = getattr(a, name), getattr(b, name)
            n += 1
            if x.dtype != y.dtype:
                out.append(f"{t}.{name}: dtypes {x.dtype} and {y.dtype}")
            why = differs(x, y)
            if why:
                out.append(f"{t}.{name}: {why}")
    for k, width in (("ev_type", 0), ("ev_time", 0), ("roles", 3), ("uevents", 3),
                     ("moves", 4), ("ev_pregnancy", 3)):
        x, y = getattr(pop, k), getattr(ref, k)
        n += 1
        if type(x) is not list or x != y:
            out.append(f"{k}: {len(x)} and {len(y)} items, or not a list")
            continue
        flat = [v for r in x for v in r] if width else x
        want = float if k == "ev_time" else int
        if width and any(type(r) is not tuple or len(r) != width for r in x):
            out.append(f"{k}: not {width}-tuples")
        if any(type(v) is not want for v in flat):
            out.append(f"{k}: not all {want.__name__}")
        why = differs(np.array(x, float if k == "ev_time" else np.int64),
                      np.array(y, float if k == "ev_time" else np.int64))
        if why:
            out.append(f"{k}: {why}")
    for k in ("ev_cause", "omitted"):
        x, y = getattr(pop, k), getattr(ref, k)
        n += 1
        if type(x) is not dict or list(x.items()) != list(y.items()) or \
                any(type(v) is not int for kv in x.items() for v in kv if not isinstance(v, str)):
            out.append(f"{k}: differ")
    n += 1
    if type(pop.unmatched_pregnancy_ends) is not int or \
            pop.unmatched_pregnancy_ends != ref.unmatched_pregnancy_ends:
        out.append("unmatched_pregnancy_ends")
    for k in ("life_id", "union_id"):
        x, y = getattr(pop, k), getattr(ref, k)
        n += 1
        if x.dtype != y.dtype or differs(x, y):
            out.append(f"{k}: {x.dtype} {y.dtype} {differs(x, y)}")
    assert list(pop.rec0) == list(ref.rec0)
    for k, y in ref.rec0.items():
        x = pop.rec0[k]
        n += 1
        if k == "n_persons":
            if type(x) is not int or x != y:
                out.append(f"rec0.n_persons: {x} and {y}")
        elif x.dtype != y.dtype or differs(x, y):
            out.append(f"rec0.{k}: {x.dtype} {y.dtype} {differs(x, y)}")
    assert list(pop.earlier) == list(ref.earlier)
    for k, y in ref.earlier.items():
        x = pop.earlier[k]
        n += 1
        if x.dtype != y.dtype or differs(x, y):
            out.append(f"earlier.{k}: {x.dtype} {y.dtype} {differs(x, y)}")
    assert list(pop.lost_mothers) == list(ref.lost_mothers)
    for k, y in ref.lost_mothers.items():
        x = pop.lost_mothers[k]
        n += 1
        if x.dtype != y.dtype or differs(x, y):
            out.append(f"lost_mothers.{k}: {x.dtype} {y.dtype} {differs(x, y)}")
    n += 1
    if len(pop.series) != len(ref.series) or any(
            list(s) != list(r) or differs([s[c] for c in s], [r[c] for c in r])
            for s, r in zip(pop.series, ref.series)):
        out.append("series")
    for k in ("horizon", "t", "record_start", "t0"):
        n += 1
        if getattr(pop, k) != getattr(ref, k) or type(getattr(pop, k)) is not type(getattr(ref, k)):
            out.append(k)
    return out, n


def reference(pop):
    ref = types.SimpleNamespace()
    REF._build(ref, pop.run)
    return ref


@pytest.mark.parametrize("name", list(CASES))
def test_the_rust_build_equals_the_reference(name):
    pop = SR.simulate(**CASES[name])
    diffs, n = compare(pop, reference(pop))
    assert n == 81          # P 24, U 10, H 7, G 7; 6 lists, 2 dicts, 1 count, 2 IDs, rec0 8,
    #                         earlier 5, lost mothers 4, series, horizon, t, record_start, t0
    assert not diffs, diffs


def test_the_cases_cover_what_they_should():
    """The edge cases have what they are there for (so a change in the engine that removed it
    would show)."""
    pops = {k: SR.simulate(**EDGES[k]) for k in ("no-events", "burnin-only", "v0.0",
                                                 "30-years-v0.3", "scale-4")}
    assert len(pops["no-events"].run.tables()["events"]["id"]) == 0
    assert len(pops["burnin-only"].ev_type) == 1 and \
        len(pops["burnin-only"].run.tables()["events"]["id"]) > 0
    om = pops["v0.0"].omitted
    assert om["conceptions after death"] > 0 and om["transmissions to the infected"] > 0
    p = pops["30-years-v0.3"]
    assert ((p.U.end_type == SR.BECAME_MARRIAGE) & (p.U.end_ev >= 0)).sum() > 0   # A2
    assert ((p.P.doi == p.P.dob) & (p.P.entry == SR.BORN)).sum() > 0  # infected at birth
    assert (np.asarray(p.ev_type) == SR.EV_IN).sum() > 0             # migration
    assert pops["scale-4"].P.n > 15000
    # earlier marriages (a partner dead before the run): separations and both widowhoods, and
    # with a burn-in still all before the run
    e = pops["scale-4"].earlier
    assert set(e["end_type"].tolist()) == {SR.SEPARATED, SR.FEMALE_DIED, SR.MALE_DIED}
    assert len(e["person"]) > 500 and (e["start"] <= e["end"]).all() and (e["end"] < -3).all()
    sex = pops["scale-4"].P.sex[e["person"]]
    assert (sex[e["end_type"] == SR.FEMALE_DIED] == SR.MALE).all()       # the survivor is kept
    assert (sex[e["end_type"] == SR.MALE_DIED] == SR.FEMALE).all()
    # mothers who died before the record: before the run, and in the burn-in
    m = pops["scale-4"].lost_mothers
    assert (m["mother"] < 0).sum() > 100 and (m["mother"] >= 0).sum() > 0
    assert (m["died"] < 0).all()


def test_each_call_builds_afresh():
    """`Run.population()` returns new objects each call (callers may change them)."""
    pop = SR.simulate("v0.1", years=1, seed=1)
    a, b = pop.run.population(), pop.run.population()
    assert np.array_equal(a["roles"], b["roles"]) and a["roles"] is not b["roles"]
