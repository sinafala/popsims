"""Exact event dates, and a simulated HDSS or census that observes one stochastic run.

1. Exact dates (event_times)
   The stochastic CCPM decides who is born, dies, arrives and leaves in each n-year step,
   but not when within the step. event_times() draws those moments, consistently with the run.
   The dates are those of a process in continuous time with the same rates (death rates and
   fertility constant within an age group; births, arrivals and emigrations at any time in a
   step), given everything the run recorded about the person (Sam, 2026-12-08):
   - dates are first proposed without regard to what happened to the person: a birth before the
     start, or elsewhere, at any time in its step (someone who starts in the open group: its
     lower bound plus an exponential with its death rate, capped); an adult's arrival and an
     emigration at any time in the step; a newborn immigrant's arrival between birth and the
     step's end; a birth here within the part of the step the mother was present, in proportion
     to her fertility at her exact age;
   - write u for the time from a person's birth to the end of their birth step (their age above
     the lower bound of their age group at the start of every later step). A proposed birth is
     kept with probability proportional to the chance of the person's fate given u:
       still there at the end, in group g then            exp(-m_g u)
       emigrates in a later step, starting it in group g  exp(-m_g u)
       dies in a later step, starting it in group g       exp(-m_g u) (1 - exp(-m_g (n - u) - m_g+1 u))
       dies in the step of birth                          1 - exp(-m_0 u)
       emigrates in the step of birth                     u
     and a newborn immigrant's also in proportion to u (born before arriving);
   - a death in a later step falls before or after the person's age-group birthday with the
     chances the two death rates give, then at a time drawn from that group's death rate; a baby
     who dies in its birth step dies at birth plus a truncated exponential;
   - a woman's dates (birth, arrival and exit together) are kept with probability proportional
     to the chance of her births: in each step after that of her birth in which she is present,
     b births have chance proportional to L^b exp(-L), L being the births expected in the time
     she is present in the step, at her exact ages.
   Each proposal is kept or refused at most TRIES times; the last is then kept as it is (at the
   app's rates this does not happen).
   Three things the dates do not take into account, each small at the app's rates:
   - a mother's dates are settled before her children's, from the number of her births in each
     step alone: what became of each child (one who died or left in its birth step was more
     likely born early in it) does not move her dates;
   - an emigrant leaves at any time in the step, and need not have survived to that time: the
     weight of the fate ends at the start of the step of leaving;
   - survival is counted from birth for everyone, also for the people present at the start and
     for immigrants, so within an age group their ages follow the life table.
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
event_times = hdss.event_times                    # (micro, params, horizon, seed)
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
