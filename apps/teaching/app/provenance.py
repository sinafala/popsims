"""What made a download, written into the download (the reviews of 2026-12-06: no file recorded
its seed, settings or app version, and no dictionary travelled with the files).

One form, in two shapes, for every download of the app:

- **a file that holds several tables** (an Excel workbook, a JSON object of tables, a DuckDB
  database) gets two more tables: `Run_Settings` (Group, Setting, Value) and `Data_Dictionary`
  (Table, Column, Meaning);
- **every other download is a zip**: the data file or files, unchanged, and a `README.txt` with
  the same settings and dictionary. A single CSV is not given comment lines: Excel shows them
  as data, and R's read.csv and readr's read_csv read them as the header.

The settings are those that made the content (the run's own, kept with the run), with the app's
version and the date; the dictionary is dictionary.py's, for the tables in the file. The date
is the only thing that differs between two downloads with the same settings: `now` gives it,
and a zip's entries are stamped with it too.

A mystery population's fertility and mortality are not written while they are hidden: the
record then has the code only."""

import datetime
import os
import tempfile
import textwrap

import numpy as np

import dictionary
import exporters
from common import LABELS5

APP = "popsims"
# the release this code belongs to: the same as the desktop program's
# (desktop/src/popsims_desktop/__init__.py; tests/test_download_records.py keeps them equal)
VERSION = "1.2.0"

SETTINGS_TABLE, DICTIONARY_TABLE, README = "Run_Settings", "Data_Dictionary", "README.txt"
WIDTH = 100


def now():
    """The date and time put in a download (the computer's own time, with its offset from
    UTC)."""
    return datetime.datetime.now().astimezone()


def stamp(when):
    return when.strftime("%Y-%m-%d %H:%M %z").strip()


# ----------------------------------------------------------------------------- values

plain = dictionary.plain


def value(v):
    """A setting's value as text: the same value always gives the same text."""
    if isinstance(v, (bool, np.bool_)):
        return "yes" if v else "no"
    if isinstance(v, (int, np.integer)):
        return str(int(v))
    if isinstance(v, (float, np.floating)):
        v = float(v)
        # 7 figures: more than any control gives, and a value read from a parameter table
        # as single precision (0.00015000001) prints as it was written
        return str(int(v)) if v == int(v) and abs(v) < 1e15 else f"{v:.7g}"
    return plain(v)


def _rows(group, pairs):
    return [(group, s, value(v)) for s, v in pairs]


# ----------------------------------------------------------------------------- the schedules

def _clicks(k, by_sex=True):
    """Nudge clicks by five-year age group as text ("none" if there are none)."""
    k = np.asarray(k)
    out = []
    for i, lab in enumerate(LABELS5):
        if by_sex:
            f, m = int(k[0, i]), int(k[1, i])
            if f == m and f:
                out.append(f"{lab}: {f:+d}")
            elif f or m:
                out.append(f"{lab}: " + ", ".join(f"{s} {v:+d}" for s, v in (("F", f), ("M", m))
                                                  if v))
        elif int(k[i]):
            out.append(f"{lab}: {int(k[i]):+d}")
    return "; ".join(out) or "none"


def _file(input, prefix):
    files = input[f"{prefix}_file"]()
    return files[0]["name"] if files else "(no file)"


ALL_KINDS = ("fertility", "mortality", "migration")


def schedule_inputs(input, mystery, nudges, srb, n, kinds=ALL_KINDS, series=None):
    """What made Projection & forecast's input schedules in `kinds`, read from the inputs as
    the server reads them (srv_core: `fert_model`, `mort_at`, `mig_at`, `params`), so it reads
    only the inputs those schedules depend on. `mystery`: `mystery_spec()`; `nudges`: the click
    counts as arrays (mx, fx, nu, nu_in); `srb`: the sex ratio at birth in use (fertility);
    `n`: the width in years of the schedules' age groups.

    Inputs that change over the projection (paths.py): `series`, {page: rows} for the pages
    that change (how, between which years, and each parameter's first and last value). SPEHS's
    own schedules make their record themselves (spehs_inputs.py).

    Returns {"mystery": None or {code, name, spec}, "fertility": [(setting, value)],
    "mortality": [...], "migration": [...]}. It goes with the parameters
    (`params()["made_from"]`), so every run keeps the record of its own schedules."""
    out = {"mystery": None}
    series = series or {}

    def v(i):
        return float(input[i]())

    if mystery:
        spec, name = mystery
        out["mystery"] = {"code": input.code() or "demo", "name": name, "spec": dict(spec)}
        for k in ("fertility", "mortality"):
            if k in kinds:
                out[k] = [("Schedule from", "the mystery population")]
    else:
        if "fertility" in kinds:
            if input.fx_src() == "upload" and input.fx_file():
                fert = [("Schedule from", "my own file"), ("File", _file(input, "fx"))]
            else:
                fert = [("Schedule from", "model (sliders)"),
                        ("Total fertility rate (level)", float(input.s_tfr())),
                        ("Timing", float(input.s_zf2())),
                        ("Spread", float(input.s_zf3()))]
            out["fertility"] = fert + series.get("fx", []) + [
                ("Sex ratio at birth (males per female)", float(srb)),
                ("Nudges (clicks; each 0.01 births per woman-year)",
                 _clicks(nudges["fx"], by_sex=False))]
        if input.mx_src() == "upload" and input.mx_file():
            mort = [("Schedule from", "my own file"), ("File", _file(input, "mx"))]
        else:
            mort = [("Schedule from", "model (sliders)"),
                    ("Level", v("s_zm1")),
                    ("Child vs. adult", v("s_zm2")),
                    ("Young adult vs. old age", v("s_zm3"))]
            mort += series.get("mx", [])
        out["mortality"] = mort + [("Nudges (clicks; each x1.1 or /1.1)",
                                    _clicks(nudges["mx"]))]
    if input.nu_src() == "upload" and input.nu_file():
        mig = [("Schedule from", "my own file"), ("File", _file(input, "nu"))]
    else:
        mig = [("Schedule from", "model (sliders)"),
               ("Peak out-migration rate (per 1,000 per year)", v("g_out")),
               ("Peak in-migration rate (per 1,000 residents per year)", v("g_in")),
               ("Age at the labour-migration peak", float(input.g_peak())),
               ("Child migration at birth (relative to the peak)", float(input.g_child())),
               ("Female rate as a share of the male rate", float(input.g_ratio()))]
        mig += series.get("nu", [])
    out["migration"] = mig + [
        ("Age groups of the rates (years)", int(n)),
        ("Nudges, out-migration (clicks; each 1 per 1,000 per year)", _clicks(nudges["nu"])),
        ("Nudges, in-migration (clicks; each 1 per 1,000 per year)", _clicks(nudges["nu_in"]))]
    return out


def schedule_rows(made, hidden, kinds=("fertility", "mortality", "migration"), suffix=""):
    """The settings rows of the schedules in `kinds`. While a mystery population is hidden
    its rows say so, and give the code only."""
    made = made or {}
    rows = []
    m = made.get("mystery")
    if m and ("fertility" in kinds or "mortality" in kinds):
        g = "Mystery population" + suffix
        rows.append((g, "Mystery code", value(m["code"])))
        if hidden:
            rows.append((g, "Fertility and mortality",
                         "hidden: not revealed in the app when this file was made"))
        else:
            sp = m["spec"]
            rows += _rows(g, [
                ("Country and year (revealed)", m["name"]),
                ("Total fertility rate", sp["tfr"]),
                ("Fertility: timing, spread (components 2, 3)",
                 ", ".join(value(sp[k]) for k in ("zf2", "zf3"))),
                ("Mortality: components 1, 2, 3",
                 ", ".join(value(sp[k]) for k in ("zm1", "zm2", "zm3"))),
                ("Sex ratio at birth (males per female)", sp["srb"])])
    for k in kinds:
        if k in made:
            rows += _rows(k.capitalize() + suffix, made[k])
    return rows


# ----------------------------------------------------------------------------- the projection

INIT = {"stable": "Stable (from the rates)", "rect": "Rectangular (equal by age)",
        "young": "Young (everyone under 10)"}


def projection_rows(made, hidden, n, steps, n0, init, suffix=""):
    """The schedules and the projection's own settings."""
    return schedule_rows(made, hidden, suffix=suffix) + _rows("Projection and forecast" + suffix, [
        ("Age groups and time step (years)", int(n)),
        ("Years projected", int(steps) * int(n)),
        ("Steps", int(steps)),
        ("Initial population size", n0),
        ("Initial age structure", INIT.get(init, init))])


def runs_rows(reps, seed, run=None):
    """The stochastic runs' settings; `run` (from 0) for a one-run table."""
    rows = [("Number of forecast runs", int(reps)), ("Random seed", int(seed))]
    if run is not None:
        rows.append(("Run in this file", int(run) + 1))
    return _rows("Forecast runs", rows)


def _fieldwork_months(months, rounds_per_year):
    """The months of fieldwork a round has: the slider's, or the time between rounds if that is
    shorter, as both HDSSs use it (`hdss/src/fieldwork.rs`, `households.rs`). The record gives
    the value used, and the slider's when it was cut (until 2026-12-08 it gave the slider's)."""
    months, between = float(months), 12.0 / float(rounds_per_year)
    if months <= between:
        return [("Fieldwork per round (months)", months)]
    return [("Fieldwork per round (months)", between),
            ("Fieldwork per round as set (months; cut to the time between rounds)", months)]


def observation_rows(settings, start, fieldwork=True):
    """The Observation page's settings: (rounds per year, months, found low, found high) and
    the calendar date of year 0 (alone if the table uses the dates only)."""
    rows = [("Calendar date of year 0", start)]
    if fieldwork:
        rpy, months, lo, hi = settings
        rows = [("Rounds per year", int(rpy))] + _fieldwork_months(months, rpy) + [
                ("Chance of being found in a round (%; each round's drawn from this range)",
                 f"{value(100 * lo)} to {value(100 * hi)}")] + rows
    return _rows("Observation (HDSS)", rows)


# ----------------------------------------------------------------------------- SPEHS

def spehs_schedule_settings(background, migration):
    """A SPEHS run's lines on its background mortality and migration (One run's and a
    scenario's): whether it was given a schedule of each from SPEHS › Mortality & migration
    inputs (spehs_inputs.py; not imported, which would bring Shiny and the engine into this
    module), whose rows follow. Short, so that a README does not wrap them."""
    return [("Background mortality", "from the inputs (below)" if background
             else "Gwembe table (the model's own)"),
            ("Migration", "from the inputs (below)" if migration
             else "none (a closed population)")]


def spehs_rows(pop, group="SPEHS run"):
    """The settings of a SPEHS run, from the run itself (`pop.p`, the engine's arguments, and
    `pop.app_params["made_from"]`, the schedules it was given: SPEHS › Mortality & migration
    inputs', spehs_inputs.py)."""
    p = pop.p
    made = (getattr(pop, "app_params", None) or {}).get("made_from")
    rows = _rows(group, [
        ("Starting population (copies of the 2,524 people)", int(p.scale)),
        ("Years recorded", int(p.years)),
        ("Random seed", int(p.seed)),
        ("HIV at the start, ages 15-49 (%; each person by chance)", 100.0 * p.seed_prevalence),
        # in the slider's unit, which is a scenario's lever's too
        ("Infection from outside (per 10,000 a month, ages 15-48)",
         1e4 * float(p.random_incidence)),
        *spehs_schedule_settings(p.background_mx is not None, p.out_rate is not None)])
    kinds = (("mortality",) if p.background_mx is not None else ()) + \
        (("migration",) if p.out_rate is not None else ())
    return rows + schedule_rows(made, False, kinds)


def fieldwork_rows(fw, observed=True, group="Fieldwork (HDSS)"):
    """SPEHS › One run's fieldwork: a `spehs.study.Fieldwork`. `observed` False: the file holds
    the complete history only, which takes just its calendar from the fieldwork."""
    if not observed:
        return _rows(group, [("Calendar date of year 0", fw.start_date)])
    lo, hi = fw.found
    s, va = fw.sero, fw.va
    rows = [("Rounds per year", int(fw.rounds_per_year))] + \
        _fieldwork_months(fw.round_months, fw.rounds_per_year) + [
            ("Chance a household is found in a round (%; each round's drawn from this range)",
             f"{value(100 * lo)} to {value(100 * hi)}"),
            ("Calendar date of year 0", fw.start_date),
            ("Serosurvey", f"every {int(s.every)} round(s)" if s.enabled else "none")]
    if s.enabled:
        rows.append(("Consent to an HIV test (%)", 100.0 * s.consent))
    rows.append(("Verbal autopsy done (%)", 100.0 * va.completion if va.enabled else 0))
    if va.enabled:
        rows += [("VA sensitivity for AIDS (%)", 100.0 * va.sensitivity),
                 ("VA specificity for AIDS (%)", 100.0 * va.specificity)]
    return _rows(group, rows)


PERIODS = {0: "Whole HDSS", 5: "5 years", 1: "1 year"}
AGES = {"standard": "0, 1-4, 5-9, ...", "five": "5-year", "single": "Single years"}


def analysis_rows(periods, ages, fixed=False):
    """The periods and age groups of the SPEHR analyses in the file."""
    note = " (always, for this table)" if fixed else ""
    return _rows("Analysis", [
        ("Periods (AD_Time_Intervals)", PERIODS.get(int(periods), periods) + note),
        ("Age groups (AD_Age_Groups)", AGES.get(ages, ages) + note)])


# ----------------------------------------------------------------------------- the record

class Record:
    """What made one download: its title, file name and settings rows ((group, setting,
    value), in order), and the moment it was made."""

    def __init__(self, title, filename, settings, when=None):
        self.title, self.filename = title, filename
        self.when = when or now()
        self.settings = [(plain(g), plain(s), value(v)) for g, s, v in settings]

    # ------------------------------------------------------------------ as tables

    def head(self):
        return [("This file", "Made by", f"{APP} {VERSION}"),
                ("This file", "Date made", stamp(self.when)),
                ("This file", "File", self.filename),
                ("This file", "Contents", plain(self.title))]

    def settings_table(self):
        """`Run_Settings` as (columns, rows)."""
        return ["Group", "Setting", "Value"], [list(r) for r in self.head() + self.settings]

    @staticmethod
    def dictionary_table(described, extra=()):
        """`Data_Dictionary` as (columns, rows). `described`: [(table's name in the file,
        dictionary key, its columns or None)]; a table is described once. `extra`: (name,
        meaning) lines for other objects in the file."""
        rows, seen = [], set()
        for name, key, cols in described:
            if name in seen:
                continue
            seen.add(name)
            _title, what, columns, notes = dictionary.describe(key, cols)
            rows.append([name, "(table)", what[:1].upper() + what[1:]])
            rows += [[name, c, m] for c, m in columns]
            rows += [[name, "(note)", n] for n in notes]
        rows += [[name, "(table)", m] for name, m in extra]
        return ["Table", "Column", "Meaning"], rows

    def tables(self, described, extra=()):
        """The two tables a multi-table file carries, as {name: (columns, rows)}. They
        describe themselves too."""
        described = list(described) + [(SETTINGS_TABLE, SETTINGS_TABLE, None),
                                       (DICTIONARY_TABLE, DICTIONARY_TABLE, None)]
        return {SETTINGS_TABLE: self.settings_table(),
                DICTIONARY_TABLE: self.dictionary_table(described, extra)}

    def numpy_tables(self, described, extra=()):
        """The same two tables as {name: {column: array}}, the SPEHR writers' form."""
        out = {}
        for name, (cols, rows) in self.tables(described, extra).items():
            out[name] = {c: np.array([r[j] for r in rows], dtype=object)
                         for j, c in enumerate(cols)}
        return out

    # ------------------------------------------------------------------ as text

    def readme(self, files, described, extra=()):
        """README.txt: the settings, the files in the zip and what their columns mean.
        `files`: [(file name, a line on it)]; `described` and `extra` as `dictionary_table`."""
        def wrap(text, indent):
            return textwrap.fill(text, WIDTH, initial_indent=indent, subsequent_indent=indent)

        def pairs(rows, indent="  "):
            w = min(max((len(a) for a, _ in rows), default=0), 60)
            out = []
            for a, b in rows:
                lead = f"{indent}{a.ljust(w)}  "
                out.append(textwrap.fill(b, WIDTH, initial_indent=lead,
                                         subsequent_indent=" " * (len(indent) + w + 2))
                           if b else lead.rstrip())
            return out

        L = [f"{APP} {VERSION}: {plain(self.title)}",
             f"Made: {stamp(self.when)}",
             f"File: {self.filename}", "",
             wrap(f"{APP} is a teaching app: these are simulated data. This file says what "
                  "made them and what the columns mean. The same version of the app with the "
                  "settings below gives the same data again.", ""),
             "", "SETTINGS", "========"]
        group = None
        block = []
        for g, s, v in self.settings + [(None, "", "")]:
            if g != group:
                L += pairs(block)
                block = []
                if g is not None:
                    L += ["", g]
                group = g
            block.append((s, v))
        L += ["", "FILES", "=====", ""]
        L += pairs(list(files) + [(README, "this file")], indent="")
        L += ["", "TABLES AND COLUMNS", "=================="]
        seen = set()
        for name, key, cols in described:
            if name in seen:
                continue
            seen.add(name)
            title, what, columns, notes = dictionary.describe(key, cols, group=True)
            L += ["", name if title.startswith(name) else f"{name}: {title}",
                  wrap(what[:1].upper() + what[1:] + ".", "  ")]
            L += pairs(columns, indent="    ")
            for n in notes:
                L.append(textwrap.fill(n, WIDTH, initial_indent="  Note: ",
                                       subsequent_indent="        "))
        for name, m in extra:
            L += ["", name, wrap(m[:1].upper() + m[1:] + ".", "  ")]
        return "\n".join(L) + "\n"

    # ------------------------------------------------------------------ as files

    def zip(self, members, described, extra=(), lines=None):
        """The download as a zip: `members` ({file name: text or bytes}, unchanged) and
        README.txt. `lines`: {file name: a line on it} for the README (else the described
        table's title, for a file named as its table)."""
        lines = lines or {}
        titles = {name: dictionary.entry(key).title for name, key, _ in described}
        files = [(name, lines.get(name, titles.get(name, ""))) for name in members]
        return exporters.to_zip(
            dict(members, **{README: self.readme(files, described, extra)}), self.when)


# ----------------------------------------------------------------------------- DuckDB

def duckdb_bytes(spehr, tables, ad, record, described):
    """A SPEHR database as a DuckDB file's bytes: what `spehr.to_duckdb(tables, ad=ad)` writes
    (the tables, the SQL analyses' tables and views), and `Run_Settings` and
    `Data_Dictionary`. The file is made in a temp folder that is removed whatever happens."""
    import duckdb

    extra = record.tables(described, dictionary.DUCKDB_ONLY)
    with tempfile.TemporaryDirectory(prefix="popsims-duckdb-") as d:
        path = os.path.join(d, "spehr.duckdb")
        con = duckdb.connect(path)
        try:
            spehr.build_duckdb(con, {k: v for k, v in tables.items() if not k.startswith("AD_")
                                     and k not in spehr.ANALYSIS_TABLES}, ad)
            for name, (cols, rows) in extra.items():
                con.execute(f'CREATE TABLE "{name}" ('
                            + ", ".join(f'"{c}" VARCHAR' for c in cols) + ")")
                con.executemany(f'INSERT INTO "{name}" VALUES ('
                                + ", ".join("?" for _ in cols) + ")", rows)
        finally:
            con.close()
        with open(path, "rb") as f:
            return f.read()


# ----------------------------------------------------------------------------- SPEHR databases

DATABASES = {"truth": "the complete history (files named truth)",
             "observed": "the HDSS record (files named observed)"}


def spehr_download(spehr, record, dbs, fmt, prefix, ad_of, check=None):
    """A download of one or both SPEHR databases with its record. `dbs`: {"truth" or
    "observed": (tables, analysis)}, the analysis a dict of tables or a function that gives
    it (not called for DuckDB, whose analyses the SQL makes); `fmt`: "duckdb", "json", "csv"
    or "graphml"; `ad_of(tables)`: the periods and age groups for the DuckDB file;
    `check()`, if given, is called before each database and before the zip (a failsafe that
    raises to stop a download past its usual limit; resources.gated_download).

    One DuckDB or JSON file is returned as it is, with `Run_Settings` and `Data_Dictionary`
    among its tables; anything else is a zip with README.txt (and, for CSV, the two tables as
    files beside the others)."""
    files, lines, described, extra = {}, {}, [], ()
    for name, (tabs, analysis) in dbs.items():
        if check is not None:
            check()
        base = {k: v for k, v in tabs.items() if not k.startswith("AD_")
                and k not in spehr.ANALYSIS_TABLES}
        if fmt == "duckdb":
            desc = [(k, k, list(v)) for k, v in base.items()] + \
                [(k, k, None) for k in spehr.ANALYSIS_TABLES]
            f = f"{prefix}_{name}.duckdb"
            files[f] = duckdb_bytes(spehr, tabs, ad_of(tabs), record, desc)
            lines[f] = (f"{DATABASES[name]}, a DuckDB database; its tables {SETTINGS_TABLE} "
                        f"and {DICTIONARY_TABLE} repeat this file")
            extra = dictionary.DUCKDB_ONLY
            described += desc
            continue
        full = dict(tabs, **(analysis() if callable(analysis) else analysis))
        if fmt == "graphml":
            f = f"{prefix}_{name}.graphml"
            files[f] = spehr.to_graphml(tabs, full)
            lines[f] = f"{DATABASES[name]}: the persons and the relations between them"
            described.append((f, "graphml", None))
            continue
        desc = [(k, k, list(v)) for k, v in full.items()]
        own = record.numpy_tables(desc)
        if fmt == "json":
            f = f"{prefix}_{name}.json"
            files[f] = spehr.to_json(dict(full, **own))
            lines[f] = (f"{DATABASES[name]}: one JSON object, {{table: {{column: [values]}}}}; "
                        f"its tables {SETTINGS_TABLE} and {DICTIONARY_TABLE} repeat this file")
        else:
            for k, v in dict(full, **own).items():
                files[f"{name}/{k}.csv"] = spehr.table_csv(v)
                lines[f"{name}/{k}.csv"] = dictionary.entry(k).title
        described += desc
    if len(files) == 1 and fmt in ("duckdb", "json"):
        return next(iter(files.values()))
    if check is not None:
        check()
    return record.zip(files, described, extra, lines)
