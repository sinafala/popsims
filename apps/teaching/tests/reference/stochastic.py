"""REFERENCE ONLY (the Python the app used before the Rust port, kept for the tests): the CCPM's stochastic twin, now `demog::stochastic` (the same model and records; its own random numbers).

Individual-level stochastic version of the CCPM (a two-sex stochastic Leslie model).

Every person has an id, sex, birth interval, mother id, and how and when they entered and
left (the step, not the exact date; observation.py adds exact dates). Over each step (t, t+n), each person alive at t in age group g, independently:
  survives to t+n with probability S[sex, g]                       (same ratios as the CCPM)
  if they survive and the migration factor m = m[sex, g] is
     below 1: stays with probability m, otherwise emigrates;
     above 1: stays, and brings Poisson(m - 1) immigrants of the same sex and age;
  if female: Poisson((n/2) F[g]) births at age g, plus Poisson((n/2) F[g+1]) births at
     age g+1 if she is still present at t+n (each immigrant woman also has these).
Each birth is female with probability 1/(1+srb), is alive at t+n with probability b[sex],
and then migrates with factor m0[sex] in the same way.
The process is a linear multitype branching process whose mean matrix is the CCPM
projection matrix, so the expected counts and flows equal the deterministic CCPM exactly.
"""

import numpy as np

from ccpm import components

FEMALE, MALE = 0, 1
INITIAL, BORN, IMMIGRATED = 0, 1, 2
ALIVE, DIED, EMIGRATED = 0, 1, 2


class _Store:
    """Growable columns for person records."""

    FIELDS = (("sex", np.int8), ("birth", np.int32), ("mother", np.int64),
              ("entry", np.int8), ("entry_int", np.int32), ("exit", np.int8),
              ("exit_int", np.int32))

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

    def add(self, **cols):
        m = len(cols["sex"])
        self._grow(self.n + m)
        sl = slice(self.n, self.n + m)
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


def _migrate(rng, factor):
    """For people with migration factors `factor`: (stays: bool, extra_immigrants: int)."""
    stay = np.ones(len(factor), dtype=bool)
    extra = np.zeros(len(factor), dtype=np.intp)
    neg = factor < 1.0
    if neg.any():
        stay[neg] = rng.random(int(neg.sum())) < factor[neg]
    pos = factor > 1.0
    if pos.any():
        extra[pos] = rng.poisson(factor[pos] - 1.0).astype(np.intp)
    return stay, extra


def simulate(params, K0, steps, rng, max_alive=400_000):
    """One stochastic run from integer counts K0 (2, G)."""
    c = components(params)
    S, b, p, m, m0 = c["S"], c["b"], c["p"], c["m"], c["m0"]
    n, F = params["n"], params["fx"]
    G = len(F)
    half = 0.5 * n

    # np.intp wherever an array is used as counts or indices: Pyodide (wasm32) is 32-bit
    K0 = np.asarray(K0).astype(np.intp)
    sex0 = np.repeat(np.repeat([FEMALE, MALE], G), K0.ravel()).astype(np.int8)
    grp0 = np.tile(np.arange(G), 2)
    birth0 = (-1 - np.repeat(grp0, K0.ravel())).astype(np.int32)
    N0 = len(sex0)
    store = _Store(max(N0, 1) * 4)
    alive = store.add(sex=sex0, birth=birth0, mother=np.full(N0, -1), entry=np.full(N0, INITIAL),
                      entry_int=np.full(N0, -1), exit=np.full(N0, ALIVE),
                      exit_int=np.full(N0, -1))

    counts = np.full((steps + 1, 2, G), np.nan)
    counts[0] = K0
    flows = {k: np.full((steps,) + shp, np.nan) for k, shp in
             (("births", (2,)), ("births_age", (G,)), ("deaths", (2,)),
              ("immigrants", (2,)), ("emigrants", (2,)))}
    truncated = False

    for k in range(steps):
        sx = store.sex[alive].astype(np.intp)
        g = np.minimum(k - 1 - store.birth[alive], G - 1).astype(np.intp)
        gn = np.minimum(g + 1, G - 1)
        surv = rng.random(len(alive)) < S[sx, g]
        stay, extra = _migrate(rng, m[sx, g])
        stay &= surv
        extra[~surv] = 0
        emig = surv & ~stay

        # adult immigrants: same sex and cohort as the person who "brought" them
        hosts = np.repeat(np.arange(len(alive)), extra)
        nI = len(hosts)
        imm = store.add(sex=sx[hosts].astype(np.int8), birth=store.birth[alive][hosts],
                        mother=np.full(nI, -1), entry=np.full(nI, IMMIGRATED),
                        entry_int=np.full(nI, k), exit=np.full(nI, ALIVE),
                        exit_int=np.full(nI, -1))

        # births: at age g by women present at t; at age g+1 by women present at t+n
        fem = sx == FEMALE
        bA = np.zeros(len(alive), np.intp)
        bA[fem] = rng.poisson(half * F[g[fem]]).astype(np.intp)
        endw = fem & stay
        bB = np.zeros(len(alive), np.intp)
        bB[endw] = rng.poisson(half * F[gn[endw]]).astype(np.intp)
        ifem = sx[hosts] == FEMALE
        bI = np.zeros(nI, np.intp)
        bI[ifem] = rng.poisson(half * F[gn[hosts][ifem]]).astype(np.intp)
        mothers = np.concatenate([np.repeat(alive, bA + bB), np.repeat(imm, bI)])
        births_age = (np.bincount(g, weights=bA, minlength=G)
                      + np.bincount(gn, weights=bB, minlength=G)
                      + np.bincount(gn[hosts], weights=bI, minlength=G))

        B = len(mothers)
        bsex = (rng.random(B) >= p[FEMALE]).astype(np.int8)
        bsx = bsex.astype(np.intp)
        bsurv = rng.random(B) < b[bsx]
        bstay, bextra = _migrate(rng, m0[bsx])
        bstay &= bsurv
        bextra[~bsurv] = 0
        bemig = bsurv & ~bstay
        exit_b = np.where(~bsurv, DIED, np.where(bemig, EMIGRATED, ALIVE)).astype(np.int8)
        new = store.add(sex=bsex, birth=np.full(B, k), mother=mothers, entry=np.full(B, BORN),
                        entry_int=np.full(B, k), exit=exit_b,
                        exit_int=np.where(exit_b == ALIVE, -1, k))
        ihosts = np.repeat(np.arange(B), bextra)
        nIb = len(ihosts)
        imm0 = store.add(sex=bsex[ihosts], birth=np.full(nIb, k), mother=np.full(nIb, -1),
                         entry=np.full(nIb, IMMIGRATED), entry_int=np.full(nIb, k),
                         exit=np.full(nIb, ALIVE), exit_int=np.full(nIb, -1))

        dead = alive[~surv]
        gone = alive[emig]
        store.exit[dead], store.exit_int[dead] = DIED, k
        store.exit[gone], store.exit_int[gone] = EMIGRATED, k

        flows["births"][k] = np.bincount(bsx, minlength=2)
        flows["births_age"][k] = births_age
        flows["deaths"][k] = (np.bincount(sx[~surv], minlength=2)
                              + np.bincount(bsx[~bsurv], minlength=2))
        flows["immigrants"][k] = (np.bincount(sx[hosts], minlength=2)
                                  + np.bincount(bsx[ihosts], minlength=2))
        flows["emigrants"][k] = (np.bincount(sx[emig], minlength=2)
                                 + np.bincount(bsx[bemig], minlength=2))

        alive = np.concatenate([alive[stay], imm, new[exit_b == ALIVE], imm0])
        g1 = np.minimum(k - store.birth[alive], G - 1).astype(np.intp)
        counts[k + 1] = np.bincount(store.sex[alive].astype(np.intp) * G + g1,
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
