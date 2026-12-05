"""REFERENCE ONLY (the Python the app used before the Rust port, kept for the equivalence
tests): period life table from piecewise-constant hazards.

Within each closed age group [x, x+n) the hazard is constant at mx, so
  qx = 1 - exp(-n mx),  ax = 1/mx - n exp(-n mx) / (1 - exp(-n mx)),
and the open group has Lx = lx / mx.  Radix l0 = 1.
"""

import numpy as np


def life_table(mx, n):
    mx = np.asarray(mx, dtype=float)
    G = len(mx)
    qx = np.empty(G)
    ax = np.empty(G)
    nm = n * mx[:-1]
    qx[:-1] = -np.expm1(-nm)
    with np.errstate(divide="ignore", invalid="ignore"):
        ax[:-1] = np.where(nm > 1e-12, 1.0 / mx[:-1] - n * np.exp(-nm) / qx[:-1], n / 2.0)
    qx[-1] = 1.0
    ax[-1] = 1.0 / mx[-1]
    lx = np.empty(G)
    lx[0] = 1.0
    for g in range(1, G):
        lx[g] = lx[g - 1] * (1.0 - qx[g - 1])
    dx = lx * qx
    Lx = np.empty(G)
    Lx[:-1] = n * (lx[:-1] - dx[:-1]) + ax[:-1] * dx[:-1]
    Lx[-1] = lx[-1] / mx[-1]
    Tx = np.cumsum(Lx[::-1])[::-1]
    ex = Tx / lx
    return dict(mx=mx, qx=qx, ax=ax, lx=lx, dx=dx, Lx=Lx, Tx=Tx, ex=ex)


def survival_ratios(lt, n):
    """Projection survival ratios used by the CCPM (Preston, Heuveline & Guillot 2001, ch. 6).

    S[g]  : share of people in group g at t who are in group g+1 at t+n (g < G-2)
    S[G-2]: applies to both the last closed group and the open group: T_open / T_{G-2}
    S[G-1]: same value, so the open group can be handled uniformly
    b     : share of births in (t, t+n) alive in group 0 at t+n, L0 / (n l0)
    """
    L, T = lt["Lx"], lt["Tx"]
    G = len(L)
    S = np.empty(G)
    S[:G - 2] = L[1:G - 1] / L[:G - 2]
    S[G - 2] = T[G - 1] / T[G - 2]
    S[G - 1] = S[G - 2]
    b = L[0] / (n * lt["lx"][0])
    return S, b
