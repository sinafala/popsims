"""REFERENCE ONLY (the Python the app used before the Rust port, kept for the tests): the Rogers-Castro migration schedules, now `demog::migration`.

Migration schedules: a Rogers-Castro model age shape times a level.

  shape(a) = child * exp(-a1 (a + 1/2)) + labour(a - peak) + const,  a = 0..100,
  labour(u) = exp(-a2 u - (a2/l2) (exp(-l2 u) - 1))   (1 at u = 0, its peak),
scaled so its largest value is 1 (since 1.0.2: before, the labour component was
exp(-a2 (x - peak) - exp(-l2 (x - peak))) at x = a + 1/2 and const was 0.04), then
  nu_male(x)   = level / 1000 * shape(x)
  nu_female(x) = ratio * nu_male(x)
nu is a net migration rate per person-year: positive = net in-migration, negative = net out.
The SPEHS tab uses separate out- and in-migration rates (rates(), below), both per
person-year of the area's residents; their difference is the net rate the CCPMs use.
(Rogers & Castro 1981, Model Migration Schedules, IIASA RR-81-30.)
"""

import numpy as np

from schedules import age_groups

A1, A2, L2, CONST = 0.10, 0.12, 0.40, 0.08
SINGLE_AGES = np.arange(0, 101)


def rogers_castro_shape(peak, child, ages=SINGLE_AGES):
    a = np.asarray(ages, float)
    u = a - peak
    s = child * np.exp(-A1 * (a + 0.5)) + np.exp(-A2 * u - A2 / L2 * (np.exp(-L2 * u) - 1)) + CONST
    return s / s.max()


def to_groups(single, n):
    """Average single-year values 0..100 into n-year groups (last group open)."""
    if n == 1:
        return single.copy()
    groups = age_groups(n)
    out = np.empty(len(groups))
    for i, a in enumerate(groups):
        hi = groups[i + 1] if i + 1 < len(groups) else len(single)
        out[i] = single[a:hi].mean()
    return out


def nu_schedule(level, peak, child, ratio, n):
    """Net migration rates (2, G): rows female, male."""
    male = level / 1000.0 * rogers_castro_shape(peak, child)
    return np.vstack([to_groups(ratio * male, n), to_groups(male, n)])


def rates(out_level, in_level, peak, child, ratio, n):
    """Out- and in-migration rates (2, G) each, per resident person-year, same age shape."""
    return (nu_schedule(out_level, peak, child, ratio, n),
            nu_schedule(in_level, peak, child, ratio, n))


def split(params):
    """Out and in rates of a parameter dict; from the net rate when they are not given."""
    if "out" in params and "inr" in params:
        return np.asarray(params["out"]), np.asarray(params["inr"])
    nu = np.asarray(params["nu"])
    return np.maximum(-nu, 0.0), np.maximum(nu, 0.0)
