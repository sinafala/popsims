"""Derived views of a simulation's record: moves, household residences, periods lived in the
area, and occurrence/exposure rates. Times are in years since the record start."""

import numpy as np

from . import population as S
from .population import bincount


def record_persons(sim):
    r0 = sim.rec0
    new = np.arange(r0["n_persons"], sim.P.n)
    return np.concatenate([r0["persons"], new])


def record_households(sim):
    r0 = sim.rec0
    later = np.flatnonzero(sim.H.view("start_ev") >= 0)
    return np.union1d(r0["households"], later)


def record_unions(sim):
    r0 = sim.rec0
    later = np.flatnonzero(sim.U.view("start_ev") >= 0)
    return np.union1d(r0["unions"], later)


def events(sim):
    return np.asarray(sim.ev_type, dtype=np.intp), np.asarray(sim.ev_time, dtype=float)


def moves(sim):
    """Moves in the record, plus a pseudo-move into each household for everyone resident
    at the start (event 0, the initiation). Sorted by person, then by time."""
    ev_type, ev_time = events(sim)
    r0 = sim.rec0
    init = r0["persons"][r0["status"][r0["persons"]] == S.RES]
    M = np.array(sim.moves, dtype=np.intp).reshape(-1, 4)
    ev = np.concatenate([np.zeros(len(init), np.intp), M[:, 0]])
    pid = np.concatenate([init, M[:, 1]])
    frm = np.concatenate([np.full(len(init), -1, np.intp), M[:, 2]])
    to = np.concatenate([r0["hh"][init], M[:, 3]])
    seq = np.concatenate([np.full(len(init), -1, np.intp), np.arange(len(M))])
    order = np.lexsort((seq, pid))
    ev, pid, frm, to = ev[order], pid[order], frm[order], to[order]
    return dict(ev=ev, pid=pid, frm=frm, to=to, t=ev_time[ev], init=ev == 0)


def residences(sim, mv=None):
    """Household residence intervals: person, household, start/end time and event
    (end = NaN / -1 if still there at the end of the record)."""
    mv = mv or moves(sim)
    pid, to = mv["pid"], mv["to"]
    nxt_same = np.append(pid[1:] == pid[:-1], False)
    k = np.flatnonzero(to >= 0)
    nxt = k + 1
    has_end = nxt_same[k]
    end_t = np.where(has_end, mv["t"][np.minimum(nxt, len(pid) - 1)], np.nan)
    end_ev = np.where(has_end, mv["ev"][np.minimum(nxt, len(pid) - 1)], -1)
    return dict(pid=pid[k], hh=to[k], start=mv["t"][k], start_ev=mv["ev"][k],
                end=end_t, end_ev=end_ev, start_init=mv["init"][k])


def area_episodes(sim, mv=None):
    """Periods living in the area: from birth, arrival or the record start until death,
    departure or (NaN) the end of the record."""
    mv = mv or moves(sim)
    pid, frm, to = mv["pid"], mv["frm"], mv["to"]
    k = np.flatnonzero(frm < 0)          # entries
    # the matching exit is the next row of the same person with to < 0
    exits = np.flatnonzero(to < 0)
    ekey = pid[exits].astype(float) * 1e9 + np.arange(len(pid))[exits]
    j0 = np.searchsorted(ekey, pid[k].astype(float) * 1e9 + k)
    j = np.minimum(j0, max(len(exits) - 1, 0))
    ok = ((j0 < len(exits)) & (pid[exits[j]] == pid[k]) if len(exits)
          else np.zeros(len(k), bool))
    end_row = np.where(ok, exits[j], -1)
    end_t = np.where(ok, mv["t"][end_row], np.nan)
    end_ev = np.where(ok, mv["ev"][end_row], -1)
    ev_type, _ = events(sim)
    end_kind = np.where(ok, ev_type[np.maximum(end_ev, 0)], -1)
    return dict(pid=pid[k], start=mv["t"][k], start_ev=mv["ev"][k], end=end_t, end_ev=end_ev,
                end_kind=end_kind, start_init=mv["init"][k])


def _group(age, n, G):
    return np.minimum(np.floor(age / n), G - 1).astype(np.intp)


def exposure(birth, start, end, n, G):
    a0, a1 = start - birth, end - birth
    E = np.zeros(G)
    for g in range(G):
        lo, hi = g * n, ((g + 1) * n if g < G - 1 else np.inf)
        E[g] = np.clip(np.minimum(a1, hi) - np.maximum(a0, lo), 0.0, None).sum()
    return E


def rates_from_periods(pid, start, end, died_at, sim, n, G, births=None):
    """Death rates (2, G) and fertility rates (G) from periods [start, end] of persons pid.
    died_at: death time for periods that end in an observed death, else NaN.
    births: (mother, time) of births counted, else all births in the record."""
    P = sim.P
    sex = P.view("sex")[pid]
    dob = P.view("dob")[pid]
    E = np.zeros((2, G))
    D = np.zeros((2, G))
    for s in (0, 1):
        k = sex == s
        E[s] = exposure(dob[k], start[k], end[k], n, G)
        dk = k & np.isfinite(died_at)
        D[s] = bincount(_group(died_at[dk] - dob[dk], n, G), minlength=G)
    if births is None:
        births = (np.zeros(0, np.intp), np.zeros(0))
    m, bt = births
    B = bincount(_group(bt - P.view("dob")[m], n, G), minlength=G)
    with np.errstate(divide="ignore", invalid="ignore"):
        return dict(E=E, D=D, B=B, mx=np.where(E > 0, D / E, np.nan),
                    fx=np.where(E[0] > 0, B / E[0], np.nan))


def true_rates(sim, n, G):
    """Rates from the complete record: time lived in the area, deaths there, births there."""
    ep = area_episodes(sim)
    H = sim.horizon
    end = np.where(np.isfinite(ep["end"]), ep["end"], H)
    died = np.where(ep["end_kind"] == S.EV_DEATH, ep["end"], np.nan)
    ev_type, ev_time = events(sim)
    R = np.array(sim.roles, dtype=np.intp).reshape(-1, 3)
    mb = R[(R[:, 2] == S.R_MOTHER)]
    # births in the area: the baby's first period in the area starts at the birth
    mb = mb[np.isin(mb[:, 0], ep["start_ev"][~ep["start_init"]])]
    births = (mb[:, 1], ev_time[mb[:, 0]])
    return rates_from_periods(ep["pid"], ep["start"], end, died, sim, n, G, births)
