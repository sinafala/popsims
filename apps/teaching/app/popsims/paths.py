"""Inputs that change over the projection and the forecast (Sam, 2026-12-08 and 12-09).

A schedule page's model has a few parameters: its sliders. When the page "Changes", each of
the page's parameters in SERIES is a series, one value for each step, and a step's schedule is
the model at that step's values. Whole schedules are never interpolated: only the two or three
numbers that make them. The three forms of a series:

- **a straight line** from the value at the start to the value at the end, between two years;
- **a curve you draw** (Sam, 2026-12-09): it starts as the straight line; up to three knots,
  each placed on the curve and dragged within the plot (`knot_editor.js`), and the curve is
  the natural cubic spline through the two ends and the knots (`spline`). Its values are kept
  within the parameter's range (the model's own, app.MODEL_SLIDERS, as for a values file);
- **values for each step, from a file.** The app writes the template (`values_csv`), the user
  puts values in, and the app reads the file back (`read_values`).

A step of n years takes a line or a curve at its middle year. A file's row holds from its year
until the next row's, so a file made for 5-year steps also works with 1-year steps.

Before the first of the two years a line or curve is at the start's value, and after the
second at the end's. Nothing here touches Shiny; tests/test_paths.py.
"""

import csv
import io
import json

import numpy as np

#: the parameters that may change, by page: (the slider's id, its column in a values file)
SERIES = {
    "fx": (("s_tfr", "tfr"), ("s_zf2", "timing"), ("s_zf3", "spread")),
    "mx": (("s_zm1", "level"), ("s_zm2", "child_adult"), ("s_zm3", "young_old")),
    "nu": (("g_out", "out_peak"), ("g_in", "in_peak")),
}
#: the forms of a series (the page's "How it changes")
FORMS = {"line": "A straight line",
         "curve": "A curve you draw",
         "file": "Values for each step, from a file"}
#: knots a curve may have, at most
MAX_KNOTS = 3
#: knots stay this share of the years of change apart, and from the two ends
KNOT_GAP = 0.04


#: the inputs that hold the years between which a page changes ("Years of change")
SPANS = {f"{prefix}_span" for prefix in SERIES}


def within(span, years):
    """The years of change, stopped at the years projected."""
    return tuple(min(t, years) for t in span)


def end_id(i):
    """The id of the slider for a parameter's value at the end: s_tfr -> e_tfr."""
    return "e" + i[1:]


def knots_id(i):
    """The id of the input that holds a parameter's knots (the curve you draw): s_tfr -> k_tfr."""
    return "k" + i[1:]


def middles(n, steps):
    """The middle year of each step."""
    return (np.arange(steps) + 0.5) * n


def spline(xs, ys, x):
    """The natural cubic spline through the points (xs, ys), xs increasing, at x (any shape).
    Through two points it is the straight line; outside xs it is held at the end values."""
    xs, ys = np.asarray(xs, dtype=float), np.asarray(ys, dtype=float)
    x = np.clip(np.asarray(x, dtype=float), xs[0], xs[-1])
    m = len(xs) - 1
    h = np.diff(xs)
    second = np.zeros(m + 1)                  # second derivatives; 0 at the ends (natural)
    if m > 1:
        slope = np.diff(ys) / h
        a = np.zeros((m - 1, m - 1))
        for j in range(m - 1):
            a[j, j] = 2 * (h[j] + h[j + 1])
            if j:
                a[j, j - 1] = h[j]
            if j < m - 2:
                a[j, j + 1] = h[j + 1]
        second[1:-1] = np.linalg.solve(a, 6 * np.diff(slope))
    j = np.clip(np.searchsorted(xs, x, side="right") - 1, 0, m - 1)
    t0, t1 = xs[j + 1] - x, x - xs[j]
    return ((second[j] * t0 ** 3 + second[j + 1] * t1 ** 3) / (6 * h[j])
            + (ys[j] / h[j] - second[j] * h[j] / 6) * t0
            + (ys[j + 1] / h[j] - second[j + 1] * h[j] / 6) * t1)


def clean_knots(knots, lo, hi):
    """Knots as the browser sends them ([share of the years of change, value], …), made safe:
    numbers only, at most MAX_KNOTS, inside the years (KNOT_GAP from the ends and from each
    other), values within lo to hi, in order of time. Returns a tuple of (share, value)."""
    out = []
    for k in knots or ():
        try:
            tau, y = float(k[0]), float(k[1])
        except (TypeError, ValueError, LookupError, OverflowError):
            continue
        if np.isfinite(tau) and np.isfinite(y):
            out.append((min(max(tau, KNOT_GAP), 1 - KNOT_GAP), min(max(y, lo), hi)))
    out.sort()
    kept = []
    for tau, y in out:
        if len(kept) < MAX_KNOTS and (not kept or tau - kept[-1][0] >= KNOT_GAP - 1e-9) \
                and tau <= 1 - KNOT_GAP + 1e-9:
            kept.append((tau, y))
    return tuple(kept)


def read_knots(text, lo, hi):
    """The knots an editor holds (its input's JSON), made safe (clean_knots)."""
    try:
        raw = json.loads(text or "[]")
    except (TypeError, ValueError):
        return ()
    return clean_knots(raw if isinstance(raw, list) else (), lo, hi)


def curve(start, end, a, b, knots, x):
    """The curve you draw at the years x: `start` until year a, `end` from year b, and between
    them the natural cubic spline through (a, start), the knots and (b, end). A knot is
    (share of the years from a to b, value)."""
    xs = [a] + [a + tau * (b - a) for tau, _ in knots] + [b]
    ys = [start] + [y for _, y in knots] + [end]
    return spline(xs, ys, x)


def series(form, start, end, a, b, n, steps, knots=(), lo=-np.inf, hi=np.inf):
    """A parameter's value at each of `steps` steps of `n` years: `start` until year `a`,
    `end` from year `b`, and between them a straight line, or (form "curve") the curve through
    the knots, kept within lo to hi. With a = b the value jumps at a."""
    years = middles(n, steps)
    if b <= a:
        return np.where(years >= a, end, start).astype(float)
    if form == "curve" and knots:
        return np.clip(curve(start, end, a, b, knots, years), lo, hi)
    w = np.clip((years - a) / (b - a), 0.0, 1.0)
    return start + (end - start) * w


def columns(prefix):
    """The columns of a page's values file."""
    return ["year"] + [c for _, c in SERIES[prefix]]


def values_csv(prefix, n, values):
    """A page's values by step as a file: the template, filled with what the page uses now.
    `values`: {slider id: array of one value a step}. `year` is the year the step starts."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(columns(prefix))
    steps = len(next(iter(values.values())))
    for t in range(steps):
        w.writerow([t * n] + [float(f"{values[i][t]:.6g}") for i, _ in SERIES[prefix]])
    return buf.getvalue()


def read_values(text, prefix, n, steps, ranges):
    """Read a values file for the page `prefix`: {slider id: array of one value a step}, for
    the columns the file has (a parameter with no column keeps its slider's value).

    - The first line names the columns: `year`, and one or more of the page's (`columns`).
    - `year` counts from the start; the first row's is 0, and the years increase.
    - A row's values hold from its year until the next row's; the last row's to the end.
    - `ranges`: {slider id: (lowest, highest)}; a value outside its slider's range is refused.

    Commas, semicolons or tabs between columns (with semicolons, decimal commas are read).
    A problem is a ValueError that says which row and column."""
    text = text.lstrip("\ufeff")
    head = text.split("\n", 1)[0]
    delimiter = ","
    if "," not in head:
        delimiter = ";" if ";" in head else "\t" if "\t" in head else ","
    rows = [r for r in csv.DictReader(io.StringIO(text), delimiter=delimiter)
            if any((v or "").strip() for v in r.values() if isinstance(v, str))]
    want = columns(prefix)
    if not rows:
        raise ValueError("the values file has no rows (columns: " + ", ".join(want) + ")")
    cols = {c.strip().lower(): c for c in rows[0] if c is not None}
    if "year" not in cols:
        raise ValueError("the values file needs a column year. Its columns: "
                         + ", ".join(want))
    mine = [(i, c) for i, c in SERIES[prefix] if c in cols]
    if not mine:
        raise ValueError("the values file has none of this page's columns: "
                         + ", ".join(want[1:]))

    def number(k, row, c):
        raw = (row.get(cols[c]) or "").strip()
        if delimiter == ";":
            raw = raw.replace(",", ".")
        try:
            v = float(raw)
        except ValueError:
            what = f"'{raw}' is not a number" if raw else "the cell is empty"
            raise ValueError(f"values file, row {k}, column {c}: {what}") from None
        if not np.isfinite(v):
            raise ValueError(f"values file, row {k}, column {c}: '{raw}' is not a number")
        return v

    years = np.array([number(k, r, "year") for k, r in enumerate(rows, 1)])
    if years[0] != 0:
        raise ValueError("values file: the first row's year must be 0 (the start)")
    if np.any(np.diff(years) <= 0):
        raise ValueError("values file: the years must increase")
    row_of = np.searchsorted(years, np.arange(steps) * n, side="right") - 1
    out = {}
    for i, c in mine:
        v = np.array([number(k, r, c) for k, r in enumerate(rows, 1)])
        lo, hi = ranges[i]
        bad = np.flatnonzero((v < lo) | (v > hi))
        if len(bad):
            k = int(bad[0])
            raise ValueError(f"values file, row {k + 1}, column {c}: {v[k]:g} is outside the "
                             f"model's range, {lo:g} to {hi:g}")
        out[i] = v[row_of]
    return out
