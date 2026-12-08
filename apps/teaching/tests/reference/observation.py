"""REFERENCE ONLY (the Python the app used before the Rust port, kept for the tests): exact event dates, fieldwork and observed rates, now the `hdss` crate; the tables stay in app/observation.py.

Exact event dates, and a simulated HDSS or census that observes one stochastic run.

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


def _trunc_exp(rng, rate, length):
    """Exponential waiting times with rate `rate`, given that they are shorter than `length`."""
    u = rng.random(len(rate))
    with np.errstate(divide="ignore", invalid="ignore"):
        t = -np.log1p(u * np.expm1(-rate * length)) / rate
    return np.where(rate > 0, np.minimum(t, length), u * length)


TRIES = 1000                   # proposals at most, in each acceptance loop


def _peak(f, a, c):
    """The largest value on [a, c] of a function with one peak there (a golden-section search)."""
    r = 0.6180339887498949
    lo, hi = a, c
    x1, x2 = hi - r * (hi - lo), lo + r * (hi - lo)
    f1, f2 = f(x1), f(x2)
    best = max(f(a), f(c), f1, f2)
    for _ in range(40):
        if f1 < f2:
            lo, x1, f1 = x1, x2, f2
            x2 = lo + r * (hi - lo)
            f2 = f(x2)
            best = max(best, f2)
        else:
            hi, x2, f2 = x2, x1, f1
            x1 = hi - r * (hi - lo)
            f1 = f(x1)
            best = max(best, f1)
    return best


def _poisson_top(b, top):
    """The largest value of L^b exp(-L) for L in [0, top]."""
    at = min(float(b), top)
    return at ** b * np.exp(-at)


def event_times(micro, params, horizon, rng):
    """Exact times (years since start) of birth, entry and exit (NaN = still there at the end)."""
    n = float(params["n"])
    mx = np.asarray(params["mx"], float)
    G = mx.shape[1]
    steps = int(round(horizon / n))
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

    # fertility by age group, the open group's repeated, and its running sum
    Fx = np.concatenate([F, np.full(steps + 2, F[-1])])
    cumF = np.concatenate([[0.0], np.cumsum(Fx)])
    # each woman's births by step
    kids = {}
    for j in np.flatnonzero(born & (mother >= 0)):
        of = kids.setdefault(mother[j], {})
        of[b[j]] = of.get(b[j], 0) + 1

    def group(i, k):
        """Person i's age group at the start of step k."""
        return int(min(max(k - 1 - b[i], 0), G - 1))

    def crossing(i, k):
        """When in step k person i moves up an age group (never, in the open group)."""
        g = group(i, k)
        return birth_t[i] + (g + 1) * n if g < G - 1 else np.inf

    def expected_births(i, k, lo, hi):
        """The births expected of woman i between lo and hi, in step k, at her exact ages; with
        the part before and the part after her birthday."""
        g = group(i, k)
        cross = min(max(crossing(i, k), lo), hi)
        w1, w2 = Fx[g] * (cross - lo), Fx[g + 1] * (hi - cross)
        return w1 + w2, w1, w2, cross

    def fate(i):
        """The chance of person i's fate given u, as (weight(u), top(a, c)): top bounds the
        weight for u in [a, c]. None for someone who started in the open group."""
        if b[i] <= -G:
            return None
        s = sex[i]
        newborn_immigrant = entry[i] == IMMIGRATED and b[i] == ei[i]
        k = steps if ex[i] == ALIVE else xi[i]
        if k == b[i]:                       # leaves in the step of birth
            if ex[i] == DIED:
                r0 = mx[s, 0]
                return (lambda u: -np.expm1(-r0 * u)), (lambda a, c: -np.expm1(-r0 * c))
            return (lambda u: u), (lambda a, c: c)
        g = group(i, k)
        r = mx[s, g]
        dies = ex[i] == DIED and g < G - 1
        r2 = mx[s, min(g + 1, G - 1)]

        def death(u):                       # dies in the step, given there at its start
            return -np.expm1(-r * (n - u) - r2 * u) if dies else 1.0

        def weight(u):
            return np.exp(-r * u) * death(u) * (u if newborn_immigrant else 1.0)

        def top(a, c):
            return np.exp(-r * a) * max(death(a), death(c)) * (c if newborn_immigrant else 1.0)
        return weight, top

    def exit_draw(i):
        """When person i leaves, given their birth time."""
        k = xi[i]
        start, end = k * n, (k + 1) * n
        s = sex[i]
        if k == b[i]:                       # in the step of birth
            if ex[i] == DIED:
                return birth_t[i] + _trunc_exp(rng, mx[s, :1], np.array([end - birth_t[i]]))[0]
            return birth_t[i] + rng.random() * (end - birth_t[i])
        if ex[i] != DIED:
            return start + rng.random() * n
        g = group(i, k)
        r1 = mx[s, g]
        if g == G - 1:
            return start + _trunc_exp(rng, np.array([r1]), np.array([n]))[0]
        r2 = mx[s, g + 1]
        tau = crossing(i, k) - start        # the birthday, from the step's start
        h1 = -np.expm1(-r1 * tau)
        h2 = np.exp(-r1 * tau) * -np.expm1(-r2 * (n - tau))
        if rng.random() * (h1 + h2) < h1:
            return start + _trunc_exp(rng, np.array([r1]), np.array([tau]))[0]
        return start + tau + _trunc_exp(rng, np.array([r2]), np.array([n - tau]))[0]

    def whole_steps(i):
        """Woman i's first and last whole steps in the area, and the difference of the two sums
        of fertility that give the births expected of her over them: (n - u) S1 + u S2."""
        k1 = 0 if entry[i] == INITIAL else ei[i] + 1
        k2 = steps - 1 if ex[i] == ALIVE else xi[i] - 1
        if k2 < k1:
            return k1, k2, 0.0
        g1, g2 = max(k1 - 1 - b[i], 0), max(k2 - 1 - b[i], 0)
        return k1, k2, (cumF[g2 + 2] - cumF[g1 + 1]) - (cumF[g2 + 1] - cumF[g1])

    def whole_births(i, whole, u):
        """The log of the chance of woman i's births in her whole steps, as it depends on u (but
        for a constant): -u (S2 - S1) + the sum over those steps of b ln((n - u) F_g + u F_g+1).
        It has one peak in u."""
        k1, k2, ds = whole
        v = -u * ds
        for k, count in kids.get(i, {}).items():
            if k1 <= k <= k2:
                g = group(i, k)
                if max(Fx[g], Fx[g + 1]) > 0:
                    lam = (n - u) * Fx[g] + u * Fx[g + 1]
                    v += count * np.log(lam) if lam > 0 else -np.inf
        return v

    def births_ok(i, a, c, whole_top):
        """Keep woman i's proposed dates with probability proportional to the chance of her
        births. Her whole steps together: their chance at her u over its largest value for a u
        between a and c (`whole_top`, its log). The steps she is present for a part of, her
        arrival's and her exit's: L^b exp(-L) over its largest possible value."""
        mine = kids.get(i, {})
        keep = 1.0
        whole = whole_steps(i)
        if whole[1] >= whole[0] and np.isfinite(whole_top):
            u = (b[i] + 1) * n - birth_t[i]
            keep *= np.exp(whole_births(i, whole, u) - whole_top)
        parts = []                          # the steps she is present for a part of
        if entry[i] == IMMIGRATED and b[i] != ei[i]:
            parts.append((ei[i], entry_t[i], (ei[i] + 1) * n))
        if ex[i] != ALIVE and xi[i] > b[i]:
            parts.append((xi[i], xi[i] * n, exit_t[i]))
        for k, lo, hi in parts:
            # the most births she can be expected to have in step k: (n - u) F_g + u F_g+1 at
            # the end of [a, c] where it is larger
            g = group(i, k)
            top = max((n - a) * Fx[g] + a * Fx[g + 1], (n - c) * Fx[g] + c * Fx[g + 1])
            count = mine.get(k, 0)
            if top > 0:
                lam = expected_births(i, k, lo, hi)[0]
                keep *= lam ** count * np.exp(-lam) / _poisson_top(count, top)
        return rng.random() < keep

    def settle(i, propose, a, c):
        """Person i's birth, entry and exit. `propose()` draws a birth time without regard to
        the person's fate, with u in [a, c]."""
        w = fate(i)
        end_b = (b[i] + 1) * n
        top = w[1](a, c) if w else 0.0
        woman = sex[i] == FEMALE
        # the largest chance of her births in her whole steps, for a u she can have
        whole = whole_steps(i) if woman else None
        whole_top = _peak(lambda u: whole_births(i, whole, u), a, c) if woman else 0.0
        for _ in range(TRIES):
            for _ in range(TRIES):
                tb = propose()
                if top <= 0 or rng.random() * top < w[0](end_b - tb):
                    break
            birth_t[i] = tb
            if entry[i] == INITIAL:
                entry_t[i] = 0.0
            elif entry[i] == BORN:
                entry_t[i] = tb
            elif b[i] == ei[i]:             # a newborn immigrant: arrives after birth
                entry_t[i] = tb + rng.random() * ((ei[i] + 1) * n - tb)
            else:
                entry_t[i] = (ei[i] + rng.random()) * n
            if ex[i] != ALIVE:
                exit_t[i] = exit_draw(i)
            if not woman or births_ok(i, a, c, whole_top):
                break

    # everyone not born here: the initial population and immigrants
    for i in np.flatnonzero(~born):
        s = sex[i]
        if b[i] <= -G:                      # a cohort that started in the open group
            def propose(s=s):
                return -((G - 1) * n + min(rng.exponential(1.0) / mx[s, G - 1], OPEN_EXTRA_CAP))
        else:
            def propose(end_b=(b[i] + 1) * n):
                return end_b - rng.random() * n
        settle(i, propose, 0.0, n)

    # babies born here, step by step (a mother's own times are always set first)
    bi = np.flatnonzero(born)
    bi = bi[np.argsort(b[bi], kind="stable")]
    for i in bi:
        k = b[i]
        end = (k + 1) * n
        lo, hi, mom = k * n, end, mother[i]
        w1 = w2 = 0.0
        cross = lo
        if mom >= 0:
            lo = max(lo, entry_t[mom])
            if np.isfinite(exit_t[mom]) and exit_t[mom] < end:
                hi = exit_t[mom]
            # before or after the mother's age-group birthday, in proportion to her fertility
            # times her time on each side
            _, w1, w2, cross = expected_births(mom, k, lo, hi)
            if w1 + w2 > 0 and w1 == 0:     # only where her fertility is not zero
                lo = cross
            elif w1 + w2 > 0 and w2 == 0:
                hi = cross

        def propose(lo=lo, hi=hi, cross=cross, w1=w1, w2=w2):
            if w1 + w2 <= 0:
                return lo + rng.random() * (hi - lo)
            if rng.random() * (w1 + w2) < w1:
                return lo + rng.random() * (cross - lo)
            return cross + rng.random() * (hi - cross)
        settle(i, propose, end - hi, end - lo)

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
