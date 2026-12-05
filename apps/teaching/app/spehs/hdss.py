"""A simulated HDSS that visits households, with an HIV serosurvey and verbal autopsy.

Fieldwork
  Rounds start every 1/rounds_per_year years from time 0 (round 0 is the initial census)
  and their fieldwork lasts round_months. Each household has a fixed place on the route and
  is visited on the same day of every round. A new household takes the place of the
  household it split from. Each round gets a found rate, drawn uniformly between the two
  limits; a household is found or missed as a whole. A household that has emptied is still
  visited for up to DEATH_ROUNDS rounds, so the neighbours can report a death.

What is recorded at a visit that finds a household
  - everyone living there is observed;
  - a person seen for the first time is enrolled; what they report about their past
    (date of birth, date of moving in, marriages) is taken as fact;
  - deaths since the last visit, with their dates;
  - people who have left the area since the last visit, with the date they left;
  - births since the last visit, with their dates.

Observed periods (the observed intervals of the SPEHR analysis queries)
  A period begins
    - at birth, for a baby born inside one of its mother's observed periods, or
    - at the first observation: enrollment, or the first observation after moving in.
  It ends
    - at death, if the death was recorded,
    - at out-migration (its reported date), if the departure was recorded, or
    - at the last observation.
  Someone who leaves the area and comes back starts a new period at the first visit that
  finds them back. A short absence that falls between two visits, so that no visit found
  the person gone, is not noticed: the period simply continues. Deaths and departures after
  the last visit to the household are not recorded; the period ends at the last observation.
"""

from dataclasses import dataclass

import numpy as np

from . import history as hhdata
from . import population as S
from .population import bincount

DEATH_ROUNDS = 24


def observe(sim, rng, rounds_per_year=2, round_months=3.0, found=(0.90, 0.98), sero=None,
            va=None):
    P, H = sim.P, sim.H
    Hz = float(sim.horizon)
    C = 1.0 / float(rounds_per_year)
    L = min(float(round_months) / 12.0, C)
    R = max(1, int(np.ceil(Hz / C)))
    lo, hi = sorted(float(f) for f in found)
    p_round = lo + rng.random(R) * (hi - lo)

    # ---------------------------------------------------------------- household visits
    hhs = hhdata.record_households(sim)
    pos = H.view("pos")[hhs] * L
    h_start = np.maximum(H.view("start")[hhs], 0.0)
    h_end = H.view("end")[hhs]
    h_end = np.where(np.isfinite(h_end), h_end, np.inf)
    r0 = np.maximum(0, np.ceil((h_start - pos) / C))
    with np.errstate(invalid="ignore"):
        r1 = np.minimum(np.ceil((Hz - pos) / C), np.ceil((h_end + DEATH_ROUNDS * C - pos) / C))
    cnt = np.maximum(r1 - r0, 0).astype(np.intp)
    v_hh = np.repeat(hhs, cnt)
    first = np.cumsum(cnt) - cnt
    v_round = (np.repeat(r0.astype(np.intp), cnt) + np.arange(len(v_hh), dtype=np.intp)
               - np.repeat(first, cnt))
    v_t = v_round * C + np.repeat(pos, cnt)
    v_found = rng.random(len(v_hh)) < p_round[v_round]
    order = np.lexsort((v_t, v_hh))
    v_hh, v_round, v_t, v_found = v_hh[order], v_round[order], v_t[order], v_found[order]
    BIG = Hz + (DEATH_ROUNDS + 4) * C + 10.0
    fi = np.flatnonzero(v_found)
    f_key = v_hh[fi] * BIG + v_t[fi]          # found visits, sorted

    def next_found(hh, t):
        """Index (into the visit arrays) of the first found visit of hh at or after t."""
        j = np.searchsorted(f_key, hh * BIG + t, side="left")
        ok = j < len(fi)
        jj = np.minimum(j, max(len(fi) - 1, 0))
        ok &= (v_hh[fi[jj]] == hh) if len(fi) else ok
        return np.where(ok, fi[jj], -1)

    # ---------------------------------------------------------------- people observed
    mv = hhdata.moves(sim)
    rs = hhdata.residences(sim, mv)
    r_end = np.where(np.isfinite(rs["end"]), rs["end"], Hz)
    a = np.searchsorted(f_key, rs["hh"] * BIG + rs["start"], side="left")
    b = np.searchsorted(f_key, rs["hh"] * BIG + r_end, side="left")
    n_o = np.maximum(b - a, 0).astype(np.intp)
    o_pid = np.repeat(rs["pid"], n_o)
    o_vis = fi[np.repeat(a, n_o) + np.arange(n_o.sum(), dtype=np.intp)
              - np.repeat(np.cumsum(n_o) - n_o, n_o)] if n_o.sum() else np.zeros(0, np.intp)
    o_t = v_t[o_vis]
    o_res = np.repeat(np.arange(len(rs["pid"])), n_o)
    order = np.lexsort((o_t, o_pid))
    o_pid, o_vis, o_t, o_res = o_pid[order], o_vis[order], o_t[order], o_res[order]
    o_key = o_pid * BIG + o_t

    # ---------------------------------------------------------------- periods in the area
    ep = hhdata.area_episodes(sim, mv)
    e_order = np.lexsort((ep["start"], ep["pid"]))
    ep = {k: v[e_order] for k, v in ep.items()}
    E = len(ep["pid"])
    e_key = ep["pid"] * BIG + ep["start"]
    o_ep = np.searchsorted(e_key, o_key, side="right") - 1
    n_obs = bincount(o_ep, minlength=E)
    first_o = np.full(E, np.inf)
    last_o = np.full(E, -np.inf)
    first_v = np.full(E, -1, np.intp)
    last_v = np.full(E, -1, np.intp)
    if len(o_ep):
        u, idx, c = np.unique(o_ep, return_index=True, return_counts=True)
        first_o[u], first_v[u] = o_t[idx], o_vis[idx]
        last_o[u], last_v[u] = o_t[idx + c - 1], o_vis[idx + c - 1]

    ev_type, ev_time = hhdata.events(sim)
    start_kind = ev_type[ep["start_ev"]]
    start_kind[ep["start_init"]] = S.EV_INITIATE

    # household each period ends in (for death reports and noticing departures)
    end_res = np.full(E, -1, np.intp)
    has_end = ep["end_ev"] >= 0
    rk = rs["pid"] * BIG + np.where(np.isfinite(rs["end"]), rs["end"], BIG - 1)
    rorder = np.argsort(rk)
    j = np.searchsorted(rk[rorder], ep["pid"] * BIG + np.where(has_end, ep["end"], 0.0))
    j = np.minimum(j, len(rorder) - 1)
    ok = has_end & (rs["pid"][rorder[j]] == ep["pid"])
    end_res[ok] = rorder[j[ok]]
    end_hh = np.where(end_res >= 0, rs["hh"][np.maximum(end_res, 0)], -1)

    # deaths and departures: reported at the first visit after the event that finds the
    # household the person last lived in
    died = ep["end_kind"] == S.EV_DEATH
    left = ep["end_kind"] == S.EV_OUT
    rep_v = np.full(E, -1, np.intp)
    k = np.flatnonzero(died & (end_hh >= 0))
    if len(k):
        rep_v[k] = next_found(end_hh[k], ep["end"][k])
    notice_v = np.full(E, -1, np.intp)
    k = np.flatnonzero(left & (end_hh >= 0))
    if len(k):
        notice_v[k] = next_found(end_hh[k], ep["end"][k])
    notice_t = np.where(notice_v >= 0, v_t[np.maximum(notice_v, 0)], np.inf)

    # a period continues across an absence nobody noticed: the person was seen back before
    # any visit found them gone
    same_next = np.append(ep["pid"][1:] == ep["pid"][:-1], False)
    nxt_first = np.append(first_o[1:], np.inf)
    merge = (same_next & left & (n_obs > 0) & np.append(n_obs[1:] > 0, False)
             & (notice_t >= nxt_first))
    new_period = np.ones(E, bool)
    new_period[1:] = ~merge[:-1]
    period_id = np.cumsum(new_period) - 1
    p_first = np.flatnonzero(new_period)
    p_last = np.append(p_first[1:], E) - 1

    # babies: observed from birth if the birth falls inside one of the mother's observed
    # periods; the birth is reported at the first visit after it that records something
    # about the mother (an observation, her death, her departure)
    born = (start_kind == S.EV_BIRTH) & ~ep["start_init"]
    mom = P.view("mother")[ep["pid"]]
    kb = np.flatnonzero(born & (mom >= 0))
    bt = ep["start"][kb]
    m = mom[kb]
    jm = np.searchsorted(e_key, m * BIG + bt, side="right") - 1
    jm_ok = (jm >= 0) & (ep["pid"][np.maximum(jm, 0)] == m)
    pm = period_id[np.maximum(jm, 0)]
    jn = np.searchsorted(o_key, m * BIG + bt, side="left")
    jnc = np.minimum(jn, max(len(o_key) - 1, 0))
    nxt_obs_ok = ((jn < len(o_key)) & (o_pid[jnc] == m) & (period_id[o_ep[jnc]] == pm)
                  if len(o_key) else np.zeros(len(kb), bool))
    from_birth = np.zeros(E, bool)
    report_v = np.full(E, -1, np.intp)
    for _ in range(6):
        reg = (n_obs > 0) | from_birth
        rep_t = np.where(report_v >= 0, v_t[np.maximum(report_v, 0)], -np.inf)
        death_rec = died & (rep_v >= 0) & reg & ((first_o < ep["end"]) | from_birth)
        # a baby who died before the birth was reported: reported together with the birth
        early_d = from_birth & died & ~death_rec & (ep["end"] <= rep_t)
        death_v = np.where(early_d, report_v, rep_v)
        death_rec |= early_d
        out_rec = left & (notice_v >= 0) & reg & ~merge
        early_o = from_birth & left & ~out_rec & (ep["end"] <= rep_t)
        out_v = np.where(early_o, report_v, notice_v)
        out_rec |= early_o
        start_e = np.where(from_birth, ep["start"], first_o)
        end_e = np.where(death_rec | out_rec, ep["end"],
                         np.where(n_obs > 0, last_o, start_e))
        ps, pe, preg = start_e[p_first], end_e[p_last], reg[p_first]
        cover = jm_ok & preg[pm] & (ps[pm] <= bt) & (bt < pe[pm])
        lp = p_last[pm]
        end_rep = np.where(death_rec[lp], death_v[lp], np.where(out_rec[lp], out_v[lp], -1))
        rv = np.where(nxt_obs_ok, o_vis[jnc] if len(o_key) else -1, end_rep)
        new_fb = np.zeros(E, bool)
        new_fb[kb] = cover & (rv >= 0)
        new_rv = np.full(E, -1, np.intp)
        new_rv[kb] = np.where(new_fb[kb], rv, -1)
        # a baby the HDSS heard of but never saw, and whose death or departure it never
        # heard of, has no observed time: not counted as observed from birth
        rt_new = np.where(new_rv >= 0, v_t[np.maximum(new_rv, 0)], -np.inf)
        d_ok = died & ((rep_v >= 0) | (ep["end"] <= rt_new))
        o_ok = left & ~merge & ((notice_v >= 0) | (ep["end"] <= rt_new))
        silent = new_fb & (n_obs == 0) & ~d_ok & ~o_ok
        new_fb &= ~silent
        new_rv[silent] = -1
        if np.array_equal(new_fb, from_birth) and np.array_equal(new_rv, report_v):
            break
        from_birth, report_v = new_fb, new_rv
    silent_babies = int(silent.sum())

    registered_ep = (n_obs > 0) | from_birth

    # ---------------------------------------------------------------- observed periods
    # start: birth (observed from birth) or the first observation, which for someone who
    # moved in is the first observation after the move;
    # end: a recorded death or out-migration (at its date), else the last observation
    keep = registered_ep[p_first]
    f, l_ = p_first[keep], p_last[keep]
    stop_kind = np.where(death_rec[l_], S.EV_DEATH, np.where(out_rec[l_], S.EV_OUT, S.EV_OBS))
    per = dict(
        pid=ep["pid"][f],
        start=start_e[f],
        end=np.maximum(end_e[l_], start_e[f]),
        death=death_rec[l_],
        out=out_rec[l_],
        stop_kind=stop_kind,
        stop_v=np.where(death_rec[l_], death_v[l_], np.where(out_rec[l_], out_v[l_], last_v[l_])),
        from_birth=from_birth[f],
        start_kind=start_kind[f],
        first_ep=f, last_ep=l_,
    )

    tests = serosurvey(sim, rng, v_round, v_t, o_pid, o_vis, o_t, sero or Serosurvey())
    vas = verbal_autopsy(sim, rng, per, va or VerbalAutopsy())

    return dict(
        tests=tests, va=vas, sero=sero or Serosurvey(), va_settings=va or VerbalAutopsy(),
        cycle=C, fieldwork=L, horizon=Hz, p_round=p_round,
        visits=dict(hh=v_hh, round=v_round, t=v_t, found=v_found),
        obs=dict(pid=o_pid, visit=o_vis, t=o_t, ep=o_ep, res=o_res),
        episodes=dict(ep, n_obs=n_obs, first_o=first_o, last_o=last_o, first_v=first_v,
                      last_v=last_v, from_birth=from_birth, death_rec=death_rec,
                      death_v=death_v, out_rec=out_rec, out_v=out_v, notice_v=notice_v,
                      report_v=report_v, period=period_id, registered=registered_ep,
                      end_hh=end_hh, start_kind=start_kind),
        periods=per, residences=rs, silent_babies=silent_babies,
    )


def observed_rates(sim, ob, n, G):
    per = ob["periods"]
    died_at = np.where(per["death"], per["end"], np.nan)
    ep = ob["episodes"]
    ev_type, ev_time = hhdata.events(sim)
    # births observed: babies registered from birth, at their birth time, to their mother
    kb = np.flatnonzero(ep["from_birth"])
    mothers = sim.P.view("mother")[ep["pid"][kb]]
    births = (mothers, ep["start"][kb])
    return hhdata.rates_from_periods(per["pid"], per["start"], per["end"], died_at, sim, n, G,
                                     births)


def rounds_summary(sim, ob):
    v = ob["visits"]
    R = len(ob["p_round"])
    obs = ob["obs"]
    return dict(round=np.arange(R), start=np.arange(R) * ob["cycle"],
                end=np.arange(R) * ob["cycle"] + ob["fieldwork"], found_rate=ob["p_round"],
                households_visited=bincount(v["round"], minlength=R)[:R],
                households_found=bincount(v["round"][v["found"]], minlength=R)[:R],
                people_observed=bincount(v["round"][obs["visit"]], minlength=R)[:R])


@dataclass
class Serosurvey:
    """HIV testing at found visits: in rounds where round % every == offset, every resident
    aged min_age to max_age who is found is offered a test and accepts with probability
    consent; results have the given sensitivity and specificity."""
    every: int = 2
    offset: int = 0
    min_age: float = 15.0
    max_age: float = 50.0
    consent: float = 0.8
    sensitivity: float = 1.0
    specificity: float = 1.0
    enabled: bool = True


@dataclass
class VerbalAutopsy:
    """A VA interview for a recorded death, with probability completion, at the visit that
    recorded it. It assigns AIDS to a true AIDS death with probability sensitivity, and
    'other' to a true other death with probability specificity."""
    completion: float = 0.9
    sensitivity: float = 0.8
    specificity: float = 0.9
    enabled: bool = True


T_POS, T_NEG, T_REFUSED = 1, 0, -1


def serosurvey(sim, rng, v_round, v_t, o_pid, o_vis, o_t, s):
    """Offered tests: dict of arrays pid, visit, t, result (1 positive, 0 negative,
    -1 refused), true (true status)."""
    empty = dict(pid=np.zeros(0, np.intp), visit=np.zeros(0, np.intp), t=np.zeros(0),
                 result=np.zeros(0, np.int8), true=np.zeros(0, bool))
    if not s.enabled or not len(o_pid):
        return empty
    P = sim.P
    age = o_t - P.dob[o_pid]
    k = ((v_round[o_vis] % max(int(s.every), 1)) == s.offset) & (age >= s.min_age) & \
        (age < s.max_age)
    pid, vis, t = o_pid[k], o_vis[k], o_t[k]
    true = P.hiv[pid] & (P.doi[pid] <= t)
    accept = rng.random(len(pid)) < s.consent
    u = rng.random(len(pid))
    pos = np.where(true, u < s.sensitivity, u >= s.specificity)
    result = np.where(accept, pos.astype(np.int8), T_REFUSED).astype(np.int8)
    return dict(pid=pid, visit=vis, t=t, result=result, true=true)


def verbal_autopsy(sim, rng, per, v):
    """For each observed period that ends in a recorded death: done (bool), cause
    ('AIDS' / 'Other' / '' when no VA), true cause."""
    k = np.flatnonzero(per["death"])
    true = sim.P.cause[per["pid"][k]] == S.C_AIDS
    done = (rng.random(len(k)) < v.completion) if v.enabled else np.zeros(len(k), bool)
    u = rng.random(len(k))
    aids = np.where(true, u < v.sensitivity, u >= v.specificity)
    cause = np.where(done, np.where(aids, "AIDS", "Other"), "").astype(object)
    return dict(period=k, done=done, cause=cause, true_aids=true)
