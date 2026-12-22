"""REFERENCE ONLY (the Python the app used before the Rust port, kept for the tests): the SVD component schedules, now `demog::svd`.

SVD component models for mortality and fertility (built from WPP 2024).

Mortality:  log mx(x, sex) = w1 u1(x, sex) + w2 u2(x, sex) + w3 u3(x, sex)
            (one basis for both sexes, stacked female 0..100 then male 0..100)
Fertility:  ASFR(x) = TFR * p(x),  p(x) proportional to max(0, w1 u1 + w2 u2 + w3 u3)
            (w1 fixed at its mean; the shape is renormalised to sum to 1)
Sliders are standardised weights z = (w - mean) / sd across the WPP country-years.
"""

import numpy as np

from popsims import svd_components as C
from lifetable import life_table
from schedules import age_groups

MB = np.array(C.MORT_BASIS).T            # 202 x 3
FB = np.array(C.FERT_BASIS).T            # 35 x 3
MW = {k: np.array(v) for k, v in C.MORT_WEIGHTS.items()}
FW = {k: np.array(v) for k, v in C.FERT_WEIGHTS.items()}
FERT_AGES = np.array(C.FERT_AGES)

MORT_LABELS = ["Level (component 1)", "Child vs. adult (component 2)",
               "Young adult vs. old age (component 3)"]
FERT_LABELS = ["Timing (component 2)", "Spread (component 3)"]


def z_range(kind, j):
    """Slider limits: the 1st and 99th percentiles of the WPP weights, in z units."""
    W = MW if kind == "mort" else FW
    lo = (W["p01"][j] - W["mean"][j]) / W["sd"][j]
    hi = (W["p99"][j] - W["mean"][j]) / W["sd"][j]
    return float(np.floor(lo * 10) / 10), float(np.ceil(hi * 10) / 10)


def mx_single(z):
    """Single-year mx (2, 101) for standardised mortality weights z (3,)."""
    w = MW["mean"] + np.asarray(z, float) * MW["sd"]
    lm = MB @ w
    return np.exp(np.vstack([lm[:101], lm[101:]]))


def aggregate_mx(mx1, n):
    """Single-year hazards -> n-year groups (exact under constant single-year hazards)."""
    if n == 1:
        return mx1
    out = []
    for s in range(2):
        lt = life_table(mx1[s], 1)
        d, L = lt["dx"], lt["Lx"]
        groups = age_groups(n)
        m = []
        for i, a in enumerate(groups):
            hi = groups[i + 1] if i + 1 < len(groups) else len(d)
            m.append(d[a:hi].sum() / L[a:hi].sum())
        out.append(m)
    return np.array(out)


def fx_shape(z2, z3):
    """Proportional fertility schedule by single age 15..49 (sums to 1)."""
    w = FW["mean"].copy()
    w[1] += z2 * FW["sd"][1]
    w[2] += z3 * FW["sd"][2]
    p = np.clip(FB @ w, 0.0, None)
    return p / p.sum()


def fx_groups(tfr, z2, z3, n):
    """ASFR by n-year age group on the app's age grid."""
    p = fx_shape(z2, z3)
    ages = age_groups(n)
    fx = np.zeros(len(ages))
    for i, a in enumerate(ages):
        sel = (FERT_AGES >= a) & (FERT_AGES < a + n)
        fx[i] = tfr * p[sel].sum() / n
    return fx


def make_params(n, tfr, zf2, zf3, zm1, zm2, zm3, srb, label="svd"):
    mx = aggregate_mx(mx_single([zm1, zm2, zm3]), n)
    return dict(n=n, ages=age_groups(n), mx=mx, fx=fx_groups(tfr, zf2, zf3, n), srb=float(srb),
                nu=np.zeros_like(mx), label=label, spec=dict(tfr=tfr, zf2=zf2, zf3=zf3, zm1=zm1, zm2=zm2, zm3=zm3,
                                       srb=srb))
