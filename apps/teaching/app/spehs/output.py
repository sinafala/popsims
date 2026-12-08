"""SPEHR databases of a SPEHS run: the complete history and what the HDSS recorded.

build_truth     a perfect register: every event, recorded as it happens; affairs,
                pregnancies and infections included, deaths with their true cause.
build_observed  what the HDSS recorded; every recorded event points to the visit that
                recorded it (Observation_Event_ID); deaths carry the verbal autopsy cause;
                HIV tests are events with their result. Affairs, conceptions and infections
                are not observed.

Observation actions sit on the person states, as in the SPEHR 2.0 example databases:
  truth:     an interval starts at the start of the record (people living in the area then),
             at birth in the area, or at in-migration, and stops at death, out-migration or
             the end of the record;
  observed:  an interval starts at birth (a baby born inside one of its mother's observed
             intervals) or at the first observation (enrollment, or the first observation
             after moving in), and stops at a recorded death, a recorded out-migration (its
             reported date) or the last observation.

The teaching app builds both databases in Rust (engines/rust/crates/spehr, the reference since
2026-12-03), which differs from this module where its docs say (fixes 6 to 12). Among them,
since 2026-12-07: its complete history also holds the marriages that ended before the record
began, so that a person widowed or separated before it is formerly married, not never
married. This module writes only the unions current at the start or begun in the record (and
those a birth in the record reveals).
"""

import numpy as np

from . import history as hd
from . import population as S
from .population import bincount
from . import spehr as SP

EV2ET = np.zeros(15, np.int64)
EV2ET[[S.EV_INITIATE, S.EV_BIRTH, S.EV_DEATH, S.EV_WEDDING, S.EV_SEPARATION, S.EV_OUT,
       S.EV_IN, S.EV_OBS, S.EV_AFFAIR_START, S.EV_AFFAIR_END, S.EV_CONCEPTION, S.EV_LOSS,
       S.EV_INFECTION]] = [SP.ET_INITIATE, SP.ET_BIRTH, SP.ET_DEATH, SP.ET_WEDDING,
                           SP.ET_SEPARATION, SP.ET_MOVE, SP.ET_MOVE, SP.ET_OBSERVATION,
                           SP.ET_AFFAIR_START, SP.ET_AFFAIR_END, SP.ET_CONCEPTION, SP.ET_LOSS,
                           SP.ET_INFECTION]

# influence types of people's roles, one per role (births, deaths and moves are handled
# separately)
ROLE_INFLUENCE = {
    (S.EV_BIRTH, S.R_MOTHER): 70, (S.EV_BIRTH, S.R_FATHER): 71,
    (S.EV_DEATH, S.R_SPOUSE_SURVIVES): 21, (S.EV_DEATH, S.R_PARTNER_SURVIVES): 53,
    (S.EV_WEDDING, S.R_WIFE): 72, (S.EV_WEDDING, S.R_HUSBAND): 73,
    (S.EV_WEDDING, S.R_MOVER): 33,
    (S.EV_SEPARATION, S.R_WIFE): 74, (S.EV_SEPARATION, S.R_HUSBAND): 75,
    (S.EV_SEPARATION, S.R_MOVER): 42,
    (S.EV_AFFAIR_START, S.R_PARTNER): 50, (S.EV_AFFAIR_END, S.R_PARTNER): 52,
    (S.EV_CONCEPTION, S.R_PREGNANT): 76, (S.EV_CONCEPTION, S.R_FATHER): 77,
    (S.EV_LOSS, S.R_PREGNANT): 59,
    (S.EV_INFECTION, S.R_INFECTED): 62, (S.EV_INFECTION, S.R_SOURCE): 63,
}
HH_START = {S.EV_WEDDING: 35, S.EV_SEPARATION: 44, S.EV_IN: 26}
HH_STOP = {S.EV_DEATH: 24, S.EV_WEDDING: 36, S.EV_SEPARATION: 45, S.EV_OUT: 27}
HH_JOIN = {S.EV_BIRTH: 19, S.EV_WEDDING: 37, S.EV_IN: 28}
HH_LEAVE = {S.EV_DEATH: 23, S.EV_WEDDING: 38, S.EV_SEPARATION: 46, S.EV_OUT: 29}
RES_START = {S.EV_BIRTH: 20, S.EV_WEDDING: 39, S.EV_SEPARATION: 47, S.EV_IN: 30}
RES_STOP = {S.EV_DEATH: 25, S.EV_WEDDING: 40, S.EV_SEPARATION: 48, S.EV_OUT: 31}
UNION_START = {S.EV_WEDDING: 34, S.EV_AFFAIR_START: 49}
# a birth's union is the conception's: "Birth, conceived in, union" (78) always, and "Birth,
# happens in, union" (18) only while the union is current (build_truth)
UNION_DURING = {S.EV_BIRTH: 78, S.EV_CONCEPTION: 56, S.EV_INFECTION: 64}
UNION_STOP = {S.EV_DEATH: 22, S.EV_SEPARATION: 43, S.EV_AFFAIR_END: 51, S.EV_WEDDING: 69}
PREG_STOP = {S.EV_BIRTH: 57, S.EV_LOSS: 58, S.EV_DEATH: 60}
CAUSE_TEXT = {S.C_AIDS: "AIDS", S.C_OTHER: "Other"}
UNION_TYPE_TEXT = np.array(["marriage", "affair"], dtype=object)
RESULT_TEXT = {1: "positive", 0: "negative", -1: "refused"}


def _by_type(B, events, states, etypes, table, obs_action=SP.O_NONE, obs_event=None):
    for et, itype in table.items():
        k = etypes == et
        if k.any():
            oa = obs_action if np.ndim(obs_action) == 0 else obs_action[k]
            oe = obs_event if obs_event is None or np.ndim(obs_event) == 0 else obs_event[k]
            B.influences(events[k], states[k], itype, oa, oe)


def _first_event(n, idx, ev):
    """For each of n things, the first (lowest) of the events ev of it (idx), -1 if none."""
    big = np.iinfo(np.int64).max
    out = np.full(n, big, np.int64)
    np.minimum.at(out, np.asarray(idx, np.intp), np.asarray(ev, np.int64))
    return np.where(out == big, -1, out)


def _names(prefix, keys):
    return np.array([f"{prefix}{int(k)}" for k in keys], dtype=object)


# ----------------------------------------------------------------------------- truth

def build_truth(sim, start_date="2025-01-01"):
    """SPEHR tables of the complete history (the record from time 0)."""
    B = SP.Builder()
    P, H, U, G = sim.P, sim.H, sim.U, sim.G
    ev_type, ev_time = hd.events(sim)
    R = np.array(sim.roles, dtype=np.int64).reshape(-1, 3)
    r_et = ev_type[R[:, 0]] if len(R) else np.zeros(0, np.intp)

    # engine event k -> Event_ID k + 1; recorded as it happens, except that a newcomer's
    # birth (elsewhere, before arriving) is recorded at the arrival
    n_ev = len(ev_type)
    ev_obs = np.arange(1, n_ev + 1, dtype=np.int64)
    nb = R[(r_et == S.EV_BIRTH) & (R[:, 2] == S.R_CHILD)]
    nb = nb[P.entry[nb[:, 1]] == S.NEWCOMER] if len(nb) else nb
    ni = R[R[:, 2] == S.R_NEWCOMER]
    arrive = np.full(P.n, -1, np.int64)
    arrive[ni[:, 1]] = ni[:, 0]
    ev_obs[nb[:, 0]] = arrive[nb[:, 1]] + 1
    eid = B.events(EV2ET[ev_type], ev_time, ev_obs)
    init = eid[0]
    B.attribute("Event_Texts", init, SP.ET_INITIATE, SP.AT_NAME, "Start of record", init)
    # a complete history holds every HIV infection of its people: with none, the analyses say
    # prevalence 0 and incidence 0, not missing (Sam, 2026-12-08; spec 4.7, 4.8, Q2)
    B.attribute("Event_Texts", init, SP.ET_INITIATE, SP.AT_INFECTIONS, SP.ALL_RECORDED, init)
    place = B.states(SP.ST_PLACE, 1)[0]
    B.influences(init, place, 1)
    B.attribute("State_Texts", place, SP.ST_PLACE, SP.AT_NAME, "Study area", init)
    dk = np.array(sorted(sim.ev_cause), dtype=np.int64)
    if len(dk):
        B.attribute("Event_Texts", eid[dk], SP.ET_DEATH, SP.AT_CAUSE,
                    np.array([CAUSE_TEXT[sim.ev_cause[int(k)]] for k in dk], dtype=object),
                    eid[dk])

    mv = hd.moves(sim)
    ep = hd.area_episodes(sim, mv)

    # persons, and the event at which each entered the record
    pers = hd.record_persons(sim)
    p_state = np.zeros(P.n, np.int64)
    p_state[pers] = B.states(SP.ST_PERSON, len(pers))
    initial = sim.rec0["persons"]
    entry_ev = np.full(P.n, init, np.int64)
    born_here = R[(r_et == S.EV_BIRTH) & (R[:, 2] == S.R_CHILD)]
    born_here = born_here[P.entry[born_here[:, 1]] != S.NEWCOMER]
    entry_ev[born_here[:, 1]] = eid[born_here[:, 0]]
    entry_ev[ni[:, 1]] = eid[ni[:, 0]]
    entry_txt = np.full(P.n, "initial", dtype=object)
    entry_txt[born_here[:, 1]] = "born"
    entry_txt[ni[:, 1]] = "newcomer"
    ps, oe = p_state[pers], entry_ev[pers]
    B.attribute("State_Texts", ps, SP.ST_PERSON, SP.AT_NAME, _names("P", pers), oe)
    B.attribute("State_Numbers", ps, SP.ST_PERSON, SP.AT_SEX, P.sex[pers], oe)
    B.attribute("State_Numbers", ps, SP.ST_PERSON, SP.AT_KEY, pers, oe)
    B.attribute("State_Texts", ps, SP.ST_PERSON, SP.AT_ENTRY, entry_txt[pers], oe)
    B.attribute("State_Numbers", ps, SP.ST_PERSON, SP.AT_SEX_DRIVE, P.sex_drive[pers], oe)
    B.attribute("State_Numbers", ps, SP.ST_PERSON, SP.AT_CIRC, P.circ[pers], oe)

    # enrolled at the start: observation starts for those living in the area
    here0 = sim.rec0["status"][initial] == S.RES
    B.influences(init, p_state[initial], 2, np.where(here0, SP.O_START, SP.O_NONE))
    eb = B.events(SP.ET_BIRTH, P.dob[initial], init)       # births before the record
    B.influences(eb, p_state[initial], 7)
    # and their parents, where the run knows them and they are in the record (as the
    # observed database records them)
    for parent, itype in ((P.mother[initial], 70), (P.father[initial], 71)):
        k = (parent >= 0) & (p_state[np.maximum(parent, 0)] > 0)
        B.influences(eb[k], p_state[parent[k]], itype)

    # births during the record: in the area (observation starts), away or elsewhere
    bh_here = np.isin(born_here[:, 0], ep["start_ev"][~ep["start_init"]])
    B.influences(eid[born_here[:, 0]], p_state[born_here[:, 1]], 7,
                 np.where(bh_here, SP.O_START, SP.O_NONE))
    B.influences(eid[nb[:, 0]], p_state[nb[:, 1]], 7)
    # deaths: observation stops for those living in the area
    d = R[(r_et == S.EV_DEATH) & (R[:, 2] == S.R_DECEASED)]
    in_area = np.isin(d[:, 0], ep["end_ev"][ep["end_kind"] == S.EV_DEATH])
    B.influences(eid[d[:, 0]], p_state[d[:, 1]], 9, np.where(in_area, SP.O_STOP, SP.O_NONE))
    # moves out of and into the area
    mo = R[R[:, 2] == S.R_MIGRANT]
    B.influences(eid[mo[:, 0]], p_state[mo[:, 1]], 11, SP.O_STOP)
    mi = R[(R[:, 2] == S.R_RETURNER) | (R[:, 2] == S.R_NEWCOMER)]
    B.influences(eid[mi[:, 0]], p_state[mi[:, 1]], 10, SP.O_START)
    B.attribute("Event_Texts", eid[mi[:, 0]], SP.ET_MOVE, SP.AT_MOVE_KIND,
                np.where(mi[:, 2] == S.R_RETURNER, "return", "first arrival").astype(object),
                eid[mi[:, 0]])
    for (e_t, role), itype in ROLE_INFLUENCE.items():
        k = (r_et == e_t) & (R[:, 2] == role)
        if k.any():
            B.influences(eid[R[k, 0]], p_state[R[k, 1]], itype)
    # the end of the record: its own event type, so the analyses know it by ID (SPEHS-4)
    end = B.events(SP.ET_END, sim.horizon)[0]
    B.attribute("Event_Texts", end, SP.ET_END, SP.AT_NAME, "End of record", end)
    B.influences(end, p_state[ep["pid"][np.isnan(ep["end"])]], 79, SP.O_STOP)

    # households
    hhs = hd.record_households(sim)
    h_state = np.zeros(H.n, np.int64)
    h_state[hhs] = B.states(SP.ST_HOUSEHOLD, len(hhs))
    sev = H.start_ev[hhs]
    h_oe = np.where(sev >= 0, eid[np.maximum(sev, 0)], init)
    B.attribute("State_Texts", h_state[hhs], SP.ST_HOUSEHOLD, SP.AT_NAME, _names("H", hhs), h_oe)
    B.attribute("State_Numbers", h_state[hhs], SP.ST_HOUSEHOLD, SP.AT_KEY, hhs, h_oe)
    B.influences(init, h_state[hhs[sev < 0]], 3)
    k = sev >= 0
    _by_type(B, eid[sev[k]], h_state[hhs[k]], ev_type[sev[k]], HH_START)
    eev = H.end_ev[hhs]
    k = eev >= 0
    _by_type(B, eid[eev[k]], h_state[hhs[k]], ev_type[eev[k]], HH_STOP)
    M = np.array(sim.moves, dtype=np.int64).reshape(-1, 4)
    if len(M):
        ev, frm, to = M[:, 0], M[:, 2], M[:, 3]
        lv = (frm >= 0) & (H.end_ev[np.maximum(frm, 0)] != ev)
        pairs = np.unique(np.stack([ev[lv], frm[lv]], 1), axis=0)
        if len(pairs):
            _by_type(B, eid[pairs[:, 0]], h_state[pairs[:, 1]], ev_type[pairs[:, 0]], HH_LEAVE)
        jn = (to >= 0) & (H.start_ev[np.maximum(to, 0)] != ev)
        pairs = np.unique(np.stack([ev[jn], to[jn]], 1), axis=0)
        if len(pairs):
            _by_type(B, eid[pairs[:, 0]], h_state[pairs[:, 1]], ev_type[pairs[:, 0]], HH_JOIN)

    # partnerships: those current at the start or begun in the record, and those known only
    # from a birth in the record (they ended before it began; the child was conceived in it)
    UE = np.array(sim.uevents, dtype=np.int64).reshape(-1, 3)
    is_birth = (UE[:, 2] == 1) & (ev_type[UE[:, 0]] == S.EV_BIRTH)
    bu = UE[is_birth]
    first_birth = _first_event(U.n, bu[:, 1], bu[:, 0])
    stop_ev = _first_event(U.n, UE[UE[:, 2] == 2, 1], UE[UE[:, 2] == 2, 0])
    in0 = np.zeros(U.n, bool)
    in0[sim.rec0["unions"]] = True
    uns = np.union1d(hd.record_unions(sim), np.flatnonzero(first_birth >= 0))
    u_state = np.zeros(U.n, np.int64)
    u_state[uns] = B.states(SP.ST_UNION, len(uns))
    use = U.start_ev[uns]
    # recorded at its start, at the record's start, or at the first birth that reveals it
    u_oe = np.where(use >= 0, eid[np.maximum(use, 0)],
                    np.where(in0[uns], init, eid[np.maximum(first_birth[uns], 0)]))
    B.attribute("State_Texts", u_state[uns], SP.ST_UNION, SP.AT_NAME, _names("U", uns), u_oe)
    B.attribute("State_Numbers", u_state[uns], SP.ST_UNION, SP.AT_KEY, uns, u_oe)
    B.attribute("State_Texts", u_state[uns], SP.ST_UNION, SP.AT_UNION_TYPE,
                UNION_TYPE_TEXT[U.type[uns]], u_oe)
    # a partner of a union known only from a birth may not be in the record (a father who died
    # before it began): only partners in the record are members
    marr = U.type[uns] == S.MARRIAGE
    for sel, (mf, mm) in ((marr, (SP.M_WIFE, SP.M_HUSBAND)), (~marr, (SP.M_AFFAIR,
                                                                      SP.M_AFFAIR))):
        for partner, mtype in ((U.female, mf), (U.male, mm)):
            k = sel & (p_state[partner[uns]] > 0)
            B.memberships(mtype, u_state[uns[k]], u_state[uns[k]], p_state[partner[uns[k]]],
                          u_oe[k])
    old = uns[in0[uns]]
    B.influences(init, u_state[old], 14)
    for utype, et, itype, wife, husband in ((S.MARRIAGE, SP.ET_WEDDING, 34, 72, 73),
                                            (S.AFFAIR, SP.ET_AFFAIR_START, 49, 50, 50)):
        o = old[U.type[old] == utype]
        e0 = B.events(et, U.start[o], init)          # started before the record
        B.influences(e0, u_state[o], itype)
        B.influences(e0, p_state[U.female[o]], wife)
        B.influences(e0, p_state[U.male[o]], husband)
    if len(UE):
        for action, table in ((0, UNION_START), (1, UNION_DURING), (2, UNION_STOP)):
            k = UE[:, 2] == action
            _by_type(B, eid[UE[k, 0]], u_state[UE[k, 1]], ev_type[UE[k, 0]], table)
        # "Birth, happens in, union" (18): only when the union is current at the birth, that
        # is, it was current at the start or began in the record, and has not stopped before
        u, e = bu[:, 1], bu[:, 0]
        cur = (in0[u] | (U.start_ev[u] >= 0)) & ((stop_ev[u] < 0) | (stop_ev[u] > e))
        _by_type(B, eid[e[cur]], u_state[u[cur]], ev_type[e[cur]], {S.EV_BIRTH: 18})

    # residences (household memberships)
    rs = hd.residences(sim, mv)
    r_state = B.states(SP.ST_RESIDENCE, len(rs["pid"]))
    r_oe = np.where(rs["start_init"], init, eid[rs["start_ev"]])
    B.memberships(SP.M_RESIDENCE, h_state[rs["hh"]], r_state, p_state[rs["pid"]], r_oe)
    k = rs["start_init"]
    B.influences(init, r_state[k], 15)
    k = ~rs["start_init"]
    _by_type(B, eid[rs["start_ev"][k]], r_state[k], ev_type[rs["start_ev"][k]], RES_START)
    k = rs["end_ev"] >= 0
    _by_type(B, eid[rs["end_ev"][k]], r_state[k], ev_type[rs["end_ev"][k]], RES_STOP)

    # pregnancies
    g0 = sim.rec0["pregnancies"]
    gl = np.array([g for e, g, a in sim.ev_pregnancy if a == 0], dtype=np.int64)
    gs = np.union1d(g0, gl).astype(np.int64)
    g_state = np.zeros(max(G.n, 1), np.int64)
    g_state[gs] = B.states(SP.ST_PREGNANCY, len(gs))
    B.influences(init, g_state[g0], 67)
    EP = np.array(sim.ev_pregnancy, dtype=np.int64).reshape(-1, 3)
    if len(EP):
        k = EP[:, 2] == 0
        B.influences(eid[EP[k, 0]], g_state[EP[k, 1]], 54)
        k = EP[:, 2] == 2
        _by_type(B, eid[EP[k, 0]], g_state[EP[k, 1]], ev_type[EP[k, 0]], PREG_STOP)

    # infections: one state per infection event, and for people infected at the start
    inf_ev = R[(r_et == S.EV_INFECTION) & (R[:, 2] == S.R_INFECTED)]
    h0 = sim.rec0["hiv"]
    i_state0 = B.states(SP.ST_INFECTION, len(h0))
    B.influences(init, i_state0, 68)
    e0 = B.events(SP.ET_INFECTION, P.doi[h0], init)
    B.influences(e0, i_state0, 61)
    B.influences(e0, p_state[h0], 62)
    i_state = B.states(SP.ST_INFECTION, len(inf_ev))
    B.influences(eid[inf_ev[:, 0]], i_state, 61)
    last = {int(q): int(s) for q, s in zip(h0, i_state0)}
    for (_e, q, _), s in zip(inf_ev, i_state):
        last[int(q)] = int(s)
    for e, q in d[:, :2]:
        if int(q) in last:
            B.influences(eid[e], last[int(q)], 65)

    tables = B.tables(start_date)
    return tables, dict(person_state=p_state, household_state=h_state, union_state=u_state)


# ----------------------------------------------------------------------------- observed

def _first_obs_in(o_key, o_pid, o_t, BIG, who, t_from, t_to):
    """Index of the first observation of person `who` in [t_from, t_to), or -1."""
    j = np.searchsorted(o_key, who * BIG + t_from, side="left")
    ok = j < len(o_key)
    jj = np.minimum(j, max(len(o_key) - 1, 0))
    if len(o_key):
        ok &= (o_pid[jj] == who) & (o_t[jj] < t_to)
    return np.where(ok, jj, -1)


def build_observed(sim, ob, start_date="2025-01-01"):
    """SPEHR tables of what the HDSS recorded, plus A_Rounds."""
    B = SP.Builder()
    P, U = sim.P, sim.U
    Hz = ob["horizon"]
    BIG = Hz + 400.0
    vis, obs, ep, per = ob["visits"], ob["obs"], ob["episodes"], ob["periods"]

    init = B.events(SP.ET_INITIATE, 0.0)[0]
    B.attribute("Event_Texts", init, SP.ET_INITIATE, SP.AT_NAME, "Start of HDSS", init)
    place = B.states(SP.ST_PLACE, 1)[0]
    B.influences(init, place, 1)
    B.attribute("State_Texts", place, SP.ST_PLACE, SP.AT_NAME, "Study area", init)

    v_eid = B.events(SP.ET_OBSERVATION, vis["t"])
    B.attribute("Event_Numbers", v_eid, SP.ET_OBSERVATION, SP.AT_ROUND, vis["round"], v_eid)
    B.attribute("Event_Numbers", v_eid, SP.ET_OBSERVATION, SP.AT_FOUND,
                vis["found"].astype(np.int64), v_eid)

    fv = np.flatnonzero(vis["found"])
    fh, first_fv = np.unique(vis["hh"][fv], return_index=True)
    h_state = np.zeros(sim.H.n, np.int64)
    h_state[fh] = B.states(SP.ST_HOUSEHOLD, len(fh))
    h_oe = v_eid[fv[first_fv]]
    B.attribute("State_Texts", h_state[fh], SP.ST_HOUSEHOLD, SP.AT_NAME, _names("H", fh), h_oe)
    B.attribute("State_Numbers", h_state[fh], SP.ST_HOUSEHOLD, SP.AT_KEY, fh, h_oe)
    B.influences(v_eid[fv], h_state[vis["hh"][fv]], 6, SP.O_STOPSTART)
    mv_ = np.flatnonzero(~vis["found"] & (h_state[vis["hh"]] > 0))
    B.influences(v_eid[mv_], h_state[vis["hh"][mv_]], 17)

    first_p = np.flatnonzero(np.r_[True, per["pid"][1:] != per["pid"][:-1]])
    reg = per["pid"][first_p]
    fe = per["first_ep"][first_p]
    reg_v = np.where(per["from_birth"][first_p], ep["report_v"][fe], ep["first_v"][fe])
    p_state = np.zeros(P.n, np.int64)
    p_state[reg] = B.states(SP.ST_PERSON, len(reg))
    ps, oe = p_state[reg], v_eid[reg_v]
    B.attribute("State_Texts", ps, SP.ST_PERSON, SP.AT_NAME, _names("P", reg), oe)
    B.attribute("State_Numbers", ps, SP.ST_PERSON, SP.AT_SEX, P.sex[reg], oe)
    B.attribute("State_Numbers", ps, SP.ST_PERSON, SP.AT_KEY, reg, oe)

    fb = per["from_birth"][first_p]
    eb = B.events(SP.ET_BIRTH, P.dob[reg], oe)
    B.influences(eb, ps, 7, np.where(fb, SP.O_START, SP.O_NONE))
    for parent, itype in ((P.mother[reg], 70), (P.father[reg], 71)):
        k = (parent >= 0) & (p_state[np.maximum(parent, 0)] > 0)
        B.influences(eb[k], p_state[parent[k]], itype)

    n_all = int(ep["period"].max()) + 1 if len(ep["period"]) else 0
    row_of = np.full(n_all, -1, np.intp)
    row_of[ep["period"][per["first_ep"]]] = np.arange(len(per["pid"]))
    o_row = row_of[ep["period"][obs["ep"]]] if len(obs["ep"]) else np.zeros(0, np.intp)
    first = np.ones(len(o_row), bool)
    first[1:] = o_row[1:] != o_row[:-1]
    last = np.ones(len(o_row), bool)
    last[:-1] = first[1:]
    oa = np.full(len(o_row), SP.O_STOPSTART)
    o_fb = per["from_birth"][o_row] if len(o_row) else np.zeros(0, bool)
    ends_here = per["stop_kind"][o_row] == S.EV_OBS if len(o_row) else np.zeros(0, bool)
    oa[last & ends_here] = SP.O_STOP
    oa[first & ~o_fb] = SP.O_START
    e = v_eid[obs["visit"]]
    B.influences(e, p_state[obs["pid"]], 5, oa, e)

    # deaths (with the verbal autopsy cause) and departures, at their dates
    death_event = {}
    for flag, et, itype in ((per["death"], SP.ET_DEATH, 9), (per["out"], SP.ET_MOVE, 11)):
        k = np.flatnonzero(flag)
        rv = v_eid[per["stop_v"][k]]
        ed = B.events(et, per["end"][k], rv)
        B.influences(ed, p_state[per["pid"][k]], itype, SP.O_STOP, rv)
        if et == SP.ET_DEATH:
            death_event = dict(zip(per["pid"][k].tolist(), ed.tolist()))
            va = ob["va"]
            done = va["done"]
            B.attribute("Event_Texts", ed[done], SP.ET_DEATH, SP.AT_VA, va["cause"][done],
                        rv[done])

    k = np.flatnonzero((per["start_kind"] == S.EV_IN) & ~per["from_birth"])
    a_ep = per["first_ep"][k]
    a_vis = v_eid[ep["first_v"][a_ep]]
    ea = B.events(SP.ET_MOVE, ep["start"][a_ep], a_vis)
    B.influences(ea, p_state[per["pid"][k]], 10, SP.O_NONE, a_vis)
    rank = _rank_within(per["pid"])[k]
    B.attribute("Event_Texts", ea, SP.ET_MOVE, SP.AT_MOVE_KIND,
                np.where(rank > 1, "return", "first arrival").astype(object), a_vis)

    # HIV tests
    ts = ob["tests"]
    if len(ts["pid"]):
        tv = v_eid[ts["visit"]]
        et_ = B.events(SP.ET_TEST, ts["t"], tv)
        B.influences(et_, p_state[ts["pid"]], 66, SP.O_NONE, tv)
        B.attribute("Event_Texts", et_, SP.ET_TEST, SP.AT_RESULT,
                    np.array([RESULT_TEXT[int(r)] for r in ts["result"]], dtype=object), tv)

    # marriages (affairs are not observed): recorded when a spouse is observed
    o_key = obs["pid"] * BIG + obs["t"]
    uns = hd.record_unions(sim)
    uns = uns[U.type[uns] == S.MARRIAGE]
    w, h = U.female[uns], U.male[uns]
    us, ue = U.start[uns], U.end[uns]
    ue_ = np.where(np.isfinite(ue), ue, Hz)
    jw = _first_obs_in(o_key, obs["pid"], obs["t"], BIG, w, np.maximum(us, 0), ue_)
    jh = _first_obs_in(o_key, obs["pid"], obs["t"], BIG, h, np.maximum(us, 0), ue_)
    tw = np.where(jw >= 0, obs["t"][np.maximum(jw, 0)], np.inf)
    th = np.where(jh >= 0, obs["t"][np.maximum(jh, 0)], np.inf)
    seen = np.isfinite(np.minimum(tw, th))
    jfirst = np.where(tw <= th, jw, jh)[seen]
    u_ok = uns[seen]
    u_state = np.zeros(U.n, np.int64)
    u_state[u_ok] = B.states(SP.ST_UNION, len(u_ok))
    rv = v_eid[obs["visit"][jfirst]]
    B.attribute("State_Texts", u_state[u_ok], SP.ST_UNION, SP.AT_NAME, _names("U", u_ok), rv)
    B.attribute("State_Numbers", u_state[u_ok], SP.ST_UNION, SP.AT_KEY, u_ok, rv)
    B.attribute("State_Texts", u_state[u_ok], SP.ST_UNION, SP.AT_UNION_TYPE, "marriage", rv)
    ew = B.events(SP.ET_WEDDING, U.start[u_ok], rv)
    B.influences(ew, u_state[u_ok], 34, SP.O_NONE, rv)
    for spouse, mtype, itype in ((U.female[u_ok], SP.M_WIFE, 72),
                                 (U.male[u_ok], SP.M_HUSBAND, 73)):
        k = p_state[spouse] > 0
        B.influences(ew[k], p_state[spouse[k]], itype, SP.O_NONE, rv[k])
        B.memberships(mtype, u_state[u_ok[k]], u_state[u_ok[k]], p_state[spouse[k]], rv[k])
    sep = np.flatnonzero(U.end_type[u_ok] == S.SEPARATED)
    us_ = u_ok[sep]
    t_sep = U.end[us_]
    jw = _first_obs_in(o_key, obs["pid"], obs["t"], BIG, U.female[us_], t_sep, Hz + 1)
    jh = _first_obs_in(o_key, obs["pid"], obs["t"], BIG, U.male[us_], t_sep, Hz + 1)
    tw = np.where(jw >= 0, obs["t"][np.maximum(jw, 0)], np.inf)
    th = np.where(jh >= 0, obs["t"][np.maximum(jh, 0)], np.inf)
    k = np.isfinite(np.minimum(tw, th))
    jj = np.where(tw <= th, jw, jh)[k]
    rv = v_eid[obs["visit"][jj]]
    es = B.events(SP.ET_SEPARATION, t_sep[k], rv)
    B.influences(es, u_state[us_[k]], 43, SP.O_NONE, rv)
    for spouse, itype in ((U.female[us_[k]], 74), (U.male[us_[k]], 75)):
        kk = p_state[spouse] > 0
        B.influences(es[kk], p_state[spouse[kk]], itype, SP.O_NONE, rv[kk])
    died_u = np.flatnonzero(np.isin(U.end_type[u_ok], [S.FEMALE_DIED, S.MALE_DIED]))
    for u in u_ok[died_u]:
        dead = U.female[u] if U.end_type[u] == S.FEMALE_DIED else U.male[u]
        if int(dead) in death_event:
            B.influences(death_event[int(dead)], u_state[u], 22)

    if len(obs["res"]):
        order = np.lexsort((obs["t"], obs["res"]))
        rr = obs["res"][order]
        f = np.ones(len(rr), bool)
        f[1:] = rr[1:] != rr[:-1]
        lst = np.append(f[1:], True)
        rs = ob["residences"]
        ids = rr[f]
        r_state = B.states(SP.ST_RESIDENCE, len(ids))
        ef = v_eid[obs["visit"][order][f]]
        el = v_eid[obs["visit"][order][lst]]
        B.memberships(SP.M_RESIDENCE, h_state[rs["hh"][ids]], r_state, p_state[rs["pid"][ids]],
                      ef)
        B.influences(ef, r_state, 16, SP.O_START, ef)
        one = ef == el
        B.influences(el[~one], r_state[~one], 16, SP.O_STOP, el[~one])

    rsum = rounds_table(ob)
    tsf = SP.timestamps
    extra = {"A_Rounds": {"Round": rsum["round"],
                          "Start_Timestamp": tsf(rsum["start"], start_date),
                          "End_Timestamp": tsf(rsum["end"], start_date),
                          "Found_Rate": rsum["found_rate"],
                          "Households_Visited": rsum["households_visited"],
                          "Households_Found": rsum["households_found"],
                          "People_Observed": rsum["people_observed"],
                          "Tests_Offered": rsum["tests_offered"],
                          "Tests_Done": rsum["tests_done"]}}
    return B.tables(start_date, extra), dict(person_state=p_state, household_state=h_state,
                                             union_state=u_state)


def _rank_within(pid):
    pid = np.asarray(pid)
    first = np.ones(len(pid), bool)
    first[1:] = pid[1:] != pid[:-1]
    idx = np.arange(len(pid))
    start = np.maximum.accumulate(np.where(first, idx, 0))
    return (idx - start + 1).astype(np.int64)


def rounds_table(ob):
    v = ob["visits"]
    R = len(ob["p_round"])
    ts = ob["tests"]
    tr = v["round"][ts["visit"]] if len(ts["visit"]) else np.zeros(0, np.intp)
    return dict(round=np.arange(R), start=np.arange(R) * ob["cycle"],
                end=np.arange(R) * ob["cycle"] + ob["fieldwork"], found_rate=ob["p_round"],
                households_visited=bincount(v["round"], minlength=R)[:R],
                households_found=bincount(v["round"][v["found"]], minlength=R)[:R],
                people_observed=bincount(v["round"][ob["obs"]["visit"]], minlength=R)[:R],
                tests_offered=bincount(tr, minlength=R)[:R],
                tests_done=bincount(tr[ts["result"] >= 0], minlength=R)[:R])
