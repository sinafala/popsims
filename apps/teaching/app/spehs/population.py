"""The population state shared by both engines, and the effects of every event on it.

A Population holds people (P), partnerships (U: marriages and affairs), households (H) and
pregnancies (G), plus a log of everything that happens once recording starts. The engines
decide when events happen; the methods here apply them at a given time and log them.

Times are in years from the start of the record (t = 0). Ages are t - dob.
"""

import numpy as np

# person status
RES, AWAY, DEAD = 0, 1, 2
FEMALE, MALE = 0, 1
INITIAL, BORN, NEWCOMER = 0, 1, 2          # how a person entered the simulation
MARRIAGE, AFFAIR = 0, 1
SEPARATED, FEMALE_DIED, MALE_DIED, BECAME_MARRIAGE = 0, 1, 2, 3
# fertility states (the C++ codes)
F_BIRTH, F_MISC, F_CONC_BIRTH, F_CONC_MISC, F_END_BF, F_RECOVERED, F_INIT = 0, 1, 2, 3, 4, 5, 7
READY = (F_END_BF, F_RECOVERED, F_INIT)
# causes of death
C_NONE, C_OTHER, C_AIDS = 0, 1, 2

# event types of the log
(EV_INITIATE, EV_BIRTH, EV_DEATH, EV_WEDDING, EV_SEPARATION, EV_OUT, EV_IN, EV_OBS,
 EV_AFFAIR_START, EV_AFFAIR_END, EV_CONCEPTION, EV_LOSS, EV_INFECTION, EV_END) = range(1, 15)

# roles of people in events
(R_CHILD, R_MOTHER, R_FATHER, R_DECEASED, R_WIFE, R_HUSBAND, R_MIGRANT, R_RETURNER,
 R_NEWCOMER, R_SPOUSE_SURVIVES, R_MOVER, R_PARTNER, R_PARTNER_SURVIVES, R_PREGNANT,
 R_INFECTED, R_SOURCE) = range(16)

CHILD_AGE = 15.0      # children younger than this move with their mother


class Table:
    """Growable column store."""

    def __init__(self, fields, cap=1024):
        self._fields = fields
        self.n = 0
        for name, dt, fill in fields:
            setattr(self, name, np.full(cap, fill, dtype=dt))

    def add(self, k=1, **vals):
        need = self.n + k
        cap = len(getattr(self, self._fields[0][0]))
        if need > cap:
            new = max(need, 2 * cap)
            for name, dt, fill in self._fields:
                old = getattr(self, name)
                arr = np.full(new, fill, dtype=dt)
                arr[:self.n] = old[:self.n]
                setattr(self, name, arr)
        sl = slice(self.n, need)
        for name, v in vals.items():
            getattr(self, name)[sl] = v
        ids = np.arange(self.n, need, dtype=np.intp)
        self.n = need
        return ids

    def view(self, name):
        return getattr(self, name)[:self.n]


def bincount(x, weights=None, minlength=0):
    """np.bincount on platform integers (32-bit in the browser version)."""
    return np.bincount(np.asarray(x, dtype=np.intp), weights=weights, minlength=minlength)


def age_group(age):
    """SPEHS mortality age group: 0 (<1), 1 (1-4), 2 (5-9), ..., 24 (115+)."""
    a = np.asarray(age, float)
    return np.where(a < 1.0, 0, np.minimum(np.floor(a / 5.0).astype(np.int64) + 1, 24))


def union_index(age):
    """SPEHS union age index: 0 (10-14) .. 21 (115-119); -1 under 10."""
    return np.where(np.asarray(age, float) >= 10.0, np.minimum(age_group(age) - 3, 21), -1)


class Population:
    def __init__(self, params, rng):
        self.p = params
        self.rng = rng
        self.P = Table([("sex", np.int8, 0), ("dob", np.float64, np.nan),
                        ("sex_drive", np.int8, 3), ("circ", np.int8, 0),
                        ("mother", np.intp, -1), ("father", np.intp, -1),
                        ("parent_union", np.intp, -1),
                        ("status", np.int8, RES), ("hh", np.intp, -1), ("home", np.intp, -1),
                        ("entry", np.int8, INITIAL), ("dod", np.float64, np.nan),
                        ("cause", np.int8, C_NONE),
                        ("hiv", np.bool_, False), ("doi", np.float64, np.nan),
                        ("seed_inf", np.bool_, False), ("infected_by", np.intp, -1),
                        ("fert", np.int8, F_INIT), ("fert_t", np.float64, np.nan),
                        ("fert_union", np.intp, -1), ("preg", np.intp, -1),
                        ("n_marr", np.int16, 0), ("n_aff", np.int16, 0),
                        ("last_t", np.float64, -np.inf)])
        self.U = Table([("female", np.intp, -1), ("male", np.intp, -1),
                        ("type", np.int8, MARRIAGE),
                        ("start", np.float64, np.nan), ("end", np.float64, np.nan),
                        ("end_type", np.int8, -1), ("nkids", np.int16, 0),
                        ("start_ev", np.intp, -1), ("end_ev", np.intp, -1),
                        ("acts", np.float64, 0.0)])
        self.H = Table([("start", np.float64, np.nan), ("end", np.float64, np.nan),
                        ("pos", np.float64, 0.0), ("size", np.int32, 0),
                        ("start_ev", np.intp, -1), ("end_ev", np.intp, -1),
                        ("last_t", np.float64, -np.inf)])
        self.G = Table([("woman", np.intp, -1), ("union", np.intp, -1),
                        ("start", np.float64, np.nan), ("end", np.float64, np.nan),
                        ("outcome", np.int8, -1),        # 0 birth, 1 miscarriage, 2 death
                        ("start_ev", np.intp, -1), ("end_ev", np.intp, -1)])
        self.unions_of = []          # person -> set of current partnerships
        self.current = set()         # current partnerships
        self.logging = False
        self.ev_type, self.ev_time = [], []
        self.roles = []              # (event, person, role)
        self.uevents = []            # (event, union, 0 start / 1 during / 2 stop)
        self.moves = []              # (event, person, from household, to household)
        self.ev_cause = {}           # death event -> true cause
        self.ev_pregnancy = []       # (event, pregnancy, 0 start / 2 stop)
        self.series = []
        self.t = 0.0
        self.horizon = 0.0
        self.dirty = set()           # people whose rates may have changed (continuous engine)
        self.dirty_u = set()
        self.market_dirty = True
        self.new_infections = []     # people infected since the engine last looked

    # ------------------------------------------------------------------ bookkeeping

    def add_people(self, k, **vals):
        ids = self.P.add(k, **vals)
        self.unions_of.extend(set() for _ in range(k))
        return ids

    def event(self, etype, t):
        if not self.logging:
            return -1
        self.ev_type.append(etype)
        self.ev_time.append(t)
        return len(self.ev_type) - 1

    def role(self, ev, person, role):
        if ev >= 0:
            self.roles.append((ev, int(person), role))
            t = self.ev_time[ev]
            if t > self.P.last_t[person] and role != R_CHILD:
                self.P.last_t[person] = t

    def touch(self, persons=(), households=(), t=None):
        for p in persons:
            self.P.last_t[p] = t
            self.dirty.add(int(p))
        for h in households:
            if h >= 0:
                self.H.last_t[h] = t

    def new_household(self, t, ev, pos):
        return int(self.H.add(start=t, pos=pos % 1.0, start_ev=ev, last_t=t)[0])

    def move(self, p, to, t, ev):
        """Move person p from their household to household `to` (-1 = none)."""
        frm = int(self.P.hh[p])
        if frm == to:
            return
        if frm >= 0:
            self.H.size[frm] -= 1
            if self.H.size[frm] == 0:
                self.H.end[frm] = t
                self.H.end_ev[frm] = ev
        if to >= 0:
            self.H.size[to] += 1
        self.P.hh[p] = to
        if ev >= 0:
            self.moves.append((ev, int(p), frm, int(to)))

    def children_with(self, mother, hh, t):
        """Co-resident children under CHILD_AGE of `mother` in household hh."""
        P = self.P
        if hh < 0:
            return []
        kids = np.flatnonzero((P.view("mother") == mother) & (P.view("status") == RES)
                              & (P.view("hh") == hh) & (t - P.view("dob") < CHILD_AGE))
        return [int(k) for k in kids]

    def partners(self, p):
        U = self.U
        return [int(U.male[u]) if U.female[u] == p else int(U.female[u])
                for u in self.unions_of[p]]

    def union_between(self, w, h):
        for u in self.unions_of[w]:
            if self.U.male[u] == h:
                return int(u)
        return -1

    def wives_class(self, h):
        """The man's marriage class: 0, 1, 2+ current wives (with F10, partners)."""
        n = self.P.n_marr[h] + (self.P.n_aff[h] if self.p.switches.men_count_affairs else 0)
        return min(int(n), 2)

    def viral_load(self, p, t, month_index=None):
        """Viral load at time t; with month_index (monthly engine) months are counted as
        whole calendar months, as in the C++."""
        P = self.P
        p = np.asarray(p)
        hiv = P.hiv[p]
        if month_index is None:
            d = np.floor((t - P.doi[p]) * 12.0 + 1e-9)
            age = t - P.dob[p]
        else:
            d = month_index - np.floor(P.doi[p] * 12.0 + 1e-9)
            age = (month_index - np.floor(P.dob[p] * 12.0 + 1e-9)) // 12
        d = np.where(hiv, np.maximum(d, 0), 0).astype(np.int64)
        return np.where(hiv, self.p.viral_load(d, age), 0.0)

    # ------------------------------------------------------------------ partnerships

    def _new_union(self, w, h, utype, t, ev):
        u = int(self.U.add(female=w, male=h, type=utype, start=t, start_ev=ev)[0])
        self.unions_of[w].add(u)
        self.unions_of[h].add(u)
        self.current.add(u)
        if utype == MARRIAGE:
            self.P.n_marr[w] += 1
            self.P.n_marr[h] += 1
        else:
            self.P.n_aff[w] += 1
            self.P.n_aff[h] += 1
        if ev >= 0:
            self.uevents.append((ev, u, 0))
        self.dirty_u.add(u)
        self.market_dirty = True
        return u

    def end_union(self, u, t, ev, end_type):
        U, P = self.U, self.P
        if not np.isnan(U.end[u]):
            return
        U.end[u], U.end_type[u], U.end_ev[u] = t, end_type, ev
        w, h = int(U.female[u]), int(U.male[u])
        self.unions_of[w].discard(u)
        self.unions_of[h].discard(u)
        self.current.discard(u)
        if U.type[u] == MARRIAGE:
            P.n_marr[w] -= 1
            P.n_marr[h] -= 1
        else:
            P.n_aff[w] -= 1
            P.n_aff[h] -= 1
        if ev >= 0:
            self.uevents.append((ev, int(u), 2))
        self.dirty.update((w, h))
        self.dirty_u.add(int(u))
        self.market_dirty = True

    def wed(self, w, h, t):
        P, H = self.P, self.H
        hw, hh_ = int(P.hh[w]), int(P.hh[h])
        kids = self.children_with(w, hw, t)
        first = P.n_marr[h] == 0
        ev = self.event(EV_WEDDING, t)
        self.role(ev, w, R_WIFE)
        self.role(ev, h, R_HUSBAND)
        if not self.p.switches.repeat_partners:
            old = self.union_between(w, h)
            if old >= 0 and self.U.type[old] == AFFAIR:
                self.end_union(old, t, ev, BECAME_MARRIAGE)
        u = self._new_union(w, h, MARRIAGE, t, ev)
        if first:
            dest = self.new_household(t, ev, H.pos[hh_] if hh_ >= 0 else self.rng.random())
            self.move(h, dest, t, ev)
        else:
            dest = hh_
        self.move(w, dest, t, ev)
        for k in kids:
            self.role(ev, k, R_MOVER)
            self.move(k, dest, t, ev)
        self.touch([w, h] + kids, [hw, hh_, dest], t)
        return u

    def start_affair(self, w, h, t):
        ev = self.event(EV_AFFAIR_START, t)
        self.role(ev, w, R_PARTNER)
        self.role(ev, h, R_PARTNER)
        u = self._new_union(w, h, AFFAIR, t, ev)
        self.touch([w, h], (), t)
        return u

    def separate(self, u, t):
        P, H, U = self.P, self.H, self.U
        w, h = int(U.female[u]), int(U.male[u])
        if U.type[u] == AFFAIR:
            ev = self.event(EV_AFFAIR_END, t)
            self.role(ev, w, R_PARTNER)
            self.role(ev, h, R_PARTNER)
            self.end_union(u, t, ev, SEPARATED)
            self.touch([w, h], (), t)
            return
        together = (P.status[w] == RES and P.status[h] == RES and P.hh[w] == P.hh[h])
        hw = int(P.hh[w])
        kids = self.children_with(w, hw, t) if together else []
        ev = self.event(EV_SEPARATION, t)
        self.role(ev, w, R_WIFE)
        self.role(ev, h, R_HUSBAND)
        self.end_union(u, t, ev, SEPARATED)
        dest = -1
        if together:
            dest = self.new_household(t, ev, H.pos[hw])
            self.move(w, dest, t, ev)
            for k in kids:
                self.role(ev, k, R_MOVER)
                self.move(k, dest, t, ev)
        self.touch([w, h] + kids, [hw, dest], t)

    # ------------------------------------------------------------------ death

    def die(self, p, t, cause):
        P, U = self.P, self.U
        h = int(P.hh[p])
        ev = self.event(EV_DEATH, t)
        if ev >= 0:
            self.ev_cause[ev] = cause
        self.role(ev, p, R_DECEASED)
        P.status[p] = DEAD
        P.dod[p] = t
        P.cause[p] = cause
        for u in sorted(self.unions_of[p]):
            other = int(U.male[u]) if U.female[u] == p else int(U.female[u])
            self.role(ev, other, R_SPOUSE_SURVIVES if U.type[u] == MARRIAGE
                      else R_PARTNER_SURVIVES)
            self.end_union(u, t, ev, FEMALE_DIED if P.sex[p] == FEMALE else MALE_DIED)
        if P.preg[p] >= 0:
            self._end_pregnancy(p, t, ev, 2)
        self.move(p, -1, t, ev)
        self.touch([p], [h], t)
        self.market_dirty = True

    # ------------------------------------------------------------------ fertility

    def conceive(self, w, u, t, loss):
        P = self.P
        ev = self.event(EV_CONCEPTION, t)
        self.role(ev, w, R_PREGNANT)
        if u >= 0:
            self.role(ev, int(self.U.male[u]), R_FATHER)
            if ev >= 0:
                self.uevents.append((ev, int(u), 1))
        P.fert[w] = F_CONC_MISC if loss else F_CONC_BIRTH
        P.fert_t[w] = t
        P.fert_union[w] = u
        g = int(self.G.add(woman=w, union=u, start=t, start_ev=ev)[0])
        P.preg[w] = g
        if ev >= 0:
            self.ev_pregnancy.append((ev, g, 0))
        self.touch([w], (), t)

    def _end_pregnancy(self, w, t, ev, outcome):
        g = int(self.P.preg[w])
        self.G.end[g], self.G.outcome[g], self.G.end_ev[g] = t, outcome, ev
        if ev >= 0:
            self.ev_pregnancy.append((ev, g, 2))
        self.P.preg[w] = -1

    def miscarry(self, w, t):
        ev = self.event(EV_LOSS, t)
        self.role(ev, w, R_PREGNANT)
        self.P.fert[w] = F_MISC
        self.P.fert_t[w] = t
        self._end_pregnancy(w, t, ev, 1)
        self.touch([w], (), t)

    def deliver(self, w, t, vl_mother):
        """A live birth to woman w at t. Returns the child's id."""
        P, U, p, rng = self.P, self.U, self.p, self.rng
        u = int(P.fert_union[w])
        father = int(U.male[u]) if u >= 0 else -1
        sex = MALE if rng.random() < p.prop_male else FEMALE
        sd = 1 + int(np.searchsorted(p.sex_drive_cuts, rng.random(), side="right"))
        circ = int(sex == MALE and rng.random() < p.routine_circ_prob)
        here = P.status[w] == RES
        hh = int(P.hh[w])
        ev = self.event(EV_BIRTH, t)
        c = int(self.add_people(1, sex=sex, dob=t, sex_drive=sd, circ=circ, mother=w,
                                father=father, parent_union=u,
                                status=RES if here else AWAY, entry=BORN, last_t=t,
                                home=-1 if here else int(P.home[w]))[0])
        self.role(ev, c, R_CHILD)
        self.role(ev, w, R_MOTHER)
        if father >= 0:
            self.role(ev, father, R_FATHER)
        if u >= 0:
            U.nkids[u] += 1
            if ev >= 0:
                self.uevents.append((ev, u, 1))
            self.dirty_u.add(u)
        P.fert[w] = F_BIRTH
        P.fert_t[w] = t
        self._end_pregnancy(w, t, ev, 0)
        if here:
            self.move(c, hh, t, ev)
        if P.hiv[w] and rng.random() < p.vertical_prob(vl_mother):
            self.infect(c, t, w, -1)
        self.touch([w, c], [hh], t)
        self.market_dirty = True
        return c

    def recover(self, w, t):
        self.P.fert[w] = F_END_BF if self.P.fert[w] == F_BIRTH else F_RECOVERED
        self.P.fert_t[w] = t
        self.dirty.add(int(w))

    # ------------------------------------------------------------------ HIV

    def infect(self, p, t, source, u, seed=False):
        P = self.P
        ev = self.event(EV_INFECTION, t)
        self.role(ev, p, R_INFECTED)
        if source >= 0:
            self.role(ev, source, R_SOURCE)
        if u >= 0 and ev >= 0:
            self.uevents.append((ev, int(u), 1))
        P.hiv[p] = True
        P.doi[p] = t
        P.seed_inf[p] = seed
        P.infected_by[p] = source
        self.touch([p], (), t)
        self.dirty_u.update(self.unions_of[p])
        self.new_infections.append(int(p))

    # ------------------------------------------------------------------ migration

    def out_migrate(self, p, t):
        P = self.P
        h = int(P.hh[p])
        ev = self.event(EV_OUT, t)
        self.role(ev, p, R_MIGRANT)
        P.home[p] = h
        P.status[p] = AWAY
        self.move(p, -1, t, ev)
        self.touch([p], [h], t)
        self.dirty_u.update(self.unions_of[p])
        self.market_dirty = True

    def return_home(self, p, t):
        P, H = self.P, self.H
        home = int(P.home[p])
        m = int(P.mother[p])
        if home >= 0 and H.size[home] > 0:
            dest, new = home, False
        elif m >= 0 and P.status[m] == RES and P.hh[m] >= 0:
            dest, new = int(P.hh[m]), False
        else:
            dest, new = -1, True
        ev = self.event(EV_IN, t)
        self.role(ev, p, R_RETURNER)
        if new:
            pos = H.pos[home] if home >= 0 else self.rng.random()
            dest = self.new_household(t, ev, pos)
        P.status[p] = RES
        self.move(p, dest, t, ev)
        self.touch([p], [dest], t)
        self.dirty_u.update(self.unions_of[p])
        self.market_dirty = True

    def newcomer(self, sex, age, t):
        P, H, p, rng = self.P, self.H, self.p, self.rng
        live = np.flatnonzero(H.view("size") > 0)
        child = age < CHILD_AGE and len(live) > 0
        dest = int(live[rng.integers(len(live))]) if child else -1
        sd = 1 + int(np.searchsorted(p.sex_drive_cuts, rng.random(), side="right"))
        circ = int(sex == MALE and rng.random() < p.routine_circ_prob)
        q = int(self.add_people(1, sex=sex, dob=t - age, sex_drive=sd, circ=circ, status=AWAY,
                                entry=NEWCOMER, last_t=t)[0])
        evb = self.event(EV_BIRTH, t - age)          # born elsewhere, before arriving
        self.role(evb, q, R_CHILD)
        ev = self.event(EV_IN, t)
        self.role(ev, q, R_NEWCOMER)
        if not child:
            dest = self.new_household(t, ev, rng.random())
        P.status[q] = RES
        self.move(q, dest, t, ev)
        self.touch([q], [dest], t)
        self.market_dirty = True
        return q

    # ------------------------------------------------------------------ record

    def start_record(self):
        """Begin the log at the current time with an initiation event, and keep a snapshot
        of who is where, which households exist and which partnerships are current."""
        self.logging = True
        self.event(EV_INITIATE, self.t)
        P, H, U = self.P, self.H, self.U
        self.rec0 = dict(
            n_persons=P.n,
            persons=np.flatnonzero(P.view("status") != DEAD),
            hh=P.view("hh").copy(),
            status=P.view("status").copy(),
            households=np.flatnonzero(H.view("size") > 0),
            unions=np.flatnonzero(np.isnan(U.view("end"))),
            pregnancies=np.flatnonzero(np.isnan(self.G.view("end"))),
            hiv=np.flatnonzero(P.view("hiv") & (P.view("status") != DEAD)),
        )

    def snapshot(self):
        P, H = self.P, self.H
        st = P.view("status")
        res = st == RES
        sex = P.view("sex")
        age = self.t - P.view("dob")
        adult = res & (age >= 15) & (age < 50)
        live_h = H.view("size") > 0
        nm = P.view("n_marr")
        na = P.view("n_aff")
        hiv = P.view("hiv")
        return dict(
            t=self.t, residents=int(res.sum()), away=int((st == AWAY).sum()),
            households=int(live_h.sum()),
            mean_hh_size=float(H.view("size")[live_h].mean()) if live_h.any() else np.nan,
            women_15_49=int((adult & (sex == FEMALE)).sum()),
            married_women_15_49=int((adult & (sex == FEMALE) & (nm > 0)).sum()),
            married_men=int((res & (sex == MALE) & (nm > 0)).sum()),
            polygynous_men=int((res & (sex == MALE) & (nm > 1)).sum()),
            in_affair_15_49=int((adult & (na > 0)).sum()),
            adults_15_49=int(adult.sum()),
            hiv_15_49=int((adult & hiv).sum()),
            hiv_all=int((res & hiv).sum()),
            current_marriages=int(sum(1 for u in self.current
                                      if self.U.type[u] == MARRIAGE)),
            current_affairs=int(sum(1 for u in self.current if self.U.type[u] == AFFAIR)),
        )
