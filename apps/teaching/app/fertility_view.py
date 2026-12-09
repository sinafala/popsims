"""Fertility by year for the SPEHS tab's Rates sub-tab (the app list's item 6): the total fertility
rate and the mean age at childbearing, from A_Time_Sex_Age_Rates (mothers' births and women's
observed person-years by age group); and conceptions, pregnancy losses and births per 1,000
women 15-49, from A_Time_Sex_Age_Event_Rates. The complete history beside the record (the HDSS
records births, but not conceptions or pregnancy losses). The analyses (Rust, 1-year periods and
5-year age groups) give the counts; this module only sums them and draws."""

import numpy as np
from matplotlib.ticker import MaxNLocator

GREY = "#6b7280"
# The Gwembe Tonga sample (Clark 2001, Table 39, p. 142): the TFR and the mean age of the
# fertility schedule (docs/design/v0.2-demography.md, section 2)
GWEMBE_TFR, GWEMBE_MAC = 5.50, 29.2
# event kinds (A_Time_Sex_Age_Event_Rates' labels) drawn per 1,000 women, and their styles
KINDS = (("Conception", "Conceptions", ":"), ("Birth", "Births", "-"),
         ("Pregnancy loss", "Losses", "-."))


def _cells(A, table, year, columns, **eq):
    """Women's rows of `year` in `table`: (age group starts, widths, each column summed by age
    group), in the age groups' order."""
    g = A["AD_Age_Groups"]
    groups = list(np.asarray(g["Age_Group"], dtype=object))
    start = np.asarray(g["Start_Age"], float)
    width = np.asarray(g["Stop_Age"], float) - start
    t = A[table]
    k = (np.asarray(t["Time_Interval"], dtype=object) == year) & \
        (np.asarray(t["Sex"], dtype=object) == "Female")
    for c, v in eq.items():
        k &= np.asarray(t[c], dtype=object) == v
    at = {x: i for i, x in enumerate(groups)}
    rows = [at[x] for x in np.asarray(t["Age_Group"], dtype=object)[k]]
    out = []
    for c in columns:
        v = np.zeros(len(groups))
        np.add.at(v, rows, np.asarray(t[c], float)[k])
        out.append(v)
    return start, width, out


def asfr(A, year):
    """(age group starts, widths, births per woman-year in each; missing where no person-time)."""
    start, width, (b, py) = _cells(A, "A_Time_Sex_Age_Rates", year,
                                   ("Births_Observed", "Person_Years_Observed"))
    with np.errstate(invalid="ignore", divide="ignore"):
        return start, width, np.where(py > 0, b / py, np.nan)


def tfr(A, year):
    """The total fertility rate: the age-specific rates times the groups' widths, summed."""
    _, width, f = asfr(A, year)
    ok = np.isfinite(f)
    return float(np.sum(f[ok] * width[ok])) if ok.any() else np.nan


def mean_age(A, year):
    """The mean age of the fertility schedule: the groups' midpoints weighted by their rates."""
    start, width, f = asfr(A, year)
    w = np.where(np.isfinite(f), f * width, 0.0)
    return float(np.sum((start + width / 2) * w) / w.sum()) if w.sum() > 0 else np.nan


def per_1000_women(A, year, kind, lo=15, hi=50):
    """Events of `kind` to women aged `lo` to `hi` per 1,000 of their observed woman-years."""
    start, _, (n, py) = _cells(A, "A_Time_Sex_Age_Event_Rates", year, ("Events", "Person_Years"),
                               Event_Kind=kind)
    k = (start >= lo) & (start < hi)
    return 1000 * n[k].sum() / py[k].sum() if py[k].sum() > 0 else np.nan


def lost(A):
    """Pregnancy losses per conception, over the whole record (women of every age); missing if
    the database records no conceptions."""
    t = A["A_Time_Sex_Age_Event_Rates"]
    kind = np.asarray(t["Event_Kind"], dtype=object)
    n = np.asarray(t["Events"], float) * (np.asarray(t["Sex"], dtype=object) == "Female")
    conceptions = n[kind == "Conception"].sum()
    return n[kind == "Pregnancy loss"].sum() / conceptions if conceptions else np.nan


def by_year(A):
    """(years, {measure: one value a year})."""
    ys = list(A["AD_Time_Intervals"]["Time_Interval"])
    out = {"tfr": [tfr(A, y) for y in ys], "mac": [mean_age(A, y) for y in ys]}
    for kind, _, _ in KINDS:
        out[kind] = [per_1000_women(A, y, kind) for y in ys]
    return [int(y.split("-")[0]) for y in ys], {k: np.array(v, float) for k, v in out.items()}


def recorded(v, kind):
    """Whether a database records events of `kind` (the record has no conceptions or losses)."""
    return bool(np.nansum(v[kind]) > 0)


def draw(axes, As):
    """Three panels by year: the TFR; the mean age at childbearing; conceptions, births and
    pregnancy losses per 1,000 women 15–49. `As`: (analyses, label, colour, line style), the
    complete history first, its lines labelled by kind alone; its births take its line style
    (dashed), conceptions and losses their own (only it has them)."""
    top = 0.0
    for i, (A, label, col, ls) in enumerate(As):
        ys, v = by_year(A)
        axes[0].plot(ys, v["tfr"], color=col, ls=ls, lw=1.8, label=label)
        axes[1].plot(ys, v["mac"], color=col, ls=ls, lw=1.8, label=label)
        for kind, name, kls in KINDS:
            if recorded(v, kind):
                first = i == 0
                axes[2].plot(ys, v[kind], color=col, ls=kls if first and kind != "Birth" else ls,
                             lw=1.8 if kind == "Birth" else 1.3,
                             label=name if first else f"{name} ({label.lower()})")
                top = max(top, float(np.nanmax(v[kind])))
    for ax, ref, title in ((axes[0], GWEMBE_TFR, "Total fertility rate (children per woman)"),
                           (axes[1], GWEMBE_MAC, "Mean age at childbearing (years)"),
                           (axes[2], None, "Per 1,000 women 15–49 a year")):
        if ref is not None:
            ax.axhline(ref, color=GREY, lw=7, alpha=0.3, zorder=0)
        ax.set_title(title, fontsize=9.5)
        ax.grid(alpha=0.25)
        ax.xaxis.set_major_locator(MaxNLocator(integer=True, nbins=5))
    axes[0].plot([], [], color=GREY, lw=7, alpha=0.3, label="Gwembe sample (Table 39)")
    axes[0].set_ylim(0, max(axes[0].get_ylim()[1], GWEMBE_TFR * 1.25))
    axes[0].legend(fontsize=8, frameon=False, loc="lower left")
    if top > 0:
        axes[2].set_ylim(0, top * 1.45)
        axes[2].legend(fontsize=7, frameon=False, loc="upper center", ncol=2)
