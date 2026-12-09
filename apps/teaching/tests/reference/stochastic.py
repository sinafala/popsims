"""REFERENCE ONLY (kept for the tests): the forecast's run, now `demog::stochastic` (the same model and records; its own random numbers).

The CCPM's population run person by person, with chance, in continuous time (Sam's choice "full
(b)", 2026-12-09). Every person has an id, sex, mother, birth interval (the step of birth), how
and in which step they entered and left, and exact times of birth, entry and exit (years since
the start; the exit NaN while present).

Death rates, net migration rates and fertility are constant within an age group and within a
step. Over step (t, t + n), someone in age group g at t meets group g's rates until their
age-group birthday and group g + 1's after it (the open group: its rates throughout). Each
person present in a step, from its start (or their birth or arrival in it) to its end,
independently:
  dies at the first event of a process with the death rates at their exact ages;
  where the net migration rate is negative, emigrates at the first event of a process with that
     rate (as a rate of leaving), competing with death;
  where it is positive, while present, brings immigrants as a Poisson process with that rate:
     each of the same sex and exact age, present from arrival in the same way;
  if a woman, while present, has births as a Poisson process with the fertility of her exact
     age; each baby is a girl with probability 1/(1+srb), present from birth in the same way.
The people present at the start have exact ages spread within their age group as the first
step's life table has them: above the group's lower bound, density proportional to exp(-M v) on
(0, n); in the open group, an exponential with its death rate, capped at OPEN_EXTRA_CAP years.

The projection is the expected value of the run only up to its own approximation (see
`demog::stochastic`). Here a step's people are taken in batches: those present at its start,
then the immigrants and babies they bring, then those that these bring, until none are left.
"""

import numpy as np

FEMALE, MALE = 0, 1
INITIAL, BORN, IMMIGRATED = 0, 1, 2
ALIVE, DIED, EMIGRATED = 0, 1, 2
OPEN_EXTRA_CAP = 30.0          # years above the open group's lower bound, at most, at the start


class _Store:
    """Growable columns for person records."""

    FIELDS = (("sex", np.int8), ("birth", np.int32), ("mother", np.int64),
              ("entry", np.int8), ("entry_int", np.int32), ("exit", np.int8),
              ("exit_int", np.int32), ("t_birth", np.float64), ("t_entry", np.float64),
              ("t_exit", np.float64))

    def __init__(self, cap):
        cap = max(int(cap), 16)
        self.n = 0
        for name, dt in self.FIELDS:
            setattr(self, name, np.empty(cap, dt))

    def _grow(self, need):
        cap = len(self.sex)
        if need <= cap:
            return
        new = max(need, 2 * cap)
        for name, _ in self.FIELDS:
            old = getattr(self, name)
            arr = np.empty(new, old.dtype)
            arr[: self.n] = old[: self.n]
            setattr(self, name, arr)

    def add(self, sex, birth, mother, entry, entry_int, t_birth, t_entry):
        m = len(sex)
        self._grow(self.n + m)
        sl = slice(self.n, self.n + m)
        cols = dict(sex=sex, birth=birth, mother=mother, entry=entry, entry_int=entry_int,
                    exit=ALIVE, exit_int=-1, t_birth=t_birth, t_entry=t_entry, t_exit=np.nan)
        for name, _ in self.FIELDS:
            getattr(self, name)[sl] = cols[name]
        ids = np.arange(self.n, self.n + m, dtype=np.intp)
        self.n += m
        return ids

    def frame(self):
        k = self.n
        out = {name: getattr(self, name)[:k].copy() for name, _ in self.FIELDS}
        out["id"] = np.arange(k)
        return out


def _first(e, frm, to, cross, r0, r1):
    """The time at which a hazard of r0 until `cross` and r1 after it, accumulated from `frm`,
    reaches e; inf if not before `to`."""
    c = np.clip(cross, frm, to)
    h0 = r0 * (c - frm)
    with np.errstate(divide="ignore", invalid="ignore"):
        before = frm + e / r0
        after = c + (e - h0) / r1
    out = np.full(len(e), np.inf)
    a = e < h0
    out[a] = before[a]
    b = ~a & (e - h0 < r1 * (to - c))
    out[b] = after[b]
    return out


def _ages_at_start(rng, sex, g, mx, n, last):
    """Years above the lower bound of their age group, for people of the start."""
    rate = mx[sex, g]
    u = rng.random(len(g))
    with np.errstate(divide="ignore", invalid="ignore"):
        inside = np.where(rate > 0, -np.log1p(u * np.expm1(-rate * n)) / rate, u * n)
        open_ = np.minimum(rng.exponential(size=len(g)) / rate, OPEN_EXTRA_CAP)
    return np.where(g == last, open_, np.minimum(inside, n))


def simulate(params, K0, steps, rng, max_alive=400_000):
    """One run from integer counts K0 (2, G)."""
    n = params["n"]
    F = np.asarray(params["fx"], float)
    mx = np.asarray(params["mx"], float)
    nu = params.get("nu")
    nu = np.zeros_like(mx) if nu is None else np.asarray(nu, float)
    girls = 1.0 / (1.0 + params["srb"])
    G = len(F)
    last = G - 1

    # np.intp wherever an array is used as counts or indices: Pyodide (wasm32) is 32-bit
    K0 = np.asarray(K0).astype(np.intp)
    sex0 = np.repeat(np.repeat([FEMALE, MALE], G), K0.ravel()).astype(np.int8)
    g0 = np.repeat(np.tile(np.arange(G), 2), K0.ravel())
    N0 = len(sex0)
    above = _ages_at_start(rng, sex0.astype(np.intp), g0, mx, n, last)
    store = _Store(max(N0, 1) * 4)
    alive = store.add(sex0, (-1 - g0).astype(np.int32), np.full(N0, -1), INITIAL, -1,
                      -(g0 * n + above), 0.0)

    counts = np.full((steps + 1, 2, G), np.nan)
    counts[0] = K0
    flows = {k: np.full((steps,) + shp, np.nan) for k, shp in
             (("births", (2,)), ("births_age", (G,)), ("deaths", (2,)),
              ("immigrants", (2,)), ("emigrants", (2,)))}
    truncated = False

    for k in range(steps):
        t1 = (k + 1) * n
        f = {key: np.zeros_like(v[k]) for key, v in flows.items()}
        ids, frm = alive, np.full(len(alive), float(k * n))
        stay = []
        while len(ids):
            sx = store.sex[ids].astype(np.intp)
            b = store.birth[ids].astype(np.int64)
            tb = store.t_birth[ids]
            g = np.where(b >= k, 0, np.minimum(k - 1 - b, last)).astype(np.intp)
            g1 = np.minimum(g + 1, last)
            cross = np.where(g == last, np.inf, tb + (g + 1) * n)
            m = len(ids)
            death = _first(rng.exponential(size=m), frm, t1, cross, mx[sx, g], mx[sx, g1])
            leave = _first(rng.exponential(size=m), frm, t1, cross,
                           np.maximum(-nu[sx, g], 0.0), np.maximum(-nu[sx, g1], 0.0))
            until = np.minimum(np.minimum(death, leave), t1)
            how = np.where(until >= t1, ALIVE, np.where(death <= leave, DIED, EMIGRATED))
            c = np.clip(cross, frm, until)
            new_ids, new_from = [], []
            # immigrants of the same sex and exact age, and births: a Poisson number on each
            # side of the age-group birthday, at times spread evenly within it
            fem = sx == FEMALE
            for lo, hi, gg in ((frm, c, g), (c, until, g1)):
                span = hi - lo
                host = np.repeat(np.arange(m), rng.poisson(np.maximum(nu[sx, gg], 0.0) * span))
                ta = lo[host] + rng.random(len(host)) * span[host]
                imm = store.add(sx[host].astype(np.int8), b[host].astype(np.int32),
                                np.full(len(host), -1), IMMIGRATED, k, tb[host], ta)
                f["immigrants"] += np.bincount(sx[host], minlength=2)
                new_ids.append(imm), new_from.append(ta)
                host = np.repeat(np.arange(m), rng.poisson(np.where(fem, F[gg] * span, 0.0)))
                tt = lo[host] + rng.random(len(host)) * span[host]
                bsex = (rng.random(len(host)) >= girls).astype(np.int8)
                baby = store.add(bsex, np.full(len(host), k, np.int32), ids[host], BORN, k, tt, tt)
                f["births"] += np.bincount(bsex.astype(np.intp), minlength=2)
                f["births_age"] += np.bincount(gg[host], minlength=G)
                new_ids.append(baby), new_from.append(tt)
            for what, key in ((DIED, "deaths"), (EMIGRATED, "emigrants")):
                gone = how == what
                store.exit[ids[gone]] = what
                store.exit_int[ids[gone]] = k
                store.t_exit[ids[gone]] = until[gone]
                f[key] += np.bincount(sx[gone], minlength=2)
            stay.append(ids[how == ALIVE])
            ids, frm = np.concatenate(new_ids), np.concatenate(new_from)

        alive = np.concatenate(stay)
        for key in flows:
            flows[key][k] = f[key]
        g_end = np.minimum(k - store.birth[alive].astype(np.int64), last).astype(np.intp)
        counts[k + 1] = np.bincount(store.sex[alive].astype(np.intp) * G + g_end,
                                    minlength=2 * G).reshape(2, G)
        if len(alive) > max_alive:
            truncated = True
            break

    flows["netmig"] = flows["immigrants"] - flows["emigrants"]
    return dict(counts=counts, micro=store.frame(), truncated=truncated, **flows)


FLOW_KEYS = ("births", "births_age", "deaths", "immigrants", "emigrants", "netmig")


def run_replicates(params, K0, steps, reps, seed, keep=(0,), max_alive=400_000):
    """`reps` independent runs from one seed. Keeps person records for replicates in `keep`."""
    children = np.random.SeedSequence(int(seed)).spawn(int(reps))
    G = len(params["fx"])
    out = dict(counts=np.empty((reps, steps + 1, 2, G)))
    shapes = dict(births=(2,), births_age=(G,), deaths=(2,), immigrants=(2,), emigrants=(2,),
                  netmig=(2,))
    for key in FLOW_KEYS:
        out[key] = np.empty((reps, steps) + shapes[key])
    micro, truncated = {}, []
    for i, child in enumerate(children):
        rng = np.random.Generator(np.random.Philox(child))
        res = simulate(params, K0, steps, rng, max_alive=max_alive)
        out["counts"][i] = res["counts"]
        for key in FLOW_KEYS:
            out[key][i] = res[key]
        if i in keep:
            micro[i] = res["micro"]
        if res["truncated"]:
            truncated.append(i)
    out.update(micro=micro, truncated=truncated)
    return out


ENTRY_NAMES = np.array(["initial", "born", "immigrated"])
EXIT_NAMES = np.array(["alive", "died", "emigrated"])


def microdata_table(micro, params, t0=0.0):
    """Person records as plain columns, with interval bounds in calendar years."""
    n = params["n"]
    b = micro["birth"].astype(np.int64)
    ex = micro["exit"].astype(np.intp)
    xi = micro["exit_int"].astype(np.int64)
    left = ex != ALIVE
    return {
        "person_id": micro["id"],
        "sex": np.where(micro["sex"] == FEMALE, "F", "M"),
        "entry": ENTRY_NAMES[micro["entry"].astype(np.intp)],
        "entry_interval": micro["entry_int"],
        "birth_interval": b,
        "birth_from": t0 + b * n,
        "birth_to": t0 + (b + 1) * n,
        "mother_id": micro["mother"],
        "exit": EXIT_NAMES[ex],
        "exit_interval": np.where(left, xi, -1),
        "exit_from": np.where(left, t0 + xi * n, np.nan),
        "exit_to": np.where(left, t0 + (xi + 1) * n, np.nan),
    }
