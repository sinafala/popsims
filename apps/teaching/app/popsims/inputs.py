"""Assembling the three input schedules: model output, uploads, and hand nudges.

Nudges live on a fixed grid of 21 five-year groups (0-4, ..., 95-99, 100+), whatever the
projection's age-group width, and count clicks:
  mortality   mx  * MX_STEP ** clicks      (each click: 10% higher or lower hazard)
  fertility   fx  + FX_STEP * clicks       (each click: 0.01 births per woman-year)
  migration   out or in rate + NU_STEP * clicks (each click: 1 per 1,000 per year, not
              below 0); the net rate nu = in - out is what the CCPMs use
The arithmetic is in Rust (`demog::nudges`, `demog::ages`); this module reads and writes the
upload files.
"""

import csv
import io
import math

import numpy as np

from popsims.rust import demog

N5 = demog.N5                     # five-year groups 0..100+
FERT_NUDGE = list(range(2, 11))   # groups 10-14 .. 50-54 get fertility nudge buttons

nudge_index = demog.nudge_index
apply_nudges = demog.apply_nudges


# ----------------------------------------------------------------------------- uploads

UPLOAD_COLUMNS = {
    "fertility": ["age", "fx"],
    "mortality": ["age", "mx_female", "mx_male"],
    "migration": ["age", "out_female", "out_male", "in_female", "in_male"],
}
LEGACY_MIGRATION = ["age", "nu_female", "nu_male"]   # net rates, as in version 2


# The highest rate per person-year (births per woman-year) a file may hold, well above any real
# population's. Rates given per 1,000 are caught here: run as they are, they would multiply the
# population a thousandfold in a step.
HIGHEST = {"fertility": 1.0, "mortality": 5.0, "migration": 1.0}
SRB_RANGE = (0.5, 2.0)


def read_text(files):
    """The text of a file input's (first) file. A spreadsheet program can save a CSV as UTF-8, as
    UTF-16 ("Unicode text") or in Windows' own encoding: all are read. A program may give the
    text itself, in place of a file ("text": api.py)."""
    if "text" in files[0]:
        return files[0]["text"]
    with open(files[0]["datapath"], "rb") as fh:
        raw = fh.read()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def _number(row, k, column, name, decimal_comma):
    """The number in `column` of data row `k` (1 is the first), or a message a student can act
    on."""
    raw = (row.get(column) or "").strip()
    if decimal_comma:
        raw = raw.replace(",", ".")
    try:
        v = float(raw)
    except ValueError:
        v = math.nan
    if not math.isfinite(v):                # float() also reads "nan" and "inf"
        what = f"'{raw}' is not a number" if raw else "the cell is empty"
        raise ValueError(f"row {k}, column {name}: {what}")
    return v


def read_upload(text, kind, n):
    """Parse an uploaded schedule and convert it to n-year groups. Returns dict of arrays.

    A file exported with semicolons or tabs between columns is read too (with semicolons,
    decimal commas are accepted)."""
    text = text.lstrip("\ufeff")
    head = text.split("\n", 1)[0]
    delimiter = ","
    if "," not in head:
        delimiter = ";" if ";" in head else "\t" if "\t" in head else ","
    rows = list(csv.DictReader(io.StringIO(text), delimiter=delimiter))
    if not rows:
        raise ValueError("the file has no data rows")
    cols = {c.strip().lower(): c for c in rows[0].keys() if c is not None}
    need = UPLOAD_COLUMNS[kind]
    if kind == "migration" and "out_female" not in cols and "nu_female" in cols:
        need = LEGACY_MIGRATION
    missing = [c for c in need if c not in cols]
    if missing:
        raise ValueError("missing column(s): " + ", ".join(missing) + ". The first line must "
                         "name the columns (" + ", ".join(need) + "), separated by commas")
    comma = delimiter == ";"

    def column(c):
        return np.array([_number(r, k, cols[c], c, comma) for k, r in enumerate(rows, 1)])

    ages = column("age")
    if np.any(np.diff(ages) <= 0):
        raise ValueError("ages must increase")
    if kind != "fertility" and ages[0] != 0:
        raise ValueError("ages must start at 0")
    out = {"ages": ages}
    for c in need[1:]:
        v = column(c)
        if np.max(np.abs(v)) > HIGHEST[kind]:
            k = int(np.argmax(np.abs(v)))
            raise ValueError(
                f"row {k + 1}, column {c}: {v[k]:g} is too high for a {kind} rate per person per "
                f"year (at most {HIGHEST[kind]:g}). If the rates are per 1,000, divide them by "
                "1,000")
        single = demog.single_year(ages, v)
        if kind == "fertility":
            # ages not listed get zero: below the first row (single_year) and above the last
            # row's group, which is as wide as the one before it (n if there is only one row)
            width = ages[-1] - ages[-2] if len(ages) > 1 else n
            single[np.arange(len(single)) >= ages[-1] + width] = 0.0
        if kind == "mortality":
            if np.any(v <= 0):
                raise ValueError("mortality rates must be positive")
            out[c] = demog.group_mx(single, n)
        else:
            if kind == "fertility" and np.any(v < 0):
                raise ValueError("fertility rates cannot be negative")
            out[c] = demog.group_mean(single, n)
    if kind == "migration":
        if need == LEGACY_MIGRATION:
            o, i = demog.migration_split(np.vstack([out.pop("nu_female"), out.pop("nu_male")]))
            out["out_female"], out["out_male"], out["in_female"], out["in_male"] = *o, *i
        if any(np.any(out[c] < 0) for c in UPLOAD_COLUMNS["migration"][1:]):
            raise ValueError("out- and in-migration rates cannot be negative")
        for sx in ("female", "male"):
            out[f"nu_{sx}"] = out[f"in_{sx}"] - out[f"out_{sx}"]
    if kind == "fertility":
        out["fx"][demog.age_groups(n) >= 100] = 0.0
        if "srb" in cols and rows[0][cols["srb"]].strip():
            srb = _number(rows[0], 1, cols["srb"], "srb", comma)
            if not SRB_RANGE[0] <= srb <= SRB_RANGE[1]:
                raise ValueError(f"row 1, column srb: {srb:g} is not a sex ratio at birth; give "
                                 "boys per girl, such as 1.05")
            out["srb"] = srb
    return out


def migration_split(params):
    """Out and in rates of a parameter dict; from the net rate when they are not given."""
    if "out" in params and "inr" in params:
        return np.asarray(params["out"]), np.asarray(params["inr"])
    return demog.migration_split(params["nu"])


def schedule_csv(kind, params):
    """The schedule in upload format (so a nudged schedule can be saved and re-uploaded)."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(UPLOAD_COLUMNS[kind] + (["srb"] if kind == "fertility" else []))
    for i, a in enumerate(params["ages"]):
        if kind == "fertility":
            w.writerow([int(a), params["fx"][i], params["srb"]])
        elif kind == "mortality":
            w.writerow([int(a), params["mx"][0][i], params["mx"][1][i]])
        else:
            o, inr = migration_split(params)
            w.writerow([int(a), o[0][i], o[1][i], inr[0][i], inr[1][i]])
    return buf.getvalue()
