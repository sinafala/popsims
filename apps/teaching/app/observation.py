"""Exact event dates, and a simulated HDSS or census that observes one stochastic run.

1. Exact dates (event_times)
   The stochastic CCPM decides who is born, dies, arrives and leaves in each n-year step,
   but not when within the step. event_times() draws those moments, consistently with the run:
   - someone present at the start in age group g has an exact age spread within the group as
     in a life table (open group: the lower bound plus an exponential with its death rate);
   - a death falls before or after the person's next age-group birthday in the step, then at
     a time drawn from that group's death rate;
   - an emigration, or an adult's arrival, falls uniformly within the step;
   - a birth falls within the part of the step the mother was present, before or after her
     next age-group birthday;
   - the side of the birthday is chosen with weights calibrated (_calibrate) so that rates by
     exact age reproduce the input rates on average;
   - a baby who dies in its birth step dies at birth plus a truncated exponential with the
     youngest group's hazard; a baby who emigrates leaves between birth and the step's end;
   - a newborn immigrant is born in the step and arrives between birth and the step's end.
   Counting people by exact age at every step boundary gives back the run's counts exactly.
   The draws use their own random stream, so they never change the run.

2. Observation (observe)
   - Rounds start every 1/rounds_per_year years, with day 0 the start of the projection.
     Each round's fieldwork lasts round_months. Every person has a fixed place on the
     fieldwork route, so they are visited on the same day of every round; a baby born
     here takes its mother's place (same household).
   - Each round has its own found rate, drawn uniformly between found[0] and found[1]. At each
     visit, a person who is there is found with that probability, independently.
   - A person is enrolled the first time they are found alive. The initial census is round 0.
   - A baby whose birth falls while its mother is under observation is registered from birth:
     the mother reports the birth, and the date is taken as fact.
   - A registered person's death is recorded at the first successful visit after it
     (the household reports it, with the date). So is a departure (out-migration): the
     person's place is still visited, and the first successful visit after the move
     records it, with its date (Sam, 2026-12-05).
   - Observed time runs from enrollment (or birth, for babies registered from birth) to the
     last date the person was found alive, or to the death or move date if it was recorded.

Times are in years since the start; observation dates are in days (365.25 per year).

The computation is in Rust (`engines/rust/crates/hdss`, `spehs_rs.hdss`); this module
turns its results into tables. Each function takes integer seeds from seeds(seed, run).
"""

import numpy as np

from rust import demog, hdss, spehs_rs

ALIVE, BORN, DIED, EMIGRATED = demog.ALIVE, demog.BORN, demog.DIED, demog.EMIGRATED
FEMALE, IMMIGRATED, INITIAL = demog.FEMALE, demog.IMMIGRATED, demog.INITIAL

DAYS = hdss.DAYS

ENTRY_LABEL = {INITIAL: "census", BORN: "born", IMMIGRATED: "in-migrant"}
VISIT_LABELS = np.array(["enrolled", "birth registered", "seen", "death recorded",
                         "departure recorded"])

seeds = hdss.seeds                                # (dates seed, fieldwork seed) for a run
event_times = hdss.event_times                    # (micro, params, seed)
observe = hdss.observe                            # (times, micro, horizon, seed, ...)
rates = hdss.rates                                # (times, obs, micro, params, horizon)
population_over_time = hdss.population_over_time  # (times, obs, horizon, step=0.25)
horizon_years = hdss.horizon_years                # (counts, n)


# ----------------------------------------------------------------------------- tables

def spehr_truth(times, micro, horizon, start="2025-01-01"):
    """The run's complete history as a SPEHR database (Rust `spehr::twin`; Sam, 2026-12-05):
    the same tables, metadata and analyses (`spehs_spehr.analyse`) as the SPEHS tab's."""
    return spehs_rs.spehr.twin_truth(times, micro, float(horizon), str(start))


def spehr_observed(times, micro, obs, horizon, start="2025-01-01"):
    """What the HDSS recorded of the run, as a SPEHR database (Rust `spehr::twin`)."""
    return spehs_rs.spehr.twin_observed(times, micro, obs, float(horizon), str(start))


def iso_dates(day, start="2025-01-01"):
    """Day numbers (days since the start) as ISO dates; NaN becomes None."""
    day = np.asarray(day, float)
    ok = np.isfinite(day)
    out = np.full(len(day), None, dtype=object)
    if ok.any():
        d = np.datetime64(start, "D") + np.floor(day[ok]).astype(np.int64).astype("timedelta64[D]")
        out[ok] = np.datetime_as_string(d, unit="D")
    return out


def event_history_table(times, micro, horizon, start="2025-01-01"):
    """True life events, one row per event, SPEHR style (birth, start/arrival, death/departure)."""
    N = len(micro["sex"])
    ids = np.arange(N)
    sexl = np.where(micro["sex"] == FEMALE, "F", "M")
    bt, et, xt = times["birth"], times["entry"], times["exit"]
    entry, ex = micro["entry"], micro["exit"]
    rows_id, rows_ev, rows_t = [ids], [np.full(N, "birth")], [bt]
    ent_lab = np.where(entry == INITIAL, "present at start",
                       np.where(entry == IMMIGRATED, "in-migration", ""))
    k = entry != BORN
    rows_id.append(ids[k]), rows_ev.append(ent_lab[k]), rows_t.append(et[k])
    left = ex != ALIVE
    rows_id.append(ids[left])
    rows_ev.append(np.where(ex[left] == DIED, "death", "out-migration"))
    rows_t.append(xt[left])
    stay = ~left
    rows_id.append(ids[stay]), rows_ev.append(np.full(int(stay.sum()), "present at end"))
    rows_t.append(np.full(int(stay.sum()), float(horizon)))
    pid = np.concatenate(rows_id)
    ev = np.concatenate(rows_ev)
    t = np.concatenate(rows_t)
    order = np.lexsort((t, pid))
    pid, ev, t = pid[order], ev[order], t[order]
    mom = micro["mother"][pid]
    cols = ["person_id", "sex", "event", "date", "time_years", "age_years", "mother_id"]
    data = [pid, sexl[pid], ev, iso_dates(t * DAYS, start), t, t - bt[pid],
            np.where((ev == "birth") & (mom >= 0), mom, -1)]
    return cols, [list(r) for r in zip(*data)]


def observed_people_table(times, obs, micro, start="2025-01-01"):
    """What the HDSS knows: one row per registered person, with the observed interval."""
    reg = np.flatnonzero(obs["registered"])
    entry = micro["entry"][reg]
    mom = micro["mother"].astype(np.intp)[reg]
    mom_reg = (mom >= 0) & obs["registered"][np.maximum(mom, 0)]
    lab = np.array([ENTRY_LABEL[int(e)] for e in entry], dtype=object)
    rep_entry = np.where(entry == IMMIGRATED, times["entry"][reg] * DAYS,
                         np.where(entry == BORN, times["birth"][reg] * DAYS, np.nan))
    dk = obs["death_known"][reg]
    mk = obs["move_known"][reg]
    o0, o1 = obs["obs_start"][reg], obs["obs_end"][reg]
    cols = ["person_id", "sex", "birth_date", "mother_id", "entry_type", "entry_date",
            "enrollment_date", "observed_from", "obs_start_date", "obs_end_date", "end_type",
            "death_date", "departure_date", "observed_years", "visits"]
    data = [reg, np.where(micro["sex"][reg] == FEMALE, "F", "M"),
            iso_dates(times["birth"][reg] * DAYS, start), np.where(mom_reg, mom, -1), lab,
            iso_dates(rep_entry, start), iso_dates(obs["enroll"][reg], start),
            np.where(obs["from_birth"][reg], "birth", "enrollment"),
            iso_dates(o0, start), iso_dates(o1, start),
            np.where(dk, "died", np.where(mk, "moved out", "last seen")),
            iso_dates(np.where(dk, times["exit"][reg] * DAYS, np.nan), start),
            iso_dates(np.where(mk, times["exit"][reg] * DAYS, np.nan), start),
            (o1 - o0) / DAYS, obs["n_visits"][reg]]
    return cols, [list(r) for r in zip(*data)]


def visits_table(obs, start="2025-01-01"):
    v = obs["visits"]
    rnd = np.floor(v["day"] / obs["cycle"]).astype(np.intp)
    cols = ["person_id", "round", "date", "day", "result"]
    data = [v["pid"], rnd, iso_dates(v["day"], start), np.floor(v["day"]).astype(np.int64),
            VISIT_LABELS[v["result"]]]
    return cols, [list(r) for r in zip(*data)]


def rounds_table(obs, start="2025-01-01"):
    r = obs["rounds"]
    cols = ["round", "start_date", "end_date", "found_rate", "people_to_visit", "found",
            "deaths_recorded", "departures_recorded"]
    data = [r["round"], iso_dates(r["start_day"], start), iso_dates(r["end_day"], start),
            r["found_rate"], r["visited"], r["found"], r["deaths_recorded"],
            r["moves_recorded"]]
    return cols, [list(x) for x in zip(*data)]
