"""REFERENCE ONLY (the Python the app used before the Rust port, kept for the tests): age groups (now `demog::ages`) and the Siler/Brass mortality and beta fertility schedules, which the app no longer used (its schedules come from the SVD models); the tests still use them to make parameters.

Input schedules: mortality (Brass logit on a Siler standard) and fertility (beta shape).

Everything the simulators use is reduced to three things per age group:
  mx[sex, g]  piecewise-constant mortality hazard (deaths per person-year)
  fx[g]       age-specific fertility rate for women (births per woman-year)
  srb         sex ratio at birth (males per female birth)
Age groups have equal width n (1 or 5 years) with an open last group at OPEN_AGE+.
"""

import numpy as np

from lifetable import life_table

OPEN_AGE = 100          # last (open) age group starts here
MAX_AGE = 120.0         # end of the fine grid used to build schedules
GRID_STEP = 1.0 / 52.0  # weekly grid for integrating the standard

FEMALE, MALE = 0, 1


def age_groups(n):
    """Lower bounds of the age groups 0, n, 2n, ..., OPEN_AGE (last is open)."""
    if n not in (1, 5):
        raise ValueError("age-group width must be 1 or 5")
    return np.arange(0, OPEN_AGE + n, n)


# --------------------------------------------------------------------------- mortality

# Siler hazard mu(x) = a1 exp(-b1 x) + a2 + a3 exp(b3 x): a smooth, plausible standard
# (infant/child decline + constant + Gompertz senescence). Its e0 is about 64 years.
SILER_STANDARD = dict(a1=0.06, b1=1.2, a2=0.0015, a3=4.0e-5, b3=0.095)


def _grid():
    return np.arange(0.0, MAX_AGE + GRID_STEP / 2, GRID_STEP)


def siler_survival(x, a1, b1, a2, a3, b3):
    """Survivorship l(x) for the Siler hazard (closed-form cumulative hazard)."""
    H = a1 / b1 * (1.0 - np.exp(-b1 * x)) + a2 * x + a3 / b3 * (np.exp(b3 * x) - 1.0)
    return np.exp(-H)


def brass_logit_l(ls, alpha, beta=1.0):
    """Brass relational logit: Y(x) = alpha + beta * Ys(x), Y = 0.5 ln((1-l)/l)."""
    ls = np.clip(ls, 1e-300, 1.0)
    with np.errstate(divide="ignore"):
        ys = 0.5 * np.log((1.0 - ls) / ls)
    y = alpha + beta * ys
    l = 1.0 / (1.0 + np.exp(2.0 * y))
    l[ls >= 1.0] = 1.0
    return l


def mx_from_survival(x, l, n):
    """Occurrence/exposure rates by age group from a survival curve on a fine grid."""
    ages = age_groups(n)
    mx = np.empty(len(ages))
    for i, a in enumerate(ages):
        hi = ages[i + 1] if i + 1 < len(ages) else MAX_AGE
        sel = (x >= a - 1e-9) & (x <= hi + 1e-9)
        xs, ls = x[sel], l[sel]
        L = np.trapezoid(ls, xs) if hasattr(np, "trapezoid") else np.trapz(ls, xs)
        d = ls[0] - (ls[-1] if i + 1 < len(ages) else 0.0)
        mx[i] = d / L if L > 0 else 1.0
    return mx


def mx_for_e0(e0, n, beta=1.0, standard=SILER_STANDARD):
    """Brass-logit alpha chosen so the constant-hazard life table at width n has e0 exactly."""
    x = _grid()
    ls = siler_survival(x, **standard)

    def e0_of(alpha):
        mx = mx_from_survival(x, brass_logit_l(ls, alpha, beta), n)
        return life_table(mx, n)["ex"][0], mx

    lo, hi = -3.0, 3.0  # alpha range: lo -> very low mortality, hi -> very high
    e_lo, _ = e0_of(lo)
    e_hi, _ = e0_of(hi)
    if not (e_hi <= e0 <= e_lo):
        raise ValueError(f"e0 must lie between {e_hi:.1f} and {e_lo:.1f}")
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        e_mid, mx = e0_of(mid)
        if e_mid > e0:
            lo = mid
        else:
            hi = mid
        if abs(e_mid - e0) < 1e-7:
            break
    return mx


# --------------------------------------------------------------------------- fertility

FERT_MIN, FERT_MAX = 15.0, 50.0


def fx_beta(tfr, mac, sd, n):
    """ASFR by age group: TFR times a beta density on [15, 50] with mean mac and s.d. sd."""
    ages = age_groups(n)
    width = FERT_MAX - FERT_MIN
    m = (mac - FERT_MIN) / width
    v = (sd / width) ** 2
    k = m * (1.0 - m) / v - 1.0
    if not (0 < m < 1) or k <= 0:
        raise ValueError("mean age and spread of childbearing are incompatible")
    a, b = m * k, (1.0 - m) * k
    x = np.linspace(FERT_MIN, FERT_MAX, 7001)[1:-1]
    dens = (x - FERT_MIN) ** (a - 1) * (FERT_MAX - x) ** (b - 1)
    dx = x[1] - x[0]
    dens /= dens.sum() * dx
    fx = np.zeros(len(ages))
    for i, lo in enumerate(ages):
        hi = lo + n
        sel = (x >= lo) & (x < hi)
        fx[i] = tfr * dens[sel].sum() * dx / n
    fx *= tfr / (n * fx.sum())  # remove grid rounding so TFR is exact
    return fx


def max_sd(mac):
    """Largest s.d. that keeps the beta schedule single-peaked (both shape parameters >= 1)."""
    width = FERT_MAX - FERT_MIN
    m = (mac - FERT_MIN) / width
    mmin = min(m, 1.0 - m)
    return width * np.sqrt(m * (1.0 - m) / (1.0 + 1.0 / mmin))


# --------------------------------------------------------------------------- bundle

def make_params(n, tfr, mac, sd, srb, e0_f, e0_m, label="sliders"):
    """Everything the simulators need, as one dict."""
    mx = np.vstack([mx_for_e0(e0_f, n), mx_for_e0(e0_m, n)])
    return dict(n=n, ages=age_groups(n), mx=mx, fx=fx_beta(tfr, mac, sd, n), srb=float(srb),
                nu=np.zeros_like(mx), label=label, spec=dict(tfr=tfr, mac=mac, sd=sd, srb=srb, e0_f=e0_f, e0_m=e0_m))


def read_schedule_csv(text, default_srb):
    """Parse an uploaded CSV: columns age, mx_female, mx_male, fx and optionally srb."""
    import csv
    import io

    rows = list(csv.DictReader(io.StringIO(text.lstrip("﻿"))))
    if not rows:
        raise ValueError("the file has no data rows")
    cols = {c.strip().lower(): c for c in rows[0].keys() if c is not None}
    need = ["age", "mx_female", "mx_male", "fx"]
    missing = [c for c in need if c not in cols]
    if missing:
        raise ValueError("missing column(s): " + ", ".join(missing))

    def col(name):
        return [float(r[cols[name]]) for r in rows]

    srb = default_srb
    if "srb" in cols and rows[0][cols["srb"]].strip():
        srb = float(rows[0][cols["srb"]])
    return params_from_table(col("age"), col("mx_female"), col("mx_male"), col("fx"), srb)


def params_from_table(ages, mx_f, mx_m, fx, srb, label="uploaded"):
    """Build a parameter dict from uploaded columns (equal-width groups, last open)."""
    ages = np.asarray(ages, dtype=float)
    widths = np.diff(ages)
    if len(ages) < 3 or not np.allclose(widths, widths[0]) or widths[0] not in (1, 5):
        raise ValueError("ages must be equally spaced lower bounds, 1 or 5 years apart")
    n = int(widths[0])
    if ages[0] != 0:
        raise ValueError("ages must start at 0")
    mx = np.vstack([np.asarray(mx_f, float), np.asarray(mx_m, float)])
    fx = np.asarray(fx, float)
    if (mx <= 0).any() or (fx < 0).any():
        raise ValueError("mx must be > 0 and fx >= 0")
    return dict(n=n, ages=ages.astype(int), mx=mx, fx=fx, srb=float(srb), nu=np.zeros_like(mx),
                label=label,
                spec=dict(tfr=float(n * fx.sum()), srb=srb))
