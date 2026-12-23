"""The SPEHS tab's year-by-year table (the app plan's item 1): one row per calendar year of the
record, for the complete history and for what the HDSS recorded.

- **The population at the start of the year** (complete history only) comes from the run's yearly
  snapshots (`pop.series`, the Rust engine's own): the day of each year on which the record began,
  1 January unless the calendar date of year 0 is another. The events are always of calendar
  years, so with another date the first and last rows' are of part of a year (`spans`).
- **The year's events and rates**, in both databases, come from the SPEHR analyses with 1-year
  periods (Rust): events to people while observed (in the complete history, while in the area),
  over the person-years observed. The two tables count alike, so they can be compared row by
  row. Marriages, separations and affairs are counted for the woman, so each counts once.

This module only sums the analyses' cells by period and formats them."""

import json as _json

import numpy as np

# (key, heading, format): the columns of each table, in order
STOCKS = (("people", "People in the area, start of year", "n"), ("away", "Away, alive", "n"),
          ("households", "Households", "n"), ("hh_size", "Mean household size", "f2"),
          ("married", "Women 15–49 married (%)", "f1"),
          ("affair", "Adults 15–49 in an affair (%)", "f1"),
          ("polygyny", "Married men with 2+ wives (%)", "f1"),
          ("hiv", "HIV prevalence 15–49 (%)", "f1"))
EVENTS = (("py", "Person-years", "f0"), ("births", "Births", "n"), ("cbr", "Birth rate (‰)", "f1"),
          ("deaths", "Deaths", "n"), ("cdr", "Death rate (‰)", "f1"),
          ("in", "In-migrations", "n"), ("out", "Out-migrations", "n"),
          ("marriages", "Marriages", "n"), ("separations", "Separations", "n"))
HISTORY_ONLY = (("aids", "AIDS deaths", "n"), ("affairs", "Affairs begun", "n"),
                ("infections", "HIV infections", "n"), ("mtct", "of them mother-to-child", "n"))
RECORDED_ONLY = (("aids", "AIDS deaths (VA)", "n"), ("tested", "HIV tests done", "n"),
                 ("positive", "Positive (%)", "f1"))
HISTORY = (("year", "Year", "s"),) + STOCKS + EVENTS + HISTORY_ONLY
RECORDED = (("year", "Year", "s"),) + EVENTS + RECORDED_ONLY


def _by_period(A, table, column, where=None):
    """The sum of `column` of `table` in each period of the analysis, in period order."""
    labels = list(A["AD_Time_Intervals"]["Time_Interval"])
    t = A[table]
    keep = np.ones(len(t[column]), bool) if where is None else where(t)
    lab = np.asarray(t["Time_Interval"], dtype=object)[keep]
    val = np.asarray(t[column], dtype=float)[keep]
    return np.array([val[lab == p].sum() for p in labels])


def spans(A):
    """The analysis's periods in years since the record's start: (their midpoints, their
    lengths). With 1-year periods and a record that begins on 1 January, k + 0.5 and 1; with
    another date the first and last are part of a year. A length within a week of a year is 1
    (a calendar year has 365 or 366 days)."""
    T = A["AD_Time_Intervals"]
    a, b = (np.asarray(T[c]).astype("datetime64[s]").astype(np.int64) / (365.25 * 86400)
            for c in ("Start_Date", "Stop_Date"))
    size = b - a
    return (a + b) / 2 - a[0], np.where(np.abs(size - 1) < 7 / 365.25, 1.0, size)


def _kind(A, kind, women=False):
    def where(t):
        k = np.asarray(t["Event_Kind"], dtype=object) == kind
        return k & (np.asarray(t["Sex"], dtype=object) == "Female") if women else k
    return _by_period(A, "A_Time_Sex_Age_Event_Rates", "Events", where)


def _per_1000(n, py):
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(py > 0, 1000.0 * n / np.where(py > 0, py, 1.0), np.nan)


def _events(A):
    """The year's events and rates (EVENTS), as arrays by period."""
    women = lambda t: np.asarray(t["Sex"], dtype=object) == "Female"  # noqa: E731
    py = _by_period(A, "A_Time_Sex_Age_Rates", "Person_Years_Observed")
    births = _by_period(A, "A_Time_Sex_Age_Rates", "Births_Observed", women)
    deaths = _by_period(A, "A_Time_Sex_Age_Rates", "Deaths_Observed")
    return {"py": py, "births": births, "cbr": _per_1000(births, py), "deaths": deaths,
            "cdr": _per_1000(deaths, py), "in": _kind(A, "In-migration"),
            "out": _kind(A, "Out-migration"), "marriages": _kind(A, "Marriage", women=True),
            "separations": _kind(A, "Separation", women=True)}


def history(pop, A):
    """The complete history's table: {key: array by year}, with "year" the period labels and a
    last row, "End", for the population at the end of the record. `A`: the truth database's
    analyses with 1-year periods."""
    years = list(A["AD_Time_Intervals"]["Time_Interval"])
    n = len(years)
    S = pop.series
    snaps = [S[k] if k < len(S) else None for k in range(n)] + [S[-1]]

    def stock(f):
        return np.array([np.nan if s is None else f(s) for s in snaps], float)

    def share(a, b):
        return stock(lambda s: 100.0 * s[a] / s[b] if s[b] else np.nan)

    out = {"year": years + ["End"], "people": stock(lambda s: s["residents"]),
           "away": stock(lambda s: s["away"]), "households": stock(lambda s: s["households"]),
           "hh_size": stock(lambda s: s["mean_hh_size"]),
           "married": share("married_women_15_49", "women_15_49"),
           "affair": share("in_affair_15_49", "adults_15_49"),
           "polygyny": share("polygynous_men", "married_men"),
           "hiv": share("hiv_15_49", "adults_15_49")}
    inc = "A_HIV_Incidence"
    src = lambda s: lambda t: np.asarray(t["Source"], dtype=object) == s  # noqa: E731
    ev = dict(_events(A), aids=_kind(A, "Death: AIDS"), affairs=_kind(A, "Affair", women=True),
              mtct=_by_period(A, inc, "New_Infections", src("mother-to-child")))
    ev["infections"] = _by_period(A, inc, "New_Infections", src("infections")) + ev["mtct"]
    for k, v in ev.items():
        out[k] = np.append(v, np.nan)
    return out


def totals(A):
    """The complete history's events over the whole record, in the area (as the year-by-year
    table counts them): {births, losses, deaths, aids, marriages, separations, affairs,
    infections, in, out}. `A`: the truth database's analyses with 1-year periods."""
    ev = dict(_events(A), aids=_kind(A, "Death: AIDS"), affairs=_kind(A, "Affair", women=True),
              losses=_kind(A, "Pregnancy loss", women=True))
    inc = "A_HIV_Incidence"
    ev["infections"] = _by_period(A, inc, "New_Infections")
    keys = ("births", "losses", "deaths", "aids", "marriages", "separations", "affairs",
            "infections", "in", "out")
    return {k: int(round(float(np.nansum(ev[k])))) for k in keys}


def recorded(A):
    """What the HDSS recorded: {key: array by year}. `A`: the observed database's analyses with
    1-year periods."""
    out = {"year": list(A["AD_Time_Intervals"]["Time_Interval"])}
    out.update(_events(A))
    out["aids"] = _kind(A, "Death (VA): AIDS")
    tested = _by_period(A, "A_HIV_Prevalence", "Tested")
    out["tested"] = tested
    out["positive"] = np.where(tested > 0, 100.0 * _by_period(A, "A_HIV_Prevalence", "Positive")
                               / np.where(tested > 0, tested, 1.0), np.nan)
    return out


def _cell(v, f):
    if f == "s":
        return str(v)
    if v is None or not np.isfinite(v):
        return "—"
    return f"{int(round(v)):,}" if f == "n" else f"{v:,.{int(f[1])}f}"


def rows(table, columns):
    """The table as (headings, rows of text) for display."""
    n = len(table["year"])
    return ([h for _, h, _ in columns],
            [[_cell(table[k][i], f) for k, _, f in columns] for i in range(n)])


def plain_heading(h):
    """A column's heading as the CSV writes it: plain ASCII, which Excel and R read as it is
    (the en dash and the per-mille sign of the on-screen headings were garbled there)."""
    return h.replace("–", "-").replace("‰", "per 1,000")


def _plain(v, f):
    """A value as the downloads write it: a plain number, empty where there is none."""
    if f == "s":
        return str(v)
    if v is None or not np.isfinite(v):
        return ""
    return str(int(round(v))) if f == "n" else f"{v:.{max(int(f[1]), 3)}f}"


def json(table, columns):
    """The table as JSON text: an array of rows, with the CSV's headings and numbers (null
    where there is no value)."""
    def value(v, f):
        p = _plain(v, f)
        return p if f == "s" else None if p == "" else float(p) if "." in p else int(p)
    return _json.dumps([{plain_heading(h): value(table[k][i], f) for k, h, f in columns}
                        for i in range(len(table["year"]))], ensure_ascii=False)


def csv(table, columns):
    """The table as CSV text: plain numbers, empty where there is no value; headings in plain
    ASCII (`plain_heading`)."""
    lines = [",".join(f'"{plain_heading(h)}"' for _, h, _ in columns)]
    for i in range(len(table["year"])):
        lines.append(",".join(_plain(table[k][i], f) for k, _, f in columns))
    return "\n".join(lines) + "\n"
