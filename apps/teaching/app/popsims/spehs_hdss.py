"""The SPEHS tab's household HDSS in Rust (`spehs_rs.hdss`, engines/rust/crates/hdss/src/
households.rs). It was ported from `spehs/hdss.py` and the parts of `spehs/history.py` it uses,
and is now **the reference** (Sam, 2026-12-03): it fixes the Python's oddities, so it no longer
matches it. The fixes (details in the module's docs):

1. the babies-from-birth fixed point runs until nothing changes (the Python stopped at 6
   passes);
2. times are compared exactly, by (person or household, time), not by double keys;
3. the serosurvey and verbal autopsy draw only the uniforms they use;
4. true rates count births per baby, as the observed rates do;
5. among residences ending at the same instant, the household a period ends in is the
   earliest.

`record(sim)` takes the arrays the HDSS reads from any simulation object (the Python engine's
`Population` or the Rust adapter's `RustPopulation`); the other functions take the Python's
arguments and give dicts with its keys:

    ob = spehs_hdss.observe(pop, seed=1)                 # was hdss.observe(pop, rng)
    rates = spehs_hdss.observed_rates(pop, ob, 5, 21)    # was hdss.observed_rates
    truth = spehs_hdss.true_rates(pop, 5, 21)            # was history.true_rates
    rounds = spehs_hdss.rounds_summary(pop, ob)          # was hdss.rounds_summary

The uniforms come from `seed` (the Rust generator) or are given (`uniforms`, consumed in the
order the module's docs give). Pass `rec=record(sim)` to reuse the arrays across calls.
"""

from dataclasses import asdict

import numpy as np

from popsims.rust import hdss as _rs
from spehs import hdss as _py


# The fieldwork's own stream: a run's seed XOR "HDSSHOUS", so its draws differ from the engine's
# (which uses the seed itself, and XORs of it for the add-on and seed prevalence).
STREAM = 0x4844_5353_484F_5553


def _intp(x):
    """Integer arrays as numpy's index type, `intp` (as the Python HDSS gives them): int64
    natively, but int32 in the browser (Pyodide is 32-bit), where numpy will not cast int64 to
    it for indexing or `bincount`. Recurses into dicts; other values are returned as they are."""
    if isinstance(x, dict):
        return {k: _intp(v) for k, v in x.items()}
    if isinstance(x, np.ndarray) and x.dtype == np.int64:
        return x.astype(np.intp, copy=False)
    return x


def stream_seed(run_seed):
    """The fieldwork's seed for a run with seed `run_seed`."""
    return int(run_seed) ^ STREAM


def record(sim, roles=True):
    """The arrays the household HDSS reads from `sim`. The HDSS and the rates read no roles;
    `roles=True` adds them, so the record also serves `spehs_spehr` (whose `record` has its
    own). The event log is a Rust run's own arrays (`RustPopulation.log_arrays`, read-only:
    no lists are made) or else made from the Python engine's lists; the same int64 (and
    float64) arrays either way."""
    P, H, r0 = sim.P, sim.H, sim.rec0
    log = getattr(sim, "log_arrays", None)
    d = dict(
        horizon=float(sim.horizon),
        mother=P.view("mother"), dob=P.view("dob"), sex=P.view("sex"), hiv=P.view("hiv"),
        doi=P.view("doi"), cause=P.view("cause"),
        h_pos=H.view("pos"), h_start=H.view("start"), h_end=H.view("end"),
        h_start_ev=H.view("start_ev"),
        persons0=r0["persons"], hh0=r0["hh"], status0=r0["status"],
        households0=r0["households"],
    )
    if log is not None:
        d.update(ev_type=log["ev_type"], ev_time=log["ev_time"], moves=log["moves"])
        if roles:
            d["roles"] = log["roles"]
        return d
    d.update(ev_type=np.asarray(sim.ev_type, np.int64), ev_time=np.asarray(sim.ev_time, float),
             moves=np.array(sim.moves, np.int64).reshape(-1, 4))
    if roles:
        d["roles"] = np.array(sim.roles, np.int64).reshape(-1, 3)
    return d


def observe(sim, rounds_per_year=2, round_months=3.0, found=(0.90, 0.98), sero=None, va=None,
            seed=None, uniforms=None, rec=None):
    """The fieldwork over `sim`'s record (the arguments of `hdss.observe(sim, rng, ...)`), the
    uniforms from `seed` or `uniforms`. The keys of `hdss.observe`'s dict, plus `draws`
    (uniforms used) and `passes` (of the babies-from-birth fixed point)."""
    sero = sero or _py.Serosurvey()
    va = va or _py.VerbalAutopsy()
    if uniforms is not None:
        uniforms = np.asarray(uniforms, float)
    ob = _rs.observe_households(rec if rec is not None else record(sim, roles=False),
                                float(rounds_per_year), float(round_months),
                                tuple(float(f) for f in found), asdict(sero), asdict(va),
                                seed=None if seed is None else int(seed), uniforms=uniforms)
    ob = _intp(ob)
    ob["sero"], ob["va_settings"] = sero, va
    return ob


def observed_rates(sim, ob, n, G, rec=None):
    """Rates from the observed periods: recorded deaths, births of babies observed from birth
    (was `hdss.observed_rates`)."""
    return _intp(_rs.observed_rates_households(
        rec if rec is not None else record(sim, roles=False), ob, float(n), int(G)))


def true_rates(sim, n, G, rec=None):
    """Rates from the complete record: time in the area, deaths there, births there counted
    per baby (was `history.true_rates`, which counted mothers' roles)."""
    return _intp(_rs.true_rates_households(rec if rec is not None else record(sim), float(n),
                                           int(G)))


def rounds_summary(sim, ob):
    """Per round: found rate, households visited and found, people observed (was
    `hdss.rounds_summary`)."""
    return _intp(_rs.rounds_summary_households(ob))


def history(sim, rec=None):
    """The record's households, moves, residences and periods in the area, as
    `history.record_households`, `moves`, `residences` and `area_episodes`."""
    return _intp(_rs.history_households(rec if rec is not None else record(sim, roles=False)))
