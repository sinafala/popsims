"""REFERENCE ONLY (the Python the app used before the Rust port, kept for the tests): exact event dates, fieldwork and observed rates, now the `hdss` crate; the tables stay in app/observation.py.

Exact event dates, and a simulated HDSS or census that observes one stochastic run.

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
     (the household reports it, with the date).
   - Nobody is visited after moving out.
   - Observed time runs from enrollment (or birth, for babies registered from birth) to the
     last date the person was found alive, or to the death date if the death was recorded.

Times are in years since the start; observation dates are in days (365.25 per year).
"""

import numpy as np

from stochastic import ALIVE, BORN, DIED, EMIGRATED, FEMALE, IMMIGRATED, INITIAL

DAYS = 365.25
OPEN_EXTRA_CAP = 30.0          # years above the open group's lower bound, at most
DEATH_ROUNDS = 24              # rounds after a death in which it can still be reported

ENTRY_LABEL = {INITIAL: "census", BORN: "born", IMMIGRATED: "in-migrant"}


def _uniform(rng, lo, hi):
    return lo + rng.random(len(lo)) * (hi - lo)


def _trunc_exp(rng, rate, length):
    """Exponential waiting times with rate `rate`, given that they are shorter than `length`."""
    u = rng.random(len(rate))
    with np.errstate(divide="ignore", invalid="ignore"):
        t = -np.log1p(u * np.expm1(-rate * length)) / rate
    return np.where(rate > 0, np.minimum(t, length), u * length)


_XGRID = (np.arange(64) + 0.5) / 64


def _calibrate(h1, h2):
    """Weights kappa (one per row) such that, over the grid of exact ages within the group,
    mean(h1 / (h1 + kappa h2)) = mean(h1) / mean(h1 + h2).

    The step model gives every member of an age group the same chance of an event, so the
    events of people near the top of the group would otherwise land too often in the next
    group up. Shifting each event's side of the birthday by kappa keeps the number of events
    in each age group right on average, while each person's timing stays smooth."""
    m1, m2 = h1.mean(1), h2.mean(1)
    target = m1 / np.where(m1 + m2 > 0, m1 + m2, 1.0)
    lo = np.full(len(h1), -40.0)
    hi = np.full(len(h1), 40.0)
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        k = np.exp(mid)[:, None]
        den = h1 + k * h2
        f = np.where(den > 0, h1 / np.where(den > 0, den, 1.0), 0.0).mean(1)
        up = f > target
        lo, hi = np.where(up, mid, lo), np.where(up, hi, mid)
    kappa = np.exp(0.5 * (lo + hi))
    return np.where(m1 <= 0, np.inf, np.where(m2 <= 0, 0.0, kappa))


def _first_side(rng, h1, h2, kappa):
    """True where an event falls before the birthday (probability h1 / (h1 + kappa h2))."""
    with np.errstate(invalid="ignore", divide="ignore"):
        k2 = np.where(np.isinf(kappa), 1.0, kappa) * h2
        p = np.where(np.isinf(kappa), np.where(h2 > 0, 0.0, 1.0),
                     np.where(h1 + k2 > 0, h1 / (h1 + k2), 0.5))
    return rng.random(len(h1)) < p


def event_times(micro, params, rng):
    """Exact times (years since start) of birth, entry and exit (NaN = still there at the end)."""
    n = float(params["n"])
    mx = np.asarray(params["mx"], float)
    G = mx.shape[1]
    sex = micro["sex"].astype(np.intp)
    b = micro["birth"].astype(np.int64)
    entry = micro["entry"]
    ei = micro["entry_int"].astype(np.int64)
    ex = micro["exit"]
    xi = micro["exit_int"].astype(np.int64)
    mother = micro["mother"].astype(np.intp)
    F = np.asarray(params["fx"], float)
    N = len(sex)
    birth_t = np.full(N, np.nan)
    entry_t = np.full(N, np.nan)
    exit_t = np.full(N, np.nan)

    born = entry == BORN
    newimm = (entry == IMMIGRATED) & (b == ei)
    adult = ~born & ~newimm

    # births before the start, and of adult immigrants: within the birth interval, with
    # ages at the start spread as in a life table (density proportional to survival)
    i = np.flatnonzero(adult)
    g0 = np.clip(-1 - b[i], 0, G - 1).astype(np.intp)
    birth_t[i] = (b[i] + 1) * n - _trunc_exp(rng, mx[sex[i], g0], np.full(len(i), n))
    oldest = i[b[i] <= -G]          # cohorts that started in the open group
    extra = np.minimum(rng.exponential(1.0, len(oldest)) / mx[sex[oldest], G - 1],
                       OPEN_EXTRA_CAP)
    birth_t[oldest] = -((G - 1) * n + extra)
    entry_t[i] = np.where(entry[i] == INITIAL, 0.0,
                          _uniform(rng, ei[i] * n, (ei[i] + 1) * n))

    i = np.flatnonzero(newimm)
    birth_t[i] = _uniform(rng, ei[i] * n, (ei[i] + 1) * n)
    entry_t[i] = _uniform(rng, birth_t[i], (ei[i] + 1) * n)

    # calibration of the side of the birthday, per sex and age group (see _calibrate)
    tau_g = _XGRID[None, :] * n
    mx_next = np.concatenate([mx[:, 1:], mx[:, -1:]], axis=1)
    kd = np.vstack([_calibrate(1 - np.exp(-mx[s][:, None] * tau_g),
                               np.exp(-mx[s][:, None] * tau_g)
                               * (1 - np.exp(-mx_next[s][:, None] * (n - tau_g))))
                    for s in (0, 1)])
    F_next = np.append(F[1:], 0.0)
    kf = _calibrate(F[:, None] * _XGRID[None, :], F_next[:, None] * (1 - _XGRID[None, :]))

    def exits(idx):
        k = xi[idx]
        end = (k + 1) * n
        same = b[idx] == k                       # leaves in the step of birth
        start = np.where(same, birth_t[idx], k * n)
        span = end - start
        age0 = start - birth_t[idx]
        g = np.where(same, 0, np.minimum(k - 1 - b[idx], G - 1)).astype(np.intp)
        s = sex[idx]
        tau = np.where(g < G - 1, np.minimum((g + 1) * n - age0, span), span)
        r1, r2 = mx[s, g], mx[s, np.minimum(g + 1, G - 1)]
        h1 = 1 - np.exp(-r1 * tau)
        h2 = np.exp(-r1 * tau) * (1 - np.exp(-r2 * (span - tau)))
        before = _first_side(rng, h1, h2, kd[s, g])
        off_d = np.where(before, _trunc_exp(rng, r1, tau),
                         tau + _trunc_exp(rng, r2, span - tau))
        off_e = rng.random(len(idx)) * span
        return start + np.where(ex[idx] == DIED, off_d, off_e)

    i = np.flatnonzero(~born & (ex != ALIVE))
    exit_t[i] = exits(i)

    # babies born here, step by step (a mother's own times are always set first)
    bi = np.flatnonzero(born)
    bi = bi[np.argsort(b[bi], kind="stable")]
    for grp in np.split(bi, np.flatnonzero(np.diff(b[bi])) + 1):
        if not len(grp):
            continue
        k = b[grp[0]]
        end = (k + 1) * n
        mom = mother[grp]
        lo = np.maximum(k * n, entry_t[mom])
        mex = exit_t[mom]
        hi = np.where(np.isfinite(mex) & (mex < end), mex, end)
        # the mother moves from her step-start age group gm into gm+1 at `cross`; a birth
        # falls before or after that birthday in proportion to fertility times time there
        gm = np.minimum(k - 1 - b[mom], G - 1).astype(np.intp)
        cross = np.where(gm < G - 1, birth_t[mom] + (gm + 1) * n, np.inf)
        cross = np.clip(cross, lo, hi)
        w1 = F[gm] * (cross - lo)
        w2 = F_next[gm] * (hi - cross)
        ok = w1 + w2 > 0
        first = _first_side(rng, w1, w2, kf[gm])
        lo, hi = (np.where(ok & ~first, cross, lo), np.where(ok & first, cross, hi))
        birth_t[grp] = _uniform(rng, lo, hi)
        entry_t[grp] = birth_t[grp]
        gone = grp[ex[grp] != ALIVE]
        exit_t[gone] = exits(gone)

    return dict(birth=birth_t, entry=entry_t, exit=exit_t)


def horizon_years(counts, n):
    """Years actually simulated (a run can stop early if the population explodes)."""
    done = np.flatnonzero(np.isfinite(np.asarray(counts).reshape(len(counts), -1)[:, 0]))
    return float(done[-1] * n)


def observe(times, micro, horizon, rng, rounds_per_year=2, round_months=3.0,
            found=(0.90, 0.98)):
    """Simulate the fieldwork. Returns rounds, per-person results, attempts and visits."""
    C = DAYS / float(rounds_per_year)
    L = min(float(round_months) / 12.0 * DAYS, C)
    Hd = float(horizon) * DAYS
    R = max(1, int(np.ceil(Hd / C)))
    lo, hi = sorted(float(f) for f in found)
    p_round = lo + rng.random(R) * (hi - lo)

    N = len(micro["sex"])
    mother = micro["mother"].astype(np.intp)
    entry = micro["entry"]
    ex = micro["exit"]
    born_here = (entry == BORN) & (mother >= 0)
    pos = rng.random(N) * L
    bh = np.flatnonzero(born_here)
    for _ in range(1000):                       # one pass per generation born here
        upd = pos[mother[bh]]
        if np.array_equal(upd, pos[bh]):
            break
        pos[bh] = upd

    ent = times["entry"] * DAYS
    ext = np.where(np.isfinite(times["exit"]), times["exit"] * DAYS, np.inf)
    bday = times["birth"] * DAYS

    with np.errstate(invalid="ignore"):
        r0 = np.maximum(0.0, np.ceil((ent - pos) / C))
        r_end = np.ceil((Hd - pos) / C)
        r_exit = np.ceil((ext - pos) / C)
    # a death or a departure can be reported up to DEATH_ROUNDS rounds later (departures:
    # Sam, 2026-12-05, as in the Rust)
    r_end = np.where((ex == EMIGRATED) | (ex == DIED), np.minimum(r_end, r_exit + DEATH_ROUNDS),
                     r_end)
    cnt = np.maximum(r_end - r0, 0).astype(np.intp)

    pid = np.repeat(np.arange(N, dtype=np.intp), cnt)
    first = np.cumsum(cnt) - cnt
    rnd = (np.repeat(r0.astype(np.intp), cnt)
           + np.arange(len(pid), dtype=np.intp) - np.repeat(first, cnt))
    vday = rnd * C + pos[pid]
    dead = (ex[pid] == DIED) & (vday >= ext[pid])
    gone = (ex[pid] == EMIGRATED) & (vday >= ext[pid])
    hit = rng.random(len(pid)) < p_round[rnd]
    seen = hit & ~dead & ~gone

    first_seen = np.full(N, np.inf)
    last_seen = np.full(N, np.nan)
    si = np.flatnonzero(seen)
    if len(si):
        u, fi, cn = np.unique(pid[si], return_index=True, return_counts=True)
        first_seen[u] = vday[si[fi]]
        last_seen[u] = vday[si[fi + cn - 1]]

    death_hit = np.full(N, np.inf)
    di = np.flatnonzero(hit & dead)
    if len(di):
        u, fi = np.unique(pid[di], return_index=True)
        death_hit[u] = vday[di[fi]]

    move_hit = np.full(N, np.inf)
    gi = np.flatnonzero(hit & gone)
    if len(gi):
        u, fi = np.unique(pid[gi], return_index=True)
        move_hit[u] = vday[gi[fi]]

    seen_any = np.isfinite(first_seen)
    told = np.minimum(death_hit, move_hit)          # the visit that learnt of the exit
    end_seen = np.where(seen_any & np.isfinite(told), ext, last_seen)

    # babies born while their mother was under observation are registered from birth
    m = np.where(born_here, mother, 0)
    with np.errstate(invalid="ignore"):
        from_birth = (born_here & seen_any[m] & (first_seen[m] <= bday)
                      & (bday <= end_seen[m]))

    # the date the mother reported the birth: her first contact on or after it
    report = np.full(N, np.inf)
    fb = np.flatnonzero(from_birth)
    if len(fb):
        c_pid = np.concatenate([pid[si], np.flatnonzero(seen_any & np.isfinite(told))])
        c_day = np.concatenate([vday[si], told[seen_any & np.isfinite(told)]])
        span = (R + DEATH_ROUNDS + 2) * C
        keys = np.sort(c_pid * span + c_day)
        j = np.searchsorted(keys, mother[fb] * span + bday[fb])
        ok = j < len(keys)
        jj = np.minimum(j, len(keys) - 1)
        same_mother = ok & (np.floor(keys[jj] / span) == mother[fb])
        report[fb] = np.where(same_mother, keys[jj] - mother[fb] * span, np.inf)

    registered = seen_any | from_birth
    death_rec = np.where(registered & (ex == DIED), death_hit, np.inf)
    # the mother's report also tells the baby's status: alive then, or dead (with the date)
    alive_rep = from_birth & (report < ext)
    bd = from_birth & (ex == DIED) & ~alive_rep
    death_rec[bd] = np.minimum(death_rec[bd], report[bd])
    death_known = np.isfinite(death_rec)
    move_rec = np.where(registered & (ex == EMIGRATED), move_hit, np.inf)
    bm = from_birth & (ex == EMIGRATED) & ~alive_rep
    move_rec[bm] = np.minimum(move_rec[bm], report[bm])
    move_known = np.isfinite(move_rec)

    last_alive = np.where(seen_any, last_seen, -np.inf)
    last_alive = np.where(alive_rep, np.maximum(last_alive, report), last_alive)
    enroll = np.where(from_birth,
                      np.minimum(np.minimum(np.minimum(first_seen, report), death_rec), move_rec),
                      first_seen)
    obs_start = np.where(from_birth, bday, first_seen)
    obs_end = np.where(death_known | move_known, ext,
                       np.where(np.isfinite(last_alive), last_alive, bday))
    obs_end = np.where(registered, np.maximum(obs_end, obs_start), np.nan)
    obs_start = np.where(registered, obs_start, np.nan)
    enroll = np.where(registered, enroll, np.nan)

    # observation dates: enrollment, later dates found alive, the date a death or a departure
    # was recorded
    ENROLLED, BIRTH_REG, SEEN, DEATH_REC, MOVE_REC = 0, 1, 2, 3, 4
    reg_ids = np.flatnonzero(registered)
    ar = np.flatnonzero(alive_rep)
    dk = np.flatnonzero(death_known)
    mk = np.flatnonzero(move_known)
    v_pid = np.concatenate([reg_ids, pid[si], ar, dk, mk])
    v_day = np.concatenate([enroll[reg_ids], vday[si], report[ar], death_rec[dk], move_rec[mk]])
    v_res = np.concatenate([np.where(from_birth[reg_ids], BIRTH_REG, ENROLLED),
                            np.full(len(si), SEEN), np.full(len(ar), SEEN),
                            np.full(len(dk), DEATH_REC), np.full(len(mk), MOVE_REC)]
                           ).astype(np.int8)
    order = np.lexsort((v_res, v_day, v_pid))
    v_pid, v_day, v_res = v_pid[order], v_day[order], v_res[order]
    dup = np.zeros(len(v_pid), bool)        # a "seen" on a day already listed for that person
    dup[1:] = ((v_pid[1:] == v_pid[:-1]) & (np.abs(v_day[1:] - v_day[:-1]) < 1e-6)
               & (v_res[1:] == SEEN))
    v_pid, v_day, v_res = v_pid[~dup], v_day[~dup], v_res[~dup]
    n_visits = np.bincount(v_pid, minlength=N)

    # rounds: who was there to visit, how many were found, deaths and departures recorded
    present = ~dead & ~gone
    rounds = dict(
        round=np.arange(R),
        start_day=np.arange(R) * C,
        end_day=np.arange(R) * C + L,
        found_rate=p_round,
        visited=np.bincount(rnd[present], minlength=R)[:R],
        found=np.bincount(rnd[seen], minlength=R)[:R],
        deaths_recorded=np.bincount(np.floor(death_rec[death_known] / C).astype(np.intp),
                                    minlength=R)[:R],
        moves_recorded=np.bincount(np.floor(move_rec[move_known] / C).astype(np.intp),
                                   minlength=R)[:R],
    )

    return dict(
        cycle=C, fieldwork=L, horizon_day=Hd, rounds=rounds,
        registered=registered, from_birth=from_birth, enroll=enroll,
        obs_start=obs_start, obs_end=obs_end, death_known=death_known, death_rec=death_rec,
        move_known=move_known, move_rec=move_rec,
        n_visits=n_visits, attempts=dict(pid=pid, round=rnd, day=vday, hit=hit, dead=dead,
                                         gone=gone),
        visits=dict(pid=v_pid, day=v_day, result=v_res),
    )


VISIT_LABELS = np.array(["enrolled", "birth registered", "seen", "death recorded",
                         "departure recorded"])


# ----------------------------------------------------------------------------- analysis

def exposure_by_age(birth, start, end, n, G):
    """Person-years by age group for intervals [start, end] (years) of people born at `birth`."""
    a0, a1 = start - birth, end - birth
    E = np.zeros(G)
    for g in range(G):
        lo = g * n
        hi_ = (g + 1) * n if g < G - 1 else np.inf
        E[g] = np.clip(np.minimum(a1, hi_) - np.maximum(a0, lo), 0.0, None).sum()
    return E


def _group(age, n, G):
    return np.minimum(np.floor(age / n), G - 1).astype(np.intp)


def rates(times, obs, micro, params, horizon):
    """Death rates by sex and age, and fertility rates by age: complete history vs. observed."""
    n, G = params["n"], len(params["fx"])
    sex = micro["sex"]
    mother = micro["mother"].astype(np.intp)
    born = (micro["entry"] == BORN) & (mother >= 0)
    died = micro["exit"] == DIED
    bt = times["birth"]
    t_start = times["entry"]
    t_end = np.where(np.isfinite(times["exit"]), times["exit"], horizon)
    reg = obs["registered"]
    o_start = np.where(reg, obs["obs_start"] / DAYS, 0.0)
    o_end = np.where(reg, obs["obs_end"] / DAYS, 0.0)
    out = {}
    for name, s0, s1, dmask, w in (("true", t_start, t_end, died, np.ones(len(sex), bool)),
                                   ("obs", o_start, o_end, obs["death_known"], reg)):
        E = np.zeros((2, G))
        D = np.zeros((2, G))
        for s in (0, 1):
            sel = w & (sex == s)
            E[s] = exposure_by_age(bt[sel], s0[sel], s1[sel], n, G)
            ds = sel & dmask
            D[s] = np.bincount(_group(times["exit"][ds] - bt[ds], n, G), minlength=G)
        # births: to mothers within the mother's own interval
        c = np.flatnonzero(born)
        m = mother[c]
        inside = (bt[c] >= s0[m]) & (bt[c] <= s1[m]) & w[m]
        if name == "obs":
            inside &= obs["from_birth"][c]
        B = np.bincount(_group(bt[c[inside]] - bt[m[inside]], n, G), minlength=G)
        with np.errstate(divide="ignore", invalid="ignore"):
            out[name] = dict(E=E, D=D, B=B, mx=np.where(E > 0, D / E, np.nan),
                             fx=np.where(E[FEMALE] > 0, B / E[FEMALE], np.nan))
    return out


def population_over_time(times, obs, horizon, step=0.25):
    """People present (true) and people under observation, on a grid of times (years)."""
    t = np.arange(0.0, horizon + 1e-9, step)
    s = np.sort(times["entry"])
    e = np.sort(np.where(np.isfinite(times["exit"]), times["exit"], np.inf))
    true = np.searchsorted(s, t, side="right") - np.searchsorted(e, t, side="right")
    reg = obs["registered"]
    os_ = np.sort(obs["obs_start"][reg] / DAYS)
    oe = np.sort(obs["obs_end"][reg] / DAYS)
    observed = np.searchsorted(os_, t, side="right") - np.searchsorted(oe, t, side="left")
    return t, true, observed


# ----------------------------------------------------------------------------- tables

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
    o0, o1 = obs["obs_start"][reg], obs["obs_end"][reg]
    cols = ["person_id", "sex", "birth_date", "mother_id", "entry_type", "entry_date",
            "enrollment_date", "observed_from", "obs_start_date", "obs_end_date", "end_type",
            "death_date", "observed_years", "visits"]
    data = [reg, np.where(micro["sex"][reg] == FEMALE, "F", "M"),
            iso_dates(times["birth"][reg] * DAYS, start), np.where(mom_reg, mom, -1), lab,
            iso_dates(rep_entry, start), iso_dates(obs["enroll"][reg], start),
            np.where(obs["from_birth"][reg], "birth", "enrollment"),
            iso_dates(o0, start), iso_dates(o1, start),
            np.where(dk, "died", "last seen"),
            iso_dates(np.where(dk, times["exit"][reg] * DAYS, np.nan), start),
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
            "deaths_recorded"]
    data = [r["round"], iso_dates(r["start_day"], start), iso_dates(r["end_day"], start),
            r["found_rate"], r["visited"], r["found"], r["deaths_recorded"]]
    return cols, [list(x) for x in zip(*data)]


def seeds(seed, run):
    """Independent random streams for the dates and for the fieldwork of one run."""
    mk = lambda k: np.random.Generator(np.random.Philox(  # noqa: E731
        np.random.SeedSequence(int(seed), spawn_key=(int(run), k))))
    return mk(1), mk(2)
