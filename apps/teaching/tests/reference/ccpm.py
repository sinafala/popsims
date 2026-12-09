"""REFERENCE ONLY (the Python the app used before the Rust port, kept for the tests): the deterministic CCPM, now `demog::ccpm` and `demog::measures`.

Deterministic two-sex, female-dominant cohort-component projection with net migration.

Over each step (t, t+n), for sex s and age group g (G groups, last one open):
  survivors   K[s, g+1](t+n) = S[s, g] m[s, g] K[s, g](t)
              open group: K[s, G-1](t+n) = S[s, G-2] (m[s, G-2] K[s, G-2] + m[s, G-1] K[s, G-1])
  births      B = (n/2) * sum_g F[g] * (K_f[g](t) + K_f[g](t+n))
  newborns    K[s, 0](t+n) = B * p_s * b_s * m0_s,  p_f = 1/(1+srb),  b_s = L0 / (n l0)
Net migration enters as age-sex-specific net rates nu (per person-year, either sign):
  m[s, g] = exp(n (nu[s, g] + nu[s, g+1]) / 2)   (cohort passing from g to g+1)
  m[s, G-1] = exp(n nu[s, G-1])                  (staying in the open group)
  m0_s = exp(n nu[s, 0] / 2)                     (babies born during the step)
With nu = 0 this is the closed-population CCPM of Preston, Heuveline & Guillot (2001, ch. 6).
"""

import numpy as np

from lifetable import life_table, survival_ratios

FEMALE, MALE = 0, 1


def migration_factors(nu, n):
    nu = np.asarray(nu, dtype=float)
    G = nu.shape[1]
    m = np.empty_like(nu)
    m[:, :G - 1] = np.exp(n * (nu[:, :G - 1] + nu[:, 1:]) / 2.0)
    m[:, G - 1] = np.exp(n * nu[:, G - 1])
    m0 = np.exp(n * nu[:, 0] / 2.0)
    return m, m0


def components(params, migration=True):
    """Life tables, survival ratios, sex shares and migration factors for a parameter dict."""
    n = params["n"]
    lts = [life_table(params["mx"][s], n) for s in (FEMALE, MALE)]
    S = np.empty_like(params["mx"])
    b = np.empty(2)
    for s in (FEMALE, MALE):
        S[s], b[s] = survival_ratios(lts[s], n)
    pf = 1.0 / (1.0 + params["srb"])
    nu = params.get("nu")
    if nu is None or not migration:
        nu = np.zeros_like(params["mx"])
    m, m0 = migration_factors(nu, n)
    return dict(lt=lts, S=S, b=b, p=np.array([pf, 1.0 - pf]), m=m, m0=m0)


def step(K, F, c, n):
    """One CCPM step from K (2, G). Returns the next K and the flows over the step."""
    S, b, p, m, m0 = c["S"], c["b"], c["p"], c["m"], c["m0"]
    G = K.shape[1]
    Kn = np.zeros_like(K, dtype=float)
    Kn[:, 1:G - 1] = S[:, :G - 2] * m[:, :G - 2] * K[:, :G - 2]
    Kn[:, G - 1] = S[:, G - 2] * (m[:, G - 2] * K[:, G - 2] + m[:, G - 1] * K[:, G - 1])
    births_age = 0.5 * n * F * (K[FEMALE] + Kn[FEMALE])           # by mother's age group
    B = births_age.sum()
    births = B * p
    Kn[:, 0] = births * b * m0
    deaths = ((1.0 - S) * K).sum(axis=1) + births * (1.0 - b)
    netmig = (S * (m - 1.0) * K).sum(axis=1) + births * b * (m0 - 1.0)
    return Kn, dict(births=births, births_age=births_age, deaths=deaths, netmig=netmig)


def project(params, K0, steps):
    """Project K0 (2, G) for `steps` steps.

    Returns counts K (steps+1, 2, G) and flows per step: births (steps, 2),
    births_age (steps, G), deaths (steps, 2), netmig (steps, 2).
    """
    c = components(params)
    G = K0.shape[1]
    K = np.zeros((steps + 1,) + K0.shape)
    K[0] = K0
    out = dict(births=np.zeros((steps, 2)), births_age=np.zeros((steps, G)),
               deaths=np.zeros((steps, 2)), netmig=np.zeros((steps, 2)))
    for k in range(steps):
        K[k + 1], fl = step(K[k], params["fx"], c, params["n"])
        for key in out:
            out[key][k] = fl[key]
    out["K"] = K
    return out


def project_path(path, K0):
    """Project K0 (2, G) with schedules that may change between steps: step k uses `path[k]`
    (a list of parameter dicts, one a step, all of one width). The reference for the Rust
    `ccpm::project_path` (2026-12-09): `project` with each step's own components and
    fertility. Returns what `project` returns."""
    steps, G = len(path), K0.shape[1]
    K = np.zeros((steps + 1,) + K0.shape)
    K[0] = K0
    out = dict(births=np.zeros((steps, 2)), births_age=np.zeros((steps, G)),
               deaths=np.zeros((steps, 2)), netmig=np.zeros((steps, 2)))
    for k, params in enumerate(path):
        K[k + 1], fl = step(K[k], params["fx"], components(params), params["n"])
        for key in out:
            out[key][k] = fl[key]
    out["K"] = K
    return out


def projection_matrix(params, migration=True):
    """Two-sex projection matrix A (2G x 2G): females in 0..G-1, males in G..2G-1."""
    c = components(params, migration)
    S, b, p, m, m0 = c["S"], c["b"], c["p"], c["m"], c["m0"]
    n, F = params["n"], params["fx"]
    G = len(F)
    A = np.zeros((2 * G, 2 * G))
    Fnext = np.append(F[1:], 0.0)
    fert = 0.5 * n * (F + S[FEMALE] * m[FEMALE] * Fnext)   # births per woman in g over the step
    A[0, :G] = p[FEMALE] * b[FEMALE] * m0[FEMALE] * fert
    A[G, :G] = p[MALE] * b[MALE] * m0[MALE] * fert
    for s, off in ((FEMALE, 0), (MALE, G)):
        for g in range(G - 2):
            A[off + g + 1, off + g] = S[s, g] * m[s, g]
        A[off + G - 1, off + G - 2] = S[s, G - 2] * m[s, G - 2]
        A[off + G - 1, off + G - 1] = S[s, G - 2] * m[s, G - 1]
    return A


def stable(params, migration=True):
    """Long-run growth rate r (per year) and stable age-sex distribution (sums to 1)."""
    A = projection_matrix(params, migration)
    vals, vecs = np.linalg.eig(A)
    i = int(np.argmax(vals.real))
    lam = vals[i].real
    v = np.abs(vecs[:, i].real)
    v /= v.sum()
    G = A.shape[0] // 2
    return dict(lam=lam, r=np.log(lam) / params["n"], dist=v.reshape(2, G))


def summary(params):
    """Headline measures implied by the inputs (the 'truth' students try to recover)."""
    c = components(params)
    n, F = params["n"], params["fx"]
    Lf = c["lt"][FEMALE]["Lx"]
    mid = params["ages"] + n / 2.0
    r_closed = float(stable(params, migration=False)["r"])
    r_open = float(stable(params, migration=True)["r"])
    nrr = float(c["p"][FEMALE] * np.sum(F * Lf))
    out = dict(
        tfr=float(n * F.sum()),
        mac=float(np.sum(mid * F) / F.sum()) if F.sum() > 0 else float("nan"),
        srb=params["srb"],
        e0_f=float(c["lt"][FEMALE]["ex"][0]),
        e0_m=float(c["lt"][MALE]["ex"][0]),
        nrr=nrr,
        r=r_closed,
        r_mig=r_open,
    )
    out["gen_length"] = float(np.log(nrr) / r_closed) if abs(r_closed) > 1e-9 and nrr > 0 else float("nan")
    return out


def integer_population(dist, total):
    """Round a (2, G) distribution to integer counts summing to total (largest remainder)."""
    raw = dist / dist.sum() * total
    base = np.floor(raw).astype(np.intp)
    short = int(total - base.sum())
    if short > 0:
        idx = np.argsort((raw - base).ravel())[::-1][:short]
        flat = base.ravel()
        flat[idx] += 1
        base = flat.reshape(dist.shape)
    return base


def initial_population(params, total, kind="stable"):
    """Integer initial counts (2, G): 'stable', 'rect' (equal by age group), or 'young' (ages <10)."""
    G = len(params["ages"])
    if kind == "stable":
        dist = stable(params)["dist"]
    elif kind == "rect":
        dist = np.ones((2, G))
        dist[:, -1] = 0.0
    elif kind == "young":
        dist = np.zeros((2, G))
        dist[:, params["ages"] < 10] = 1.0
    else:
        raise ValueError(kind)
    if kind != "stable":  # stable keeps its own sex ratio; others split by the sex ratio at birth
        pf = 1.0 / (1.0 + params["srb"])
        dist = dist / dist.sum(axis=1, keepdims=True) * np.array([[pf], [1 - pf]])
    return integer_population(dist, int(total))


# ----------------------------------------------------------------------------- measures

def measures(K, births, births_age, deaths, netmig, n, ages):
    """Time series from counts (T+1, 2, G) and flows (T, ...). Works on one run.

    Point measures (length T+1): total, female, male, sex ratio, dependency ratios.
    Interval measures (length T): growth rate, CBR, CDR, CNMR, TFR.
    """
    P = K.sum(axis=(1, 2))
    Pf, Pm = K[:, FEMALE].sum(1), K[:, MALE].sum(1)
    kids = K[:, :, ages < 15].sum(axis=(1, 2))
    old = K[:, :, ages >= 65].sum(axis=(1, 2))
    work = K[:, :, (ages >= 15) & (ages < 65)].sum(axis=(1, 2))
    with np.errstate(divide="ignore", invalid="ignore"):
        out = dict(
            total=P, female=Pf, male=Pm,
            sex_ratio=100.0 * Pm / Pf,
            dep_ratio=100.0 * (kids + old) / work,
            child_dep=100.0 * kids / work,
            old_dep=100.0 * old / work,
        )
        py = n * (P[:-1] + P[1:]) / 2.0
        out["growth"] = np.log(P[1:] / P[:-1]) / n
        out["cbr"] = 1000.0 * births.sum(1) / py
        out["cdr"] = 1000.0 * deaths.sum(1) / py
        out["cnmr"] = 1000.0 * netmig.sum(1) / py
        wy = n * (K[:-1, FEMALE] + K[1:, FEMALE]) / 2.0          # woman-years by age group
        asfr = np.where(wy > 0, births_age / wy, 0.0)
        out["tfr"] = n * asfr.sum(1)
    return out
