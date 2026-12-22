"""SPEHS scenarios A | B with replicates (docs/design/scenarios.md; the app list's items 2 and 7).

A scenario is the v0.3 parameter tables with a few values changed (LEVERS), written to a folder
the Rust engine reads; nothing in the engine changes, and it works in the browser. Each run is
the Rust engine, its truth database and the SPEHR analyses with 1-year periods and 5-year age
groups (Rust): `run_one` keeps the yearly lines (`yearly.history`) and the age × year grids.
`combine` pools the replicates: grids summed (rates from pooled numerators and denominators),
lines as mean, minimum and maximum. A and B use the same seeds (common random numbers), so B − A
shows the levers and not the luck of the draw."""

import atexit
import csv
import os
import shutil
import tempfile
import time
import warnings

import numpy as np

from popsims import spehs_rust, spehs_spehr, yearly

# (key, label, table, columns (a name, or a prefix ending in "*"), "scale" or "set", minimum,
# maximum, default, step, unit): a slider's value v sets each column to v · unit ("set") or
# multiplies it by v ("scale"). A lever with no table is not a parameter of the model but of
# the run: "start", the share infected at the start (`run_one`).
LEVERS = (
    ("affairs", "Affair activity (× the model's)", "tblAffairs", ("LevelWomen", "LevelMen"), "scale",
     0.0, 2.0, 1.0, 0.1, 1.0),
    ("casual", "Casual share of affairs", "tblAffairs", ("CasualShare",), "set",
     0.0, 1.0, 0.6, 0.05, 1.0),
    # the women's factors: every marriage cell has one, so every age's odds are scaled once
    ("marriage", "Marriage (× the model's odds, every age)", "tblNuptiality",
     ("OddsWomen*",), "scale",
     0.5, 1.5, 1.0, 0.05, 1.0),
    ("start", "HIV at the start (% of ages 15–49, each person by chance)", None, (), "run",
     0.0, 30.0, 10.0, 1.0, 0.01),
    ("transmission", "Transmission per sex act (× the model's)", "tblHIV", ("tm", "tf"), "scale",
     0.25, 2.0, 1.0, 0.05, 1.0),
    ("outside", "Infection from outside (per 10,000 a month, 15–48)", "tblHIV",
     ("RandomIncidence",), "set", 0.0, 5.0, 1.5, 0.25, 1e-4),
)
# The levers as a scenario's card shows them. Everything that sets a scenario's HIV is in one
# group, and nowhere else on the page (Sam, 2026-12-08: HIV at the start was in the sidebar,
# for both scenarios, while the other two were levers, so HIV was set in two places).
GROUPS = (("Partnerships", ("affairs", "casual", "marriage")),
          ("HIV", ("start", "transmission", "outside")))
DEFAULTS = {k: d for k, *_, d, _step, _unit in LEVERS}
# what each surface shows: (label, z title)
MEASURES = {"population": ("Population (person-years)", "Person-years"),
            "prevalence": ("HIV prevalence (%)", "HIV+ (%)"),
            "incidence": ("HIV incidence (per 1,000 at risk)", "Per 1,000"),
            "mortality": ("Death rate (per 1,000)", "Per 1,000")}
# the yearly lines kept from each run (yearly.history's keys)
LINES = ("people", "hiv", "married", "py", "births", "deaths", "cbr", "cdr", "infections",
         "affairs")

_DIRS = {}


PREFIX = "spehs-scenario-"


@atexit.register
def _remove_dirs():
    """Delete the parameter folders this process made (they are in the system temp folder,
    which is never emptied for a running computer)."""
    for d in _DIRS.values():
        shutil.rmtree(d, ignore_errors=True)


def _sweep(older_than=86400.0):
    """Delete parameter folders an earlier process left: exit hooks do not run when a process
    is killed (a terminate signal, a force-quit, Cmd-Q in the desktop program). Only folders
    untouched for a day, so another running copy's are left alone."""
    try:
        root = tempfile.gettempdir()
        for name in os.listdir(root):
            path = os.path.join(root, name)
            if (name.startswith(PREFIX) and os.path.isdir(path)
                    and time.time() - os.path.getmtime(path) > older_than):
                shutil.rmtree(path, ignore_errors=True)
    except OSError:
        pass


_sweep()


def params_dir(values, model="v0.3"):
    """A folder with the model's parameter tables, the levers' values applied (an unchanged
    lever leaves its table byte for byte). Made once per set of values."""
    tables = {k for k, _label, table, *_ in LEVERS if table}
    key = (model,) + tuple(sorted((k, float(v)) for k, v in values.items() if k in tables))
    if key in _DIRS and os.path.isdir(_DIRS[key]):
        return _DIRS[key]
    base = spehs_rust.data_dir() / spehs_rust.PARAMS[model]
    out = tempfile.mkdtemp(prefix=PREFIX)
    for f in os.listdir(base):
        shutil.copy(base / f, out)
    for k, _label, table, cols, how, *_rest, default, _step, unit in LEVERS:
        v = float(values.get(k, default))
        if table is None or v == default:
            continue
        path = os.path.join(out, table + ".csv")
        with open(path, newline="") as f:
            rows = list(csv.reader(f))
        head = rows[0]
        idx = [j for j, h in enumerate(head)
               if any(h == c or (c.endswith("*") and h.startswith(c[:-1])) for c in cols)]
        if not idx:
            raise ValueError(f"{table}: no column {cols}")
        for r in rows[1:]:
            for j in idx:
                r[j] = "%.10g" % (float(r[j]) * v if how == "scale" else v * unit)
        with open(path, "w", newline="") as f:
            csv.writer(f, lineterminator="\n").writerows(rows)
    _DIRS[key] = out
    return out


def _grid(A, table, column, where=None):
    """`column` of `table` summed over sexes, as (periods, age groups) in the analysis's
    orders."""
    periods = list(A["AD_Time_Intervals"]["Time_Interval"])
    ages = list(A["AD_Age_Groups"]["Age_Group"])
    t = A[table]
    keep = np.ones(len(t[column]), bool) if where is None else where(t)
    p = np.array([periods.index(x) for x in np.asarray(t["Time_Interval"], object)[keep]],
                 dtype=np.intp)
    a = np.array([ages.index(x) for x in np.asarray(t["Age_Group"], object)[keep]],
                 dtype=np.intp)
    Z = np.zeros((len(periods), len(ages)))
    np.add.at(Z, (p, a), np.asarray(t[column], float)[keep])
    return Z


def run_one(values, years, seed, scale=1, migration=None, start="2025-01-01", background=None):
    """One run of a scenario: its yearly lines and age × year grids, and the run's size.
    `values`: the levers (a missing one is at its default); "start" is the percentage of
    residents aged 15 to 49 infected at the start. `migration` and `background` (death rates
    apart from HIV): the engine's (width, rates), or None for none and the Gwembe table."""
    prevalence = float(values.get("start", DEFAULTS["start"])) / 100.0
    pop = spehs_rust.simulate(model="v0.3", years=years, seed=seed, scale=scale,
                              seed_prevalence=prevalence, random_incidence=True,
                              migration=migration, background=background,
                              params_dir=params_dir(values))
    rec = spehs_spehr.record(pop)
    A = spehs_spehr.analyse(spehs_spehr.build_truth(pop, start, rec=rec)[0], 1, "five")
    h = yearly.history(pop, A)
    src = lambda s: lambda t: np.asarray(t["Source"], object) == s  # noqa: E731
    inc = "A_HIV_Incidence"
    grids = {"py": _grid(A, "A_Time_Sex_Age_Rates", "Person_Years_Observed"),
             "deaths": _grid(A, "A_Time_Sex_Age_Rates", "Deaths_Observed"),
             "pos": _grid(A, "A_HIV_Prevalence", "Positive_Person_Years"),
             "new": _grid(A, inc, "New_Infections", src("infections")),
             "risk": _grid(A, inc, "Person_Years_At_Risk", src("infections"))}
    # A scenario with no HIV: the complete history says that it holds every infection, so the
    # analysis itself gives everyone at risk for all their time and incidence 0, not missing
    # (docs/spec/spehr-analysis.md, 4.7, 4.8 and Q2; 2026-12-08). Nothing is patched here.
    starts = np.asarray(A["AD_Age_Groups"]["Start_Age"], float)
    return {"years": h["year"], "lines": {k: np.asarray(h[k], float) for k in LINES},
            "grids": grids, "ages": starts}


def combine(runs):
    """The replicates of one scenario: lines as mean, minimum and maximum (by year), grids
    summed. Runs of different lengths are cut to the shortest."""
    n = min(len(r["years"]) for r in runs)
    lines = {}
    for k in LINES:
        X = np.vstack([r["lines"][k][:n] for r in runs])
        with warnings.catch_warnings():       # the "End" row has no events: all NaN
            warnings.simplefilter("ignore", RuntimeWarning)
            lines[k] = (np.nanmean(X, 0), np.nanmin(X, 0), np.nanmax(X, 0))
    g = min(r["grids"]["py"].shape[0] for r in runs)
    grids = {k: sum(r["grids"][k][:g] for r in runs) for k in runs[0]["grids"]}
    return {"years": runs[0]["years"][:n], "lines": lines, "grids": grids,
            "ages": runs[0]["ages"], "reps": len(runs)}


# surfaces stop at this age (the prototype's open age), and a rate needs this many
# person-years, pooled over the replicates, in its cell (fewer: missing, not a spike)
MAX_AGE, MIN_PY = 80, 10.0


def surface(S, measure):
    """The age × year surface of a combined scenario for one of MEASURES, and the age groups'
    starts: groups starting below MAX_AGE."""
    g, keep = S["grids"], S["ages"] < MAX_AGE
    with np.errstate(divide="ignore", invalid="ignore"):
        if measure == "population":
            Z = g["py"] / S["reps"]
        elif measure == "prevalence":
            Z = np.where(g["py"] >= MIN_PY, 100 * g["pos"] / g["py"], np.nan)
        elif measure == "incidence":
            Z = np.where(g["risk"] >= MIN_PY, 1000 * g["new"] / g["risk"], np.nan)
        else:
            Z = np.where(g["py"] >= MIN_PY, 1000 * g["deaths"] / g["py"], np.nan)
    return Z[:, keep], S["ages"][keep]


# the by-year download (the Scenarios tab's "By year" panel): the column of each yearly line
LINE_COLUMNS = {"people": "people", "hiv": "hiv_prevalence_15_49_pct",
                "married": "women_15_49_married_pct", "py": "person_years", "births": "births",
                "deaths": "deaths", "cbr": "births_per_1000", "cdr": "deaths_per_1000",
                "infections": "hiv_infections", "affairs": "affairs_begun"}
STATS = ("mean", "min", "max")


def by_year_table(A, B, levers):
    """The by-year results of two combined scenarios as one table, (columns, rows): a row per
    scenario and year (and the last row, End), with the scenario's lever values and, for each
    yearly line, its mean, smallest and largest value over the runs. `levers`: {"a": {lever:
    value}, "b": {...}}, the sliders' values."""
    keys = [k for k, *_ in LEVERS]
    cols = ["scenario", "year", "runs"] + [f"lever_{k}" for k in keys] + \
        [f"{LINE_COLUMNS[k]}_{s}" for k in LINES for s in STATS]
    rows = []
    for side, S in (("a", A), ("b", B)):
        for i, year in enumerate(S["years"]):
            rows.append([side.upper(), year, S["reps"]] + [levers[side][k] for k in keys]
                        + [S["lines"][k][j][i] for k in LINES for j in range(len(STATS))])
    return cols, rows
