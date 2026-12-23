"""REFERENCE ONLY (the Python the app used before the Rust port, kept for the tests): the adapter's `_build`, which turned a finished Rust SPEHS run into the Python engine's record, now the `population` crate (engines/rust/crates/population) through `spehs_rs.spehs.Run.population()`.

Copied unchanged from apps/teaching/app/popsims/spehs_rust.py (commit aba3bae): `_build`, its helpers
`_rows`, `_first` and `_at`, and the engine's event kinds and union end codes. One addition
since (2026-12-07): `earlier`, the marriages that ended before the record of which one partner
died before the run (the `population` crate's `Earlier`), in numpy as the rest; another
(2026-12-23): `lost_mothers` (its `LostMothers`). The codes of the
Python engine and the tables' fields are the adapter's (unchanged). `_build(obj, run)` sets on
`obj` every attribute `spehs_rust.RustPopulation` has from the run (P, U, H, G, the event log and
its lists, rec0, series, ...); tests/test_spehs_adapter_rust.py compares them with the Rust's.
"""

import numpy as np

from popsims.spehs_rust import (AFFAIR, BECAME_MARRIAGE, BORN, DEAD, EV_AFFAIR_END, EV_AFFAIR_START,
                        EV_BIRTH, EV_DEATH, EV_IN, EV_INFECTION, EV_INITIATE, EV_LOSS,
                        EV_OUT, EV_SEPARATION, EV_WEDDING, EV_CONCEPTION, F_CONC_BIRTH,
                        F_CONC_MISC, F_INIT, FEMALE_DIED, G_FIELDS, H_FIELDS, INITIAL,
                        MALE_DIED, MARRIAGE, P_FIELDS, R_CHILD, R_DECEASED, R_FATHER, R_HUSBAND,
                        R_INFECTED, R_MIGRANT, R_MOTHER, R_MOVER, R_NEWCOMER, R_PARTNER,
                        R_PARTNER_SURVIVES, R_PREGNANT, R_RETURNER, R_SOURCE,
                        R_SPOUSE_SURVIVES, R_WIFE, SEPARATED, U_FIELDS, Table)

# Rust event kinds (CONTRACT-households.md section 7) and union end codes (tblAUnions)
(K_OUT, K_RETURN, K_NEWCOMER, K_DEATH, K_WEDDING, K_AFFAIR, K_SEPARATION, K_CONCEPTION,
 K_MISCARRIAGE, K_BIRTH, K_TRANSMISSION, K_RANDOM) = range(1, 13)
RU_SEPARATED, RU_PARTNER_DIED, RU_AFFAIR_ENDED = 0, 1, 2
KIND_EV = np.array([0, EV_OUT, EV_IN, EV_IN, EV_DEATH, EV_WEDDING, EV_AFFAIR_START,
                    EV_SEPARATION, EV_CONCEPTION, EV_LOSS, EV_BIRTH, EV_INFECTION, EV_INFECTION],
                   np.intp)


def _rows(sorted_ids, ids):
    """Rows of `ids` (0 = none) in the ascending `sorted_ids`; -1 where absent."""
    ids = np.asarray(ids, np.int64)
    if not len(sorted_ids):
        return np.full(ids.shape, -1, np.intp)
    j = np.minimum(np.searchsorted(sorted_ids, ids), len(sorted_ids) - 1)
    return np.where((ids > 0) & (sorted_ids[j] == ids), j, -1).astype(np.intp)


def _first(keys, vals, n):
    """For each key in 0..n-1, the value at its first occurrence (keys < 0 ignored); -1."""
    out = np.full(n, -1, np.intp)
    ok = keys >= 0
    u, i = np.unique(keys[ok], return_index=True)
    out[u] = np.asarray(vals)[ok][i]
    return out


def _at(a, idx, fill=-1):
    """a[idx] where idx >= 0, else fill."""
    idx = np.asarray(idx)
    if not len(a):
        return np.full(idx.shape, fill)
    return np.where(idx >= 0, a[np.maximum(idx, 0)], fill)


def _build(self, run):
    T = run.tables()
    L, UN, PG, FE, E, HH, MV = (T[k] for k in ("lives", "unions", "pregnancies",
                                               "fertility_events", "events", "households",
                                               "moves"))
    t0, rs = int(run.t0), int(run.record_start)

    def yr(m):
        return (np.asarray(m, float) - rs) / 12.0

    def mid(m):
        return (np.asarray(m, float) + 0.5 - rs) / 12.0

    # ------------------------------------------------------------------ events (Rust rows)
    kind, month = E["kind"], E["month"]
    etime = yr(E["time"])
    nE = len(kind)
    if not np.array_equal(E["id"], np.arange(1, nE + 1)) or np.any(np.diff(month) < 0):
        raise ValueError("the Rust event log is not numbered 1.. in month order")
    first_rec = int(np.searchsorted(month, rs))       # rows >= first_rec are in the record

    # ------------------------------------------------------------------ lives
    lid = L["id"]
    nL = len(lid)
    keep = (L["entry"] != INITIAL) | np.isnan(L["dod"]) | (L["dod"] >= t0)
    kept = np.flatnonzero(keep)
    row2p = np.full(nL, -1, np.intp)
    row2p[kept] = np.arange(len(kept))

    def person(ids):
        return _at(row2p, _rows(lid, ids))

    life_row = _rows(lid, E["life"])
    other_row = _rows(lid, E["other"])
    kb = np.flatnonzero(kind == K_BIRTH)
    birth_k = _first(life_row[kb], kb, nL)
    kd = np.flatnonzero(kind == K_DEATH)
    death_k = _first(life_row[kd], kd, nL)

    # each infected life's infection: its event in the month of its doi from its infector
    ki = np.flatnonzero((kind == K_TRANSMISSION) | (kind == K_RANDOM))
    r_i = life_row[ki]
    same = (r_i >= 0) & (month[ki] == _at(L["doi"], r_i, np.nan))
    match = np.where(kind[ki] == K_TRANSMISSION,
                     E["other"][ki] == _at(L["infected_by"], r_i, -1),
                     _at(L["infected_by"], r_i, -1) == 0)
    c = np.flatnonzero(same)
    o = c[np.lexsort((ki[c], ~match[c], r_i[c]))]
    inf_k = _first(r_i[o], ki[o], nL)
    real_inf = np.zeros(nE, bool)
    real_inf[inf_k[inf_k >= 0]] = True
    has_doi = ~np.isnan(L["doi"])
    vertical = (has_doi & (inf_k < 0) & (L["entry"] == BORN) & (L["doi"] == L["dob"])
                & (birth_k >= 0))
    vert_birth = np.zeros(nE, bool)
    vert_birth[birth_k[vertical]] = True
    # phantom conceptions (Access, v0.0-v0.1): by a woman after her death that month
    kc = np.flatnonzero(kind == K_CONCEPTION)
    dk = _at(death_k, life_row[kc])
    phantom = np.zeros(nE, bool)
    phantom[kc[(dk >= 0) & (dk < kc)]] = True
    kc = kc[~phantom[kc]]

    # ------------------------------------------------------------------ the Python log
    cnt = (np.arange(nE) >= first_rec).astype(np.intp)
    dup_inf = ((kind == K_TRANSMISSION) | (kind == K_RANDOM)) & ~real_inf
    self.omitted = {"transmissions to the infected": int((cnt.astype(bool) & dup_inf).sum()),
                    "conceptions after death": int((cnt.astype(bool) & phantom).sum())}
    cnt[dup_inf | phantom] = 0
    cnt[(cnt > 0) & ((kind == K_NEWCOMER) | vert_birth)] = 2
    py_first = 1 + np.cumsum(cnt) - cnt
    py = np.where(cnt > 0, py_first + (kind == K_NEWCOMER), -1)    # newcomer: its EV_IN
    nP = 1 + int(cnt.sum())

    # lives' dates
    dob = mid(L["dob"])
    ok = birth_k >= 0
    dob[ok] = etime[birth_k[ok]]
    dod = mid(L["dod"])
    ok = death_k >= 0
    dod[ok] = etime[death_k[ok]]
    doi = np.full(nL, np.nan)
    ok = inf_k >= 0
    doi[ok] = etime[inf_k[ok]]
    doi[vertical] = etime[birth_k[vertical]]
    noev = has_doi & (inf_k < 0) & ~vertical
    doi[noev] = np.where(L["doi"][noev] >= rs, 0.0, mid(L["doi"][noev]))

    # unions
    uid = UN["id"]
    nU = len(uid)
    fr, mr = _rows(lid, UN["female"]), _rows(lid, UN["male"])
    fem, mal = _at(row2p, fr), _at(row2p, mr)
    ukept = np.flatnonzero((fem >= 0) & (mal >= 0))
    urow2u = np.full(nU, -1, np.intp)
    urow2u[ukept] = np.arange(len(ukept))
    union_row = _rows(uid, E["union"])

    ev_type = np.zeros(nP, np.intp)
    ev_time = np.zeros(nP)
    ev_type[0] = EV_INITIATE
    k1 = np.flatnonzero(cnt > 0)
    et = KIND_EV[kind[k1]]
    sep = kind[k1] == K_SEPARATION
    et[sep] = np.where(_at(UN["kind"], union_row[k1[sep]]) == AFFAIR, EV_AFFAIR_END,
                       EV_SEPARATION)
    ev_type[py[k1]] = et
    ev_time[py[k1]] = etime[k1]
    kn = k1[kind[k1] == K_NEWCOMER]                  # born elsewhere, before arriving
    ev_type[py_first[kn]] = EV_BIRTH
    ev_time[py_first[kn]] = dob[life_row[kn]]
    kv = k1[vert_birth[k1]]                          # infected at birth
    ev_type[py_first[kv] + 1] = EV_INFECTION
    ev_time[py_first[kv] + 1] = etime[kv]

    # ------------------------------------------------------------------ unions
    ks = np.flatnonzero((kind == K_WEDDING) | (kind == K_AFFAIR))
    ustart_k = _first(union_row[ks], ks, nU)
    ksep = np.flatnonzero(kind == K_SEPARATION)
    usep_k = _first(union_row[ksep], ksep, nU)
    dos = UN["dos"]
    end_ev_code = UN["end_event"]
    # a death ends the union: the first death of the two partners in the month it ended
    big = nE + 1
    dkf, dkm = _at(death_k, fr), _at(death_k, mr)
    cf = np.where((dkf >= 0) & (_at(month, dkf) == dos), dkf, big)
    cm = np.where((dkm >= 0) & (_at(month, dkm) == dos), dkm, big)
    by_death = (end_ev_code == RU_PARTNER_DIED) & (np.minimum(cf, cm) < big)
    uend_k = np.where(usep_k >= 0, usep_k, np.where(by_death, np.minimum(cf, cm), -1))
    female_died = np.where(by_death, cf <= cm, _at(L["dod"], fr, np.nan) == dos)
    # A2: an affair closed by the couple's wedding (no separation event)
    a2 = np.flatnonzero((end_ev_code == RU_AFFAIR_ENDED) & (usep_k < 0) & ~np.isnan(dos)
                        & (dos >= t0))
    a2_k = np.full(nU, -1, np.intp)
    if len(a2):
        kw = np.flatnonzero(kind == K_WEDDING)
        wed = {(int(a), int(b), int(m)): int(k) for a, b, m, k in
               zip(E["life"][kw], E["other"][kw], month[kw], kw)}
        a2_k[a2] = [wed.get((int(UN["female"][j]), int(UN["male"][j]), int(dos[j])), -1)
                    for j in a2]
        uend_k = np.where(a2_k >= 0, a2_k, uend_k)
    ended = ~np.isnan(dos)
    end_type = np.full(nU, -1, np.int8)
    end_type[ended] = SEPARATED
    died = ended & (end_ev_code == RU_PARTNER_DIED)
    end_type[died] = np.where(female_died[died], FEMALE_DIED, MALE_DIED)
    end_type[a2_k >= 0] = BECAME_MARRIAGE
    ustart = mid(UN["dou"])
    ok = ustart_k >= 0
    ustart[ok] = etime[ustart_k[ok]]
    uend = mid(dos)
    ok = uend_k >= 0
    uend[ok] = etime[uend_k[ok]]
    # children of each union, and each life's parents' union
    pu_row = _rows(uid, _at(PG["union"], _rows(PG["id"], L["pregnancy"]), 0))
    nkids = np.bincount(pu_row[pu_row >= 0], minlength=nU)
    U = Table(U_FIELDS, {
        "female": fem[ukept], "male": mal[ukept], "type": UN["kind"][ukept],
        "start": ustart[ukept], "end": uend[ukept], "end_type": end_type[ukept],
        "nkids": nkids[ukept], "start_ev": _at(py, ustart_k[ukept]),
        "end_ev": _at(py, uend_k[ukept]), "acts": np.zeros(len(ukept))})

    # Not in the app's old `_build` (added 2026-12-07 with the `population` crate's `Earlier`):
    # the marriages that ended before the record with one partner kept (the other died before
    # the run), which are no rows of U
    one = np.flatnonzero((UN["kind"] == MARRIAGE) & ((fem >= 0) != (mal >= 0)) & (dos < rs))
    self.earlier = {
        "person": np.maximum(fem[one], mal[one]).astype(np.intp),
        "partner_id": np.where(fem[one] >= 0, UN["male"][one], UN["female"][one]).astype(np.int64),
        "start": ustart[one], "end": uend[one], "end_type": end_type[one]}

    def union(ids):
        return _at(urow2u, _rows(uid, ids))

    # ------------------------------------------------------------------ roles, union events
    roles, uev = [], []          # chunks of (event, seq, person, role) / (event, seq, union, act)

    def add(chunks, ev, seq, who, what):
        ev = np.asarray(ev, np.intp)
        chunks.append(np.stack(np.broadcast_arrays(ev, np.asarray(seq, np.intp),
                                                   np.asarray(who, np.intp),
                                                   np.asarray(what, np.intp)), 1)
                      .reshape(-1, 4))

    pl, po = _at(row2p, life_row), _at(row2p, other_row)
    ur = _at(urow2u, union_row)
    for k_, r_ in ((K_OUT, R_MIGRANT), (K_RETURN, R_RETURNER), (K_DEATH, R_DECEASED),
                   (K_MISCARRIAGE, R_PREGNANT)):
        k = k1[kind[k1] == k_]
        add(roles, py[k], 0, pl[k], r_)
    add(roles, py_first[kn], 0, pl[kn], R_CHILD)
    add(roles, py[kn], 0, pl[kn], R_NEWCOMER)
    k = k1[kind[k1] == K_WEDDING]
    add(roles, py[k], 0, pl[k], R_WIFE)
    add(roles, py[k], 1, po[k], R_HUSBAND)
    add(uev, py[k], 1, ur[k], 0)
    k = k1[kind[k1] == K_AFFAIR]
    add(roles, py[k], 0, pl[k], R_PARTNER)
    add(roles, py[k], 1, po[k], R_PARTNER)
    add(uev, py[k], 0, ur[k], 0)
    k = k1[kind[k1] == K_SEPARATION]
    aff = ev_type[py[k]] == EV_AFFAIR_END
    add(roles, py[k], 0, pl[k], np.where(aff, R_PARTNER, R_WIFE))
    add(roles, py[k], 1, po[k], np.where(aff, R_PARTNER, R_HUSBAND))
    add(uev, py[k], 0, ur[k], 2)
    k = k1[kind[k1] == K_CONCEPTION]
    add(roles, py[k], 0, pl[k], R_PREGNANT)
    kf = k[po[k] >= 0]
    add(roles, py[kf], 1, po[kf], R_FATHER)
    ku = k[ur[k] >= 0]
    add(uev, py[ku], 0, ur[ku], 1)
    k = k1[kind[k1] == K_BIRTH]
    child = life_row[k]
    add(roles, py[k], 0, pl[k], R_CHILD)
    km = k[po[k] >= 0]
    add(roles, py[km], 1, po[km], R_MOTHER)
    dad = person(L["father"][child])
    add(roles, py[k[dad >= 0]], 2, dad[dad >= 0], R_FATHER)
    cu = _at(urow2u, pu_row[child])
    add(uev, py[k[cu >= 0]], 0, cu[cu >= 0], 1)
    add(roles, py_first[kv] + 1, 0, pl[kv], R_INFECTED)
    add(roles, py_first[kv] + 1, 1, po[kv], R_SOURCE)
    k = k1[(kind[k1] == K_TRANSMISSION) | (kind[k1] == K_RANDOM)]
    add(roles, py[k], 0, pl[k], R_INFECTED)
    ksrc = k[po[k] >= 0]
    add(roles, py[ksrc], 1, po[ksrc], R_SOURCE)
    kt = k[kind[k] == K_TRANSMISSION]
    if len(kt):
        pairs = {}
        for j in ukept:
            pairs.setdefault((int(UN["female"][j]), int(UN["male"][j])), []).append(j)
        tu = []
        for kk in kt:
            a, b, m = int(E["life"][kk]), int(E["other"][kk]), int(month[kk])
            cands = pairs.get((a, b), []) + pairs.get((b, a), [])
            # formed before the month, as the engine's coital acts (2026-12-04)
            cands = [j for j in cands if UN["dou"][j] < m and not dos[j] < m]
            cands.sort(key=lambda j: (dos[j] == m, uid[j]))
            tu.append(urow2u[cands[0]] if cands else -1)
        tu = np.asarray(tu, np.intp)
        add(uev, py[kt[tu >= 0]], 0, tu[tu >= 0], 1)
    # children who move at a wedding or separation
    mk = MV["event"] - 1
    mrec = mk >= first_rec
    mover = mrec & np.isin(kind[np.maximum(mk, 0)], (K_WEDDING, K_SEPARATION))
    mlife = _rows(lid, MV["life"])
    mover &= (mlife != _at(life_row, mk)) & (mlife != _at(other_row, mk))
    mi = np.flatnonzero(mover)
    add(roles, py[mk[mi]], 2 + mi, row2p[mlife[mi]], R_MOVER)
    # unions ended by a death or by the couple's wedding (A2)
    j = ukept[(uend_k[ukept] >= 0) & by_death[ukept]]
    j = j[py[uend_k[j]] >= 0]
    survivor = np.where(female_died[j], mal[j], fem[j])
    add(roles, py[uend_k[j]], 1 + urow2u[j], survivor,
        np.where(UN["kind"][j] == MARRIAGE, R_SPOUSE_SURVIVES, R_PARTNER_SURVIVES))
    add(uev, py[uend_k[j]], 1 + urow2u[j], urow2u[j], 2)
    j = ukept[a2_k[ukept] >= 0]
    j = j[py[a2_k[j]] >= 0]
    add(uev, py[a2_k[j]], 0, urow2u[j], 2)

    # ------------------------------------------------------------------ pregnancies
    ffr = _rows(lid, FE["female"])
    pre = np.flatnonzero((FE["doe"] < t0) & (ffr >= 0))
    o = pre[np.lexsort((FE["id"][pre], FE["doe"][pre], ffr[pre]))][::-1]
    _, i = np.unique(ffr[o], return_index=True)
    last0 = o[i]                                     # each woman's last event before the run
    g0 = last0[np.isin(FE["code"][last0], (F_CONC_BIRTH, F_CONC_MISC)) & keep[ffr[last0]]]
    g0 = g0[np.argsort(row2p[ffr[g0]], kind="stable")]
    g_woman = np.r_[row2p[ffr[g0]], pl[kc]].astype(np.intp)
    g_union = np.r_[union(FE["union"][g0]), ur[kc]].astype(np.intp)
    g_start = np.r_[mid(FE["doe"][g0]), etime[kc]]
    g_start_k = np.r_[np.full(len(g0), -1, np.intp), kc].astype(np.intp)
    nG = len(g_woman)
    g_end = np.full(nG, np.nan)
    g_out = np.full(nG, -1, np.int8)
    g_end_k = np.full(nG, -1, np.intp)
    # each miscarriage or birth ends the woman's latest pregnancy
    kx = np.flatnonzero((kind == K_MISCARRIAGE) | ((kind == K_BIRTH) & (E["other"] > 0)))
    x_woman = np.where(kind[kx] == K_MISCARRIAGE, pl[kx], po[kx])
    W = np.int64(nE + 2)
    gkey = g_woman.astype(np.int64) * W + (g_start_k + 1)
    gord = np.argsort(gkey, kind="stable")
    jx = np.searchsorted(gkey[gord], x_woman.astype(np.int64) * W + (kx + 1)) - 1
    okx = (jx >= 0) & (g_woman[gord[np.maximum(jx, 0)]] == x_woman)
    gx = gord[jx[okx]]
    g_end_k[gx] = kx[okx]
    g_end[gx] = etime[kx[okx]]
    g_out[gx] = np.where(kind[kx[okx]] == K_MISCARRIAGE, 1, 0)
    self.unmatched_pregnancy_ends = int((~okx).sum()) + len(gx) - len(np.unique(gx))
    # a pregnancy still under way when the woman died ends with her death
    gd = np.flatnonzero((g_end_k < 0) & (death_k[kept[g_woman]] >= 0))
    g_end_k[gd] = death_k[kept[g_woman[gd]]]
    g_end[gd] = etime[g_end_k[gd]]
    g_out[gd] = 2
    G = Table(G_FIELDS, {"woman": g_woman, "union": g_union, "start": g_start, "end": g_end,
                         "outcome": g_out, "start_ev": _at(py, g_start_k),
                         "end_ev": _at(py, g_end_k)})
    epg = [np.stack([G.start_ev, np.zeros(nG, np.intp), np.arange(nG)], 1)[G.start_ev >= 0],
           np.stack([G.end_ev, np.full(nG, 2, np.intp), np.arange(nG)], 1)[G.end_ev >= 0]]
    epg = np.concatenate(epg)
    epg = epg[np.lexsort((epg[:, 1], epg[:, 0]))]
    self.ev_pregnancy = [(int(e), int(g), int(a)) for e, a, g in epg]

    # ------------------------------------------------------------------ people
    fert = np.full(nL, F_INIT, np.int8)
    fert_t = np.full(nL, np.nan)
    fert_union = np.full(nL, -1, np.intp)
    allf = np.flatnonzero(ffr >= 0)
    o = allf[np.lexsort((FE["id"][allf], FE["doe"][allf], ffr[allf]))][::-1]
    _, i = np.unique(ffr[o], return_index=True)
    lastf = o[i]
    fert[ffr[lastf]] = FE["code"][lastf]
    fert_t[ffr[lastf]] = mid(FE["doe"][lastf])
    fert_union[ffr[lastf]] = union(FE["union"][lastf])
    preg = np.full(nL, -1, np.intp)
    open_g = np.flatnonzero(np.isnan(g_end))
    preg[kept[g_woman[open_g]]] = open_g
    n_marr = np.zeros(nL, np.int16)
    n_aff = np.zeros(nL, np.int16)
    cur = ukept[np.isnan(dos[ukept])]
    for typ, arr in ((MARRIAGE, n_marr), (AFFAIR, n_aff)):
        cu = cur[UN["kind"][cur] == typ]
        arr += np.bincount(fr[cu], minlength=nL).astype(np.int16)
        arr += np.bincount(mr[cu], minlength=nL).astype(np.int16)
    last_t = np.full(nL, -np.inf)
    for r in (life_row, other_row):
        ok = r >= 0
        np.maximum.at(last_t, r[ok], etime[ok])
    ok = mlife >= 0
    np.maximum.at(last_t, mlife[ok], etime[mk[ok]])
    is_dead = ~np.isnan(L["dod"])
    K = kept
    # Nor in the app's old `_build` (added 2026-12-23, the crate's `LostMothers`): the mothers
    # who died before the record began, by child
    mr = _rows(lid, L["mother"][K])
    c = np.flatnonzero((mr >= 0) & (_at(L["dod"], mr, np.nan) < rs))
    self.lost_mothers = {"child": c.astype(np.intp), "mother": row2p[mr[c]].astype(np.intp),
                         "mother_id": L["mother"][K][c].astype(np.int64), "died": dod[mr[c]]}
    self.P = Table(P_FIELDS, {
        "sex": L["sex"][K], "dob": dob[K], "sex_drive": L["sex_drive"][K],
        "circ": np.zeros(len(K)), "mother": person(L["mother"][K]),
        "father": person(L["father"][K]), "parent_union": _at(urow2u, pu_row[K]),
        "status": np.where(is_dead, DEAD, L["status"])[K], "hh": L["hh"][K] - 1,
        "home": L["home"][K] - 1, "entry": L["entry"][K], "dod": dod[K],
        "cause": L["cause"][K], "hiv": has_doi[K], "doi": doi[K], "seed_inf": noev[K],
        "infected_by": person(L["infected_by"][K]), "fert": fert[K], "fert_t": fert_t[K],
        "fert_union": fert_union[K], "preg": preg[K], "n_marr": n_marr[K], "n_aff": n_aff[K],
        "last_t": last_t[K]})
    self.U, self.G = U, G
    self.life_id, self.union_id = lid[kept], uid[ukept]

    # ------------------------------------------------------------------ households
    s_k, e_k = HH["start_event"] - 1, HH["end_event"] - 1
    hstart = np.where(s_k >= 0, _at(etime, s_k, 0.0), yr(t0))
    hend = np.where(e_k >= 0, _at(etime, e_k, 0.0), np.nan)
    h_last = hstart.copy()
    for col in ("from", "to"):
        ok = MV[col] > 0
        np.maximum.at(h_last, MV[col][ok] - 1, etime[mk[ok]])
    self.H = Table(H_FIELDS, {"start": hstart, "end": hend, "pos": HH["place"],
                              "size": HH["size"], "start_ev": _at(py, s_k),
                              "end_ev": _at(py, e_k), "last_t": h_last})

    # ------------------------------------------------------------------ the log's lists
    self.ev_type = ev_type.tolist()
    self.ev_time = ev_time.tolist()
    R = np.concatenate(roles) if roles else np.zeros((0, 4), np.intp)
    R = R[np.lexsort((R[:, 1], R[:, 0]))]
    self.roles = list(map(tuple, R[:, [0, 2, 3]].tolist()))
    UE = np.concatenate(uev) if uev else np.zeros((0, 4), np.intp)
    UE = UE[np.lexsort((UE[:, 1], UE[:, 0]))]
    self.uevents = list(map(tuple, UE[:, [0, 2, 3]].tolist()))
    mv = np.flatnonzero(mrec)
    self.moves = list(map(tuple, np.stack([py[mk[mv]], row2p[mlife[mv]], MV["from"][mv] - 1,
                                           MV["to"][mv] - 1], 1).tolist()))
    k = k1[kind[k1] == K_DEATH]
    self.ev_cause = dict(zip(py[k].tolist(), L["cause"][life_row[k]].tolist()))

    # ------------------------------------------------------------------ the record's start
    r0 = run.rec0()
    n0 = int(r0["n_lives"])
    n_persons = int(keep[:n0].sum())
    k0 = kept[:n_persons]
    dead0 = ~np.isnan(L["dod"][k0]) & (L["dod"][k0] < rs)
    status0 = np.where(dead0, DEAD, r0["status"][k0]).astype(np.int8)
    inf_rec = (inf_k >= first_rec) | (vertical & (birth_k >= first_rec))   # -1: none
    hiv0 = has_doi & ~inf_rec
    h_exists = (s_k < first_rec) & ((e_k < 0) | (e_k >= first_rec))
    u_open = (UN["dou"][ukept] < rs) & (np.isnan(dos[ukept]) | (dos[ukept] >= rs))
    g_open = (g_start_k < first_rec) & ((g_end_k < 0) | (g_end_k >= first_rec))
    alive0 = np.flatnonzero(~dead0)
    self.rec0 = dict(
        n_persons=n_persons,
        persons=alive0.astype(np.intp),
        hh=(r0["hh"][k0] - 1).astype(np.intp),
        status=status0,
        households=np.flatnonzero(h_exists),
        unions=np.flatnonzero(u_open),
        pregnancies=np.flatnonzero(g_open),
        hiv=alive0[hiv0[k0[alive0]]].astype(np.intp),
    )

    # ------------------------------------------------------------------ series
    S = run.series()
    self.series = []
    for i, m in enumerate(S["month"]):
        s = dict(t=(int(m) - rs) / 12.0)
        for key in ("residents", "away", "households"):
            s[key] = int(S[key][i])
        s["mean_hh_size"] = float(S["mean_hh_size"][i]) if s["households"] else float("nan")
        for key in ("women_15_49", "married_women_15_49", "married_men", "polygynous_men",
                    "in_affair_15_49", "adults_15_49", "hiv_15_49", "hiv_all",
                    "current_marriages", "current_affairs"):
            s[key] = int(S[key][i])
        self.series.append(s)
    self.horizon = float(run.months - (rs - t0)) / 12.0
    self.t = self.horizon
    self.record_start, self.t0 = rs, t0
