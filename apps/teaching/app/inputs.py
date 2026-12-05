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

import numpy as np

from rust import demog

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


def read_upload(text, kind, n):
    """Parse an uploaded schedule and convert it to n-year groups. Returns dict of arrays."""
    rows = list(csv.DictReader(io.StringIO(text.lstrip("﻿"))))
    if not rows:
        raise ValueError("the file has no data rows")
    cols = {c.strip().lower(): c for c in rows[0].keys() if c is not None}
    need = UPLOAD_COLUMNS[kind]
    if kind == "migration" and "out_female" not in cols and "nu_female" in cols:
        need = LEGACY_MIGRATION
    missing = [c for c in need if c not in cols]
    if missing:
        raise ValueError("missing column(s): " + ", ".join(missing))
    ages = np.array([float(r[cols["age"]]) for r in rows])
    if np.any(np.diff(ages) <= 0):
        raise ValueError("ages must increase")
    if kind != "fertility" and ages[0] != 0:
        raise ValueError("ages must start at 0")
    out = {"ages": ages}
    for c in need[1:]:
        v = np.array([float(r[cols[c]]) for r in rows])
        single = demog.single_year(ages, v)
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
            out["srb"] = float(rows[0][cols["srb"]])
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
