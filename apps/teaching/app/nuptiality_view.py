"""Drawings of marital status (A_Time_Sex_Age_Marital_Status, spec 4.18) for the SPEHS tab's
Partnerships sub-tab (the app list's item 5): proportions married by age on 1 January of a year,
against the Gwembe sample; and by year the share of women married, polygyny, the singulate mean
age at marriage and the share of women formerly married. The extract comes from the Rust
analyses with 1-year periods and 5-year age groups; this module only sums its cells and draws."""

import numpy as np

from structure_view import starts

MARRIED = ("married, 1 spouse", "married, 2+ spouses")
GREY = "#6b7280"
# The Gwembe Tonga sample's proportions currently married, 1957-95 averages (Clark 2001, Tables
# 31-32, as engines/CONTRACT-v0.3.md gives them): (sex, first age, last age, proportion)
GWEMBE = (("Female", 10, 14, 0.01), ("Female", 15, 19, 0.24), ("Female", 20, 24, 0.72),
          ("Female", 25, 29, 0.80), ("Female", 30, 44, 0.79),
          ("Male", 10, 14, 0.00), ("Male", 15, 19, 0.02), ("Male", 20, 24, 0.26),
          ("Male", 25, 29, 0.61), ("Male", 30, 34, 0.72))


def counts(A, year, sex):
    """{age group start: {status: persons}} on 1 January of `year`, for one sex."""
    M = A["A_Time_Sex_Age_Marital_Status"]
    k = (np.asarray(M["Time_Interval"], dtype=object) == year) & \
        (np.asarray(M["Sex"], dtype=object) == sex)
    at = starts(A)
    out = {}
    for g, st, n in zip(np.asarray(M["Age_Group"], dtype=object)[k],
                        np.asarray(M["Status"], dtype=object)[k],
                        np.asarray(M["Persons"], float)[k]):
        out.setdefault(at[g], {}).setdefault(st, 0.0)
        out[at[g]][st] += n
    return out


def married_by_age(A, year, sex, top=65):
    """(age group starts below `top`, the proportion currently married in each)."""
    c = counts(A, year, sex)
    ages = sorted(a for a in c if a < top)
    p = [sum(c[a].get(s, 0) for s in MARRIED) / sum(c[a].values()) if sum(c[a].values())
         else np.nan for a in ages]
    return np.array(ages), np.array(p)


def share(A, year, sex, statuses, lo=15, hi=50):
    c = counts(A, year, sex)
    ages = [a for a in c if lo <= a < hi]
    tot = sum(sum(c[a].values()) for a in ages)
    return 100 * sum(c[a].get(s, 0) for a in ages for s in statuses) / tot if tot else np.nan


def smam(A, year, sex):
    """The singulate mean age at marriage (Hajnal): from the proportions never married S(x) in
    the 5-year groups 15-19 to 45-49, and S(50) the mean of 45-49 and 50-54:
    (15 + 5 Σ S(x) - 50 S(50)) / (1 - S(50))."""
    c = counts(A, year, sex)

    def single(a):
        n = sum(c.get(a, {}).values())
        return c[a].get("never married", 0) / n if n else np.nan
    s = [single(a) for a in range(15, 50, 5)]
    s50 = np.nanmean([single(45), single(50)])
    if np.isnan(s).any() or not np.isfinite(s50) or s50 >= 1:
        return np.nan
    return (15 + 5 * sum(s) - 50 * s50) / (1 - s50)


def polygyny(A, year):
    """The share (%) of married men with two or more wives."""
    c = counts(A, year, "Male")
    two = sum(v.get("married, 2+ spouses", 0) for v in c.values())
    one = sum(v.get("married, 1 spouse", 0) for v in c.values())
    return 100 * two / (one + two) if one + two else np.nan


def draw_by_age(axes, As, year):
    """Proportions currently married by age, women and men, each database a line; the Gwembe
    sample's averages as black marks."""
    for ax, sex, title in ((axes[0], "Female", "Women"), (axes[1], "Male", "Men")):
        for A, label, col, ls in As:
            a, p = married_by_age(A, year, sex)
            ax.plot(a + 2.5, p, color=col, ls=ls, lw=1.8, marker="o", ms=3, label=label)
        g = [(lo, hi, v) for s, lo, hi, v in GWEMBE if s == sex]
        for lo, hi, v in g:
            ax.plot([lo, hi + 1], [v, v], color="black", lw=2.5, solid_capstyle="butt")
        ax.plot([], [], color="black", lw=2.5, label="Gwembe sample, 1957–95")
        ax.set_ylim(0, 1)
        ax.set_xlabel("Age")
        ax.set_title(f"{title} currently married, 1 January {year}", fontsize=10)
        ax.grid(alpha=0.25)
    axes[0].set_ylabel("Proportion married")
    axes[0].legend(fontsize=8, frameon=False, loc="lower right")


PANELS = (("married", "Women 15–49 married (%)"), ("polygyny", "Married men with 2+ wives (%)"),
          ("smam", "Singulate mean age at marriage (years)"),
          ("formerly", "Women 15–49 formerly married (%)"))


def by_year(A):
    ys = list(A["AD_Time_Intervals"]["Time_Interval"])
    out = {"married": [share(A, y, "Female", MARRIED) for y in ys],
           "polygyny": [polygyny(A, y) for y in ys],
           "smam_f": [smam(A, y, "Female") for y in ys],
           "smam_m": [smam(A, y, "Male") for y in ys],
           "formerly": [share(A, y, "Female", ("formerly married",)) for y in ys]}
    return [int(y.split("-")[0]) for y in ys], {k: np.array(v, float) for k, v in out.items()}


def draw_by_year(axes, As):
    for ax, (key, title) in zip(np.ravel(axes), PANELS):
        for A, label, col, ls in As:
            ys, v = by_year(A)
            if key == "smam":
                ax.plot(ys, v["smam_f"], color=col, ls=ls, lw=1.8, label=f"{label}, women")
                ax.plot(ys, v["smam_m"], color=col, ls=ls, lw=1.0, alpha=0.6,
                        label=f"{label}, men")
            else:
                ax.plot(ys, v[key], color=col, ls=ls, lw=1.8, label=label)
        ax.set_title(title, fontsize=9.5)
        ax.grid(alpha=0.25)
    np.ravel(axes)[0].legend(fontsize=8, frameon=False)
    np.ravel(axes)[2].legend(fontsize=7, frameon=False)
