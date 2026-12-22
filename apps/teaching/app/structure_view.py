"""Drawings of the structure extracts for the SPEHS tab's Structure sub-tab
(docs/design/structure.md): an age–sex pyramid on 1 January of a year, people by the size of
their household, and by year the dependency ratio, the mean household size and children under 15
by where their mother is. The extracts (A_Time_Sex_Age_Population, A_Time_Household_Sizes,
A_Time_Age_Mothers) come from the Rust analyses with 1-year periods and 5-year age groups; this
module only sums their cells and draws."""

import numpy as np
from matplotlib.ticker import MaxNLocator

COL_F, COL_M, GREY = "#c2410c", "#1d4ed8", "#6b7280"
COL_TRUE, COL_REC = "#111827", "#2563eb"
# household sizes shown one by one up to this, then together
BIG = 15


def starts(A):
    """Each age group's starting age, by its label."""
    g = A["AD_Age_Groups"]
    return dict(zip(np.asarray(g["Age_Group"], dtype=object), np.asarray(g["Start_Age"], float)))


def years(A):
    """The analysis's periods (calendar years with 1-year periods)."""
    return list(A["AD_Time_Intervals"]["Time_Interval"])


def _col(A, table, column, **eq):
    t = A[table]
    keep = np.ones(len(t[column]), bool)
    for c, v in eq.items():
        keep &= np.asarray(t[c], dtype=object) == v
    return np.asarray(t[column], float)[keep], {c: np.asarray(t[c], dtype=object)[keep] for c in t}


def pyramid_counts(A, year):
    """(age group labels, women, men): the persons counted on 1 January of `year`."""
    groups = list(A["AD_Age_Groups"]["Age_Group"])
    out = {}
    for sex in ("Female", "Male"):
        v, cols = _col(A, "A_Time_Sex_Age_Population", "Persons", Time_Interval=year, Sex=sex)
        by = dict(zip(cols["Age_Group"], v))
        out[sex] = np.array([by.get(g, 0.0) for g in groups])
    return groups, out["Female"], out["Male"]


def two_sided(ax, xlabel="People", lim=None):
    """Finish a pyramid's axes: age in years up the side, plain counts either way from zero,
    and the two sides named."""
    ax.set_yticks(np.arange(0, 101, 10))
    ax.tick_params(labelsize=8)
    ax.set_ylabel("Age")
    lim = lim or max(1.0, max(abs(v) for v in ax.get_xlim()))
    ticks = [t for t in MaxNLocator(nbins=6, integer=True).tick_values(-lim, lim)
             if abs(t) <= lim]
    ax.set_xticks(ticks, [f"{abs(int(t)):,}" for t in ticks])
    ax.set_xlim(-lim, lim)
    ax.set_xlabel(xlabel)
    ax.axvline(0, color=GREY, lw=0.6)
    for x, ha, name in ((0.02, "left", "Men"), (0.98, "right", "Women")):
        ax.text(x, 0.97, name, transform=ax.transAxes, va="top", ha=ha, fontsize=9)


def draw_pyramid(ax, A, year, title, xmax=None):
    """Women to the right, men to the left, by 5-year age group."""
    groups, w, m = pyramid_counts(A, year)
    n = w.sum() + m.sum()
    start = starts(A)
    y = np.array([start[g] for g in groups]) + 2.5        # each bar spans its five years of age
    ax.barh(y, -m, color=COL_M, height=4.3)
    ax.barh(y, w, color=COL_F, height=4.3)
    lim = xmax or max(1.0, float(max(w.max(initial=0), m.max(initial=0)))) * 1.05
    two_sided(ax, lim=lim)
    ax.set_ylim(0, 105)
    ax.set_title(f"{title}\n{int(n):,} people on 1 January {year}", fontsize=10)
    if not n:
        ax.text(0.5, 0.5, "No one recorded yet: the HDSS's first round\nhas not reached anyone",
                transform=ax.transAxes, ha="center", va="center", fontsize=9, color=GREY)
    return lim


def household_shares(A, year):
    """(sizes 1..BIG, the share (%) of people in households of each size, BIG meaning BIG or
    more), and the mean size."""
    t = A["A_Time_Household_Sizes"]
    k = np.asarray(t["Time_Interval"], dtype=object) == year
    size = np.asarray(t["Household_Size"])[k]
    persons = np.asarray(t["Persons"], float)[k]
    households = np.asarray(t["Households"], float)[k]
    sizes = np.arange(1, BIG + 1)
    share = np.array([persons[(size == s) if s < BIG else (size >= BIG)].sum() for s in sizes])
    total = persons.sum()
    mean = total / households.sum() if households.sum() else np.nan
    return sizes, (100 * share / total if total else share * 0.0), mean


def draw_households(ax, As, year):
    """People by the size of their household, the complete history beside the record."""
    width = 0.4
    for k, (A, label, col) in enumerate(As):
        sizes, share, mean = household_shares(A, year)
        ax.bar(sizes + (k - 0.5) * width, share, width=width, color=col,
               label=f"{label} (mean size {mean:.1f})" if np.isfinite(mean) else label)
    ax.set_xticks(np.arange(1, BIG + 1),
                  [str(s) if s < BIG else f"{BIG}+" for s in range(1, BIG + 1)], fontsize=8)
    ax.set_xlabel("Household size")
    ax.set_ylabel("% of people")
    ax.set_title(f"People by the size of their household, 1 January {year}", fontsize=10)
    ax.legend(fontsize=8, frameon=False)
    ax.grid(alpha=0.25, axis="y")


def by_year(A):
    """By year: the dependency ratio, the mean household size, and of children under 15 the
    shares (%) with their mother in their household and with their mother dead."""
    ys = years(A)
    out = {k: [] for k in ("dependency", "household", "with_mother", "mother_dead")}
    pop = A["A_Time_Sex_Age_Population"]
    t, g = np.asarray(pop["Time_Interval"], dtype=object), np.asarray(pop["Age_Group"], dtype=object)
    n = np.asarray(pop["Persons"], float)
    at = starts(A)
    start = np.array([at[x] for x in g])
    M = A["A_Time_Age_Mothers"]
    mt, mg = np.asarray(M["Time_Interval"], dtype=object), np.asarray(M["Age_Group"], dtype=object)
    for y in ys:
        k = t == y
        young, old = n[k & (start < 15)].sum(), n[k & (start >= 65)].sum()
        work = n[k & (start >= 15) & (start < 65)].sum()
        out["dependency"].append(100 * (young + old) / work if work else np.nan)
        out["household"].append(household_shares(A, y)[2])
        c = (mt == y) & (np.array([at[x] for x in mg]) < 15)
        kids = np.asarray(M["Persons"], float)[c].sum()
        for key, col in (("with_mother", "Mother_Here"), ("mother_dead", "Mother_Dead")):
            out[key].append(100 * np.asarray(M[col], float)[c].sum() / kids if kids else np.nan)
    return ys, {k: np.array(v, float) for k, v in out.items()}


PANELS = (("dependency", "Dependency ratio (0–14 and 65+ per 100 aged 15–64)"),
          ("household", "Mean household size"),
          ("with_mother", "Children under 15 living with their mother (%)"),
          ("mother_dead", "Children under 15 whose mother has died (%)"))


def draw_by_year(axes, As):
    """Four panels by year: each line one database."""
    for ax, (key, title) in zip(np.ravel(axes), PANELS):
        for A, label, col, ls in As:
            ys, v = by_year(A)
            ax.plot([int(y.split("-")[0]) for y in ys], v[key], color=col, lw=1.8, ls=ls,
                    label=label)
        ax.set_title(title, fontsize=9.5)
        ax.grid(alpha=0.25)
    np.ravel(axes)[0].legend(fontsize=8, frameon=False)
