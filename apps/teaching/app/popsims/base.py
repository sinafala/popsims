"""What the app and the API share: the limits of the inputs and of this computer's deployment,
the names of the app's sections, and small constants. No Shiny here."""

import math
import sys

import numpy as np

FEMALE, MALE = 0, 1
# the forecast: a run stops above this many people, and keeps the person records of its first runs
MAX_ALIVE = 400_000
MAX_KEEP_MICRO = 20
LABELS5 = [f"{a}-{a + 4}" for a in range(0, 100, 5)] + ["100+"]
# the app's sections
PF, PS, PG = "Projection & forecast", "SPEHS", "Guide"


def where(section, page):
    """How the texts name a page of another section: "Projection & forecast › Mortality"."""
    return f"{section} › {page}"


# The number boxes: id -> (smallest, largest, default, step). A box's min and max guide its
# arrows but not typing (a negative seed reached the Rust as an unsigned number and ended the
# session: found by tools/explore.py, 2026-12-04). So every box is made by number(), its value
# is read through num(), which clamps it, and keep_numbers() puts a clamped value back in the box.
# In a browser (Pyodide) the app has much less memory than a desktop program (a few gigabytes
# at most), so the largest sizes are lower there.
IN_BROWSER = sys.platform == "emscripten"
N0_MAX = 20_000 if IN_BROWSER else 200_000        # starting population of a projection
# years of a SPEHS record; on the desktop, more than 60 (resources.PS_YEARS_USUAL) only after
# two warnings, and not where the computer appears unable to hold it (Sam, 2026-12-10)
PS_YEARS_MAX = 30 if IN_BROWSER else 200
PS_SCALE_MAX = 4 if IN_BROWSER else 8             # copies of the SPEHS base population
# The Observation tab's chance of being found in a round (%, each round's drawn from it). With
# one round a year (`ob_rpy` below) this leaves a gap between the record and the complete history that the
# first view shows (2026-12-07; until then 90 to 98% in two rounds a year, which observed 99.1%
# of the default run's person-years). SPEHS's HDSS keeps its own defaults.
OB_FOUND = (70, 90)
NUMBERS = {
    "years": (5, 300, 100, 5), "n0": (10, N0_MAX, 1000, 100), "reps": (1, 100, 10, 1),
    "sf_run": (1, 100, 1, 1), "sp_run": (1, 100, 1, 1),
    "rep_show": (1, 100, 1, 1), "sr_run": (1, 100, 1, 1),
    "ob_rpy": (1, 12, 1, 1), "ob_npeople": (5, 200, 40, 5), "ob_draw": (1, 10**6, 1, 1),
    "ob_pid": (0, 10**9, 0, 1),
    "ps_years": (1, PS_YEARS_MAX, 15, 1),
    "ps_rpy": (1, 12, 2, 1), "ps_sero": (0, 12, 2, 1), "ps_npeople": (5, 200, 30, 5),
    "ps_draw": (1, 10**6, 1, 1), "ps_pid": (0, 10**9, 0, 1), "ps_gpid": (0, 10**9, 0, 1),
    "sc_years": (5, 40, 20, 1)}


def clamp(id, value):
    """A number box's `value` as the simulators use it: a whole number in its range; the default
    if the box is empty or holds something else."""
    lo, hi, default, _ = NUMBERS[id]
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(v):
        return default
    return int(max(lo, min(hi, round(v))))


# A SPEHR database is built whole in memory, with a row for every event and every observation
# of every person, so the memory it takes grows with the run's person-years: about 5 GB per
# million person-years for JSON (less for DuckDB), on top of about 0.25 GB for the app
# (measured 2026-12-06: 0.45 GB at 43,000 person-years, 7.6 to 10.4 GB at 2.0 million). Above
# the limit the database is not offered, nor a table that is read from it; the other tables are.
# The browser's limit was measured 2026-12-07 (Chrome; the WebAssembly heap is at most 4 GB):
# just under it the heap peaks at 1.7 to 1.9 GB, and a SPEHS database (both, JSON) is built at
# 681,000 person-years (3.8 GB) and not at 747,000. docs/reviews/2026-12-07_browser-memory.md.
DB_GB_BASE, DB_GB_PER_MILLION_PY = 0.25, 5.0
DB_LIMIT_GB = 1.75 if IN_BROWSER else 4.0
# The Observation tab holds the observed run's people, events and visits in memory. In the
# browser (same measurement) that took 1.2 GB at 5.0 million person-years and 2.7 GB at 13.3
# million; at about 23.5 million (20,000 people over 300 years) the heap ran out and the page
# stopped for good. Above the limit the tab, and the Export's HDSS tables, show a note. The
# desktop program has no limit (not measured there).
OB_LIMIT_PY = 10e6 if IN_BROWSER else None
SMALLER_FORECAST = "Use a smaller starting population or fewer years, and run again."


def database_gb(person_years):
    """About how much memory building a SPEHR database of a run takes, in GB."""
    return DB_GB_BASE + DB_GB_PER_MILLION_PY * float(person_years) / 1e6


def run_person_years(res, r):
    """The person-years lived in run `r` of the forecast `res` (the mean of each step's two
    ends, over the steps the run reached); None if the run is not there."""
    if not 0 <= r < res["counts"].shape[0]:
        return None
    total = res["counts"][r].sum(axis=(1, 2)).astype(float)
    total = total[np.isfinite(total)]
    return res["params"]["n"] * float(((total[:-1] + total[1:]) / 2).sum())
