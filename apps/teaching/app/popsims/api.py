"""popsims from other programs: the app's simulators as Python functions (Sam, 2026-12-22).

    import popsims

    f = popsims.forecast(tfr=4.2, years=50, runs=20, seed="my phrase")
    f.table("summary_runs")["population"]
    f.save("results/")                       # the file the app's Export page gives

    s = popsims.spehs(years=20, hiv_start=5, seed="someone at example.org")
    s.table("rates", db="truth").to_csv("rates.csv")

- `project`, `forecast`, `spehs` and `compare` make a run and give an object with its tables
  and files. They are the app's own simulators, run by the same code (projection.py,
  spehs_run.py, comparison.py), so the same settings and seed give the same numbers and files.
- Inputs are given by name: `names(kind)` lists them, with their ranges. Any left out has the
  app's starting value. A name that does not exist, or a value out of range, is an error
  (SettingsError): nothing is changed silently.
- `Settings` holds every input of the app. `Settings.load` reads a settings file saved by the
  app, and `Settings.save` writes one the app can load.
- A run too large for the computer is refused before it starts (TooLarge), and one that grows
  too large is stopped (Stopped). `large=True` allows what the app allows only after its two
  warnings; the checks of memory and disk stay."""

import copy
import datetime
import difflib
import functools
import json
import math
from pathlib import Path

import numpy as np

from popsims import (comparison, exporters, page_inputs, paths, projection,
                     projection_files, provenance, resources, scenarios, seeds, settings_file,
                     spehs_run, spehs_rust, spehs_schedules,
                     vocabulary)
from popsims.base import DB_LIMIT_GB, database_gb
from spehs import spehr, study

__all__ = ["Comparison", "Forecast", "Projection", "Settings", "SettingsError", "SpehsRun",
           "Stopped", "Table", "TooLarge", "compare", "forecast", "names", "project", "spehs"]


class SettingsError(ValueError):
    """A setting that does not exist, or a value it cannot have."""


class TooLarge(RuntimeError):
    """The computer does not appear able to do this, or it needs `large=True`."""


class Stopped(RuntimeError):
    """The run was stopped as it went: memory was running out, or it took far too long."""


# ---------------------------------------------------------------------------------- inputs

@functools.cache
def _page():
    """The app's inputs, their ranges and starting values (page_inputs.Page), from
    parameters.json, which tools/make_parameters.py writes from the app's page."""
    text = (Path(__file__).with_name("parameters.json")).read_text(encoding="utf-8")
    d = json.loads(text)
    inputs = {i: page_inputs.Input(**x) for i, x in d["inputs"].items()}
    for x in inputs.values():
        if x.kind == "range":
            x.value = tuple(x.value)
    return page_inputs.Page(inputs, {}, d["names"])


def _number(value):
    if isinstance(value, bool):
        raise ValueError
    x = float(value)
    if not math.isfinite(x):
        raise ValueError
    return x


def _held(inp, value):
    """`value` as the input `inp` holds it, or ValueError. A slider here takes any number in its
    range, not only those on its step."""
    if inp.kind == "slider":
        x = _number(value)
        if not inp.lo <= x <= inp.hi:
            raise ValueError
        return int(x) if float(inp.step).is_integer() and x.is_integer() else x
    if inp.kind == "numeric":
        x = _number(value)
        if not page_inputs.valid(inp, x):
            raise ValueError
        return int(x) if x.is_integer() else x
    if inp.kind == "range":
        lo, hi = (_number(x) for x in value)
        if not inp.lo <= lo <= hi <= inp.hi:
            raise ValueError
        return lo, hi
    if inp.kind in ("select", "radio"):
        if str(value) not in inp.choices:
            raise ValueError
        return str(value)
    if inp.kind == "date" and isinstance(value, datetime.date):
        value = value.isoformat()[:10]
    if not page_inputs.valid(inp, value):
        raise ValueError
    return value


def _can_hold(inp, value):
    try:
        _held(inp, value)
    except (TypeError, ValueError, OverflowError):
        return False
    return True


def _allowed(inp):
    """The values an input takes, in words."""
    if inp.kind in ("slider", "numeric"):
        whole = "a whole number" if float(inp.step).is_integer() else "a number"
        return f"{whole} from {inp.lo:g} to {inp.hi:g}"
    if inp.kind == "range":
        return f"two numbers (low, high) from {inp.lo:g} to {inp.hi:g}"
    if inp.kind in ("select", "radio"):
        return "one of " + ", ".join(repr(c) for c in inp.choices)
    return {"checkbox": "True or False", "date": "a date (YYYY-MM-DD)",
            "file": "a CSV file's path, or its columns as a dict"}.get(inp.kind, "text")


def _label(i):
    inp = _page().inputs[i]
    return inp.label or _page().names.get(i, i)


def _file_entry(name, value):
    """A file input's value (what inputs.read_text reads): from a CSV file's path, or from its
    columns ({column: values}, a Table, or a pandas DataFrame)."""
    if isinstance(value, (str, Path)):
        path = Path(value).expanduser()
        if not path.is_file():
            raise SettingsError(f"{name}: there is no file {str(value)!r}")
        return [{"name": path.name, "datapath": str(path)}]
    if isinstance(value, Table):
        value = value.to_dict()
    elif hasattr(value, "columns") and hasattr(value, "to_dict"):       # a pandas DataFrame
        value = {c: list(value[c]) for c in value.columns}
    try:
        columns = {str(c): list(v) for c, v in value.items()}
    except (AttributeError, TypeError):
        raise SettingsError(f"{name}: give a CSV file's path, or its columns as a dict") from None
    if len({len(v) for v in columns.values()}) != 1:
        raise SettingsError(f"{name}: the columns are not of one length")
    text = exporters.to_csv((list(columns), list(zip(*columns.values()))))
    return [{"name": "(given by a program)", "text": text}]


class Settings:
    """Every input of the app, at its starting value until it is set.

    `Settings()`, `Settings.load("popsims_settings.json")`; `settings.set("forecast", tfr=3)`
    (`kind`: "forecast", "spehs" or "scenarios", whose names are used; the app's own ids, such
    as `s_tfr`, need no kind); `settings["s_tfr"]`; `settings.save("mine.json")`."""

    def __init__(self, settings=None):
        if settings is not None:
            self._values, self._files = dict(settings._values), dict(settings._files)
            self.nudges = {k: a.copy() for k, a in settings.nudges.items()}
            self.notes = list(settings.notes)
            return
        page = _page()
        self._values = page.defaults(settings_file.kept(page)) | {"reveal": False}
        self._files = {}
        #: the ▲▼ clicks on the schedules: {"mx", "fx", "nu", "nu_in": arrays} (`nudge`)
        self.nudges = projection.no_clicks()
        #: what `load` left as it was, and why
        self.notes = []

    # ------------------------------------------------------------------ reading and setting

    def __getitem__(self, i):
        """The value of an input, by the app's id."""
        if i in self._files:
            return self._files[i][0]["name"]
        if i in self._values:
            return self._held_value(i)
        raise SettingsError(f"there is no setting {i!r}")

    def _held_value(self, i):
        """An input's value; the years between which a schedule changes stop at the years
        projected, as the page's sliders do."""
        v = self._values.get(i)
        return paths.within(v, self._values["years"]) if i in paths.SPANS else v

    def value(self, i):
        """What the app's page would give for the input `i` (the simulators read this)."""
        return self._files[i] if i in self._files else self._held_value(i)

    def _id(self, kind, name):
        table = vocabulary.KINDS.get(kind, {})
        if name in table:
            return table[name]
        inp = _page().inputs.get(name)
        if inp is not None and (name in self._values or inp.kind == "file"):
            return name
        near = difflib.get_close_matches(name, [*table, *self._values], 3, 0.6)
        raise SettingsError(
            f"there is no setting {name!r}" + (f" for {kind}" if kind else "")
            + (f": did you mean {', '.join(near)}?" if near else "")
            + (f" popsims.names({kind!r}) lists them." if kind else ""))

    def set(self, kind=None, /, **changes):
        """Set inputs, by name (`names(kind)`) or by the app's id, and return these settings. A
        name may bring the choice it needs: `tfr_end` makes fertility change over the
        projection, `mortality_file` makes mortality come from the file (vocabulary.IMPLIES)."""
        if kind is not None and kind not in vocabulary.KINDS:
            raise SettingsError(f"there is no kind {kind!r}: use " + ", ".join(vocabulary.KINDS))
        given = {self._id(kind, name): (name, value) for name, value in changes.items()}
        implied = {}
        for i, (name, _) in given.items():
            for j, x in vocabulary.IMPLIES.get(i, {}).items():
                if j in given:
                    continue                    # the caller's own choice stands
                if implied.setdefault(j, (x, name))[0] != x:
                    raise SettingsError(f"{name} and {implied[j][1]} cannot be given together: "
                                        "the schedule comes from a file or from the model")
        # checked before anything is set, so an error leaves the settings as they were
        new = copy.copy(self._values) | {j: x for j, (x, _) in implied.items()}
        files, knots = dict(self._files), {}
        for i, (name, value) in given.items():
            inp = _page().inputs[i]
            if inp.kind == "file":
                if value is None:
                    files.pop(i, None)
                else:
                    files[i] = _file_entry(name, value)
            elif i in _KNOTS and not isinstance(value, str):
                knots[i] = (name, value)
            elif inp.kind == "text":
                new[i] = seeds.text(value) if i.endswith("seed") else str(value)
            else:
                try:
                    new[i] = _held(inp, value)
                except (TypeError, ValueError, OverflowError):
                    raise SettingsError(f"{name} ({_label(i)}) cannot be {value!r}: it takes "
                                        f"{_allowed(inp)}") from None
        if {"years", "width"} & given.keys() and new["years"] % int(new["width"]):
            raise SettingsError(f"years cannot be {new['years']}: a projection goes in steps of "
                                f"{new['width']} years (age_width), so give a multiple of it")
        for i in paths.SPANS & given.keys():
            if new[i][1] > new["years"]:
                raise SettingsError(f"{given[i][0]} goes to year {new[i][1]:g}, past the "
                                    f"{new['years']} years projected (years)")
        for i, (name, value) in knots.items():
            new[i] = self._knots(name, i, value, new)
        self._values, self._files = new, files
        return self

    @staticmethod
    def _knots(name, i, value, values):
        """Knots given as (year, value) pairs, as the page's editor writes them: (share of the
        years of change, value)."""
        a, b = paths.within(values[f"{_KNOTS[i][0]}_span"], values["years"])
        inp = _page().inputs[_KNOTS[i][1]]
        try:
            pairs = [(_number(t), _number(y)) for t, y in value]
        except (TypeError, ValueError):
            raise SettingsError(f"{name}: give the knots as (year, value) pairs") from None
        if b <= a and pairs:
            raise SettingsError(f"{name}: the years of change ({a:g}, {b:g}) leave no room for "
                                "a curve")
        shares = [((t - a) / (b - a), y) for t, y in pairs]
        # what the page's editor would move, or drop, is refused here
        gap = paths.KNOT_GAP
        if len(paths.clean_knots(shares, inp.lo, inp.hi)) != len(pairs) or \
                any(not (gap - 1e-9 <= t <= 1 - gap + 1e-9 and inp.lo <= y <= inp.hi)
                    for t, y in shares):
            raise SettingsError(
                f"{name}: at most {paths.MAX_KNOTS} knots, between the years "
                f"{a + gap * (b - a):g} and {b - gap * (b - a):g}, at least {gap * (b - a):g} "
                f"years apart, with values from {inp.lo:g} to {inp.hi:g}")
        return json.dumps([[t, y] for t, y in sorted(shares)])

    def nudge(self, page, age, clicks, sex="both", rate="out"):
        """The app's ▲▼ buttons: move the schedule `page` ("fertility", "mortality" or
        "migration") at the 5-year age group that holds `age` by `clicks` (below 0: down).
        `sex` ("both", "female", "male") for mortality and migration; `rate` ("out", "in") for
        migration. Fertility has buttons at ages 10 to 54 only. Clicks add up, to 40 either way.
        Returns these settings."""
        if page not in vocabulary.PAGES or sex not in ("both", "female", "male") or \
                rate not in ("out", "in"):
            raise SettingsError("nudge(page, age, clicks, sex, rate): page is fertility, "
                                "mortality or migration; sex both, female or male; rate out "
                                "or in")
        key = {"fertility": "fx", "mortality": "mx"}.get(page, "nu" if rate == "out" else "nu_in")
        g, a = min(int(age) // 5, projection.inputs.N5 - 1), self.nudges[key]
        if int(age) < 0 or int(clicks) != clicks:
            raise SettingsError("nudge: age is 0 or more, and clicks a whole number")
        if key == "fx" and g not in projection.inputs.FERT_NUDGE:
            raise SettingsError(f"nudge: fertility changes at ages 10 to 54, not {int(age)}")
        rows = [()] if key == "fx" else {"both": [0, 1], "female": [0], "male": [1]}[sex]
        for r in rows:
            at = (g,) if r == () else (r, g)
            a[at] = max(-settings_file.NUDGES[0][2], min(settings_file.NUDGES[0][2],
                                                         a[at] + int(clicks)))
        return self

    # ------------------------------------------------------------------ settings files

    @classmethod
    def load(cls, path, **files):
        """The settings in a file saved by the app (JSON, Excel or CSV) or by `save`. A
        settings file does not hold files of your own: give them again by name, as in
        `Settings.load("s.json", fertility_file="mine.csv")`. What could not be set is in
        `notes`."""
        s = cls()
        try:
            values, nudges, notes, _ = settings_file.parse(Path(path).expanduser().read_bytes(),
                                                           _page(), valid=_can_hold)
        except settings_file.NotSettings as e:
            raise SettingsError(f"{path}: {e}") from None
        s._values.update({i: _held(_page().inputs[i], v) for i, v in values.items()})
        s.nudges.update(nudges)
        s.notes = notes
        for name, value in files.items():
            kind = "spehs" if name in ("sm_file", "sn_file") else "forecast"
            i = s._id(kind, name)
            if _page().inputs[i].kind != "file":
                raise SettingsError(f"{name} is not a file: set it with .set()")
            s._files[i] = _file_entry(name, value)
        return s

    def save(self, path):
        """Write a settings file that the app's Save & load page, and `load`, can read; its form
        is the name's (.json, .xlsx or .csv). A slider's value between its steps is written as
        it is: `load` takes it, and the app says that it left it out."""
        path = Path(path).expanduser()
        fmt = path.suffix[1:].lower()
        if fmt not in settings_file.FORMATS:
            raise SettingsError(f"{path.name}: a settings file is .json, .xlsx or .csv")
        d = settings_file.collect(
            _page(), self._held_value, self.nudges,
            {p: self._name(f"{p}_file") for p in settings_file.FILES},
            values_files={p: self._name(f"{p}_values") for p in paths.SERIES})
        return _write(path, path.name, settings_file.to_file(d, fmt, _page()))

    def _name(self, i):
        return self._files[i][0]["name"] if i in self._files else None

    def __repr__(self):
        page = _page()
        changed = [f"{i}={v!r}" for i, v in self._values.items()
                   if i in page.inputs and v != page.inputs[i].value]
        return f"Settings({', '.join(changed + [f'{i}={self[i]!r}' for i in self._files])})"


#: a curve's knots: input id -> (page prefix, the slider whose range they keep to)
_KNOTS = {paths.knots_id(i): (p, i) for p, cols in paths.SERIES.items() for i, _ in cols}


def names(kind):
    """The names of the inputs of a `kind` of run ("forecast", "spehs", "scenarios"), as a Table:
    the name, what it is, the values it takes, its starting value and the app's id."""
    if kind not in vocabulary.KINDS:
        raise SettingsError(f"there is no kind {kind!r}: use " + ", ".join(vocabulary.KINDS))
    start, rows = Settings(), []
    for name, i in vocabulary.KINDS[kind].items():
        takes = "knots as (year, value) pairs" if i in _KNOTS else _allowed(_page().inputs[i])
        first = [] if i in _KNOTS else start.value(i)
        rows.append([name, _label(i), takes, first, i])
    if kind == "scenarios":
        rows += [[f"a and b: {k}", label, f"a number from {lo:g} to {hi:g}", default,
                  f"sc_a_{k}, sc_b_{k}"]
                 for k, label, _t, _c, _h, lo, hi, default, _s, _u in scenarios.LEVERS]
    return Table(["name", "meaning", "takes", "start", "id"], rows)


# ---------------------------------------------------------------------------------- tables

class Table:
    """A table of results: `columns` (names) and `rows` (lists, in the columns' order; a missing
    value is None). `table["age"]` is a column, `len(table)` its rows, and iterating gives a
    dict for each row."""

    def __init__(self, columns, rows):
        self.columns = list(columns)
        self.rows = [[exporters.clean(v) for v in r] for r in rows]

    def __len__(self):
        return len(self.rows)

    def __iter__(self):
        return (dict(zip(self.columns, r)) for r in self.rows)

    def __getitem__(self, column):
        if column not in self.columns:
            raise KeyError(f"there is no column {column!r}: {', '.join(self.columns)}")
        k = self.columns.index(column)
        return [r[k] for r in self.rows]

    def __repr__(self):
        head = "\n".join("  " + "  ".join("" if v is None else provenance.value(v) for v in r)
                         for r in self.rows[:5])
        more = f"\n  … {len(self) - 5:,} more" if len(self) > 5 else ""
        return f"Table, {len(self):,} rows\n  {'  '.join(self.columns)}\n{head}{more}"

    def to_dict(self):
        """{column: its values}."""
        return {c: [r[k] for r in self.rows] for k, c in enumerate(self.columns)}

    def to_csv(self, path=None):
        """The table as CSV: written to `path`, or its text if no path is given."""
        text = exporters.to_csv((self.columns, self.rows))
        return text if path is None else _write(Path(path), "table.csv", text)

    def to_pandas(self):
        """The table as a pandas DataFrame (pandas must be installed)."""
        import pandas
        return pandas.DataFrame(self.rows, columns=self.columns)


def _write(path, filename, data):
    """Write `data` to `path`, or, when `path` is a folder (it exists as one, or its name has no
    extension), to `filename` in it. Returns the file's path."""
    path = Path(path).expanduser()
    if path.is_dir() or not path.suffix:
        path = path / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
    return path


def _form(path, fmt, formats):
    """The form of a file: `fmt`, or what the path's extension says, or the first of
    `formats`."""
    formats, ext = list(formats), Path(path).suffix[1:].lower()
    if fmt is None:
        fmt = ext if ext in formats else "csv" if ext == "zip" else formats[0]
        if ext and ext not in ("zip", *formats):
            raise ValueError(f"{Path(path).name}: use {', '.join(formats)}")
    if fmt not in formats:
        raise ValueError(f"there is no form {fmt!r}: use {', '.join(formats)}")
    return fmt


def _named(path, filename):
    """The path, checked against the file made: a zip must not be named as a CSV."""
    path = Path(path)
    if path.suffix and not path.is_dir() and path.suffix.lower() != Path(filename).suffix:
        raise ValueError(f"{path.name}: this file is a {Path(filename).suffix} file (its data "
                         "with a README that says what made it). Name it so, or give a folder; "
                         "a table alone is .table(...).to_csv(path)")
    return path


def _database_allowed(person_years, large, both, fmt):
    """Raise TooLarge if a run's SPEHR database is past what the app builds without warnings
    (`large`: allowed), or past what this computer can hold."""
    gb = database_gb(person_years)
    if gb <= DB_LIMIT_GB:
        return None
    if not large:
        raise TooLarge(f"the run has {person_years:,.0f} person-years, and building its SPEHR "
                       f"database would take about {gb:.1f} GB of memory (the usual limit is "
                       f"{DB_LIMIT_GB:g} GB). Make the run smaller, or make it with large=True")
    need = resources.database_need(person_years, both, fmt)
    why = resources.refusal(need)
    if why:
        raise TooLarge(why)
    return resources.checker(resources.Failsafe(need), 4)


# ------------------------------------------------------------------ projection and forecast

class Projection:
    """A cohort-component projection (`project`). `settings`: its inputs; `tables`: its tables,
    {name: what it holds}."""

    tables = {k: projection_files.DATASETS[k] for k in projection_files.FROM_INPUTS}

    def __init__(self, settings):
        self.settings = settings
        self._model = projection.Model(settings.value, lambda key: settings.nudges[key], _page())
        self._files = projection_files.Files(self._model, self._no_runs, self._no_runs, None)
        # computed now, so a file that cannot be read says so here
        self._model.det()

    @staticmethod
    def _no_runs(*_):
        raise ValueError("a projection has no forecast runs: use popsims.forecast()")

    def _check(self, name, run=1):
        if name not in self.tables:
            raise ValueError(f"there is no table {name!r}: use {', '.join(self.tables)}")
        if name in projection_files.SCHEDULES and self._model.hidden():
            raise ValueError("the mystery population is hidden: set reveal=True to see its "
                             "schedules")

    def table(self, name="summary_projection"):
        """One of `tables`, as a Table."""
        self._check(name)
        return Table(*self._files.table(name))

    def counts(self):
        """The population as an array: (time, sex, age group), women first."""
        return np.array(self._model.det()["K"])

    @property
    def years(self):
        """The years of the times in `counts`, from the start (0)."""
        return np.arange(self._model.steps() + 1) * self._model.n_width()

    @property
    def ages(self):
        """The first age of each age group."""
        return np.array(self._model.params()["ages"])

    def summary(self):
        """The measures of the schedules (at the start, when they change): a dict of tfr, nrr,
        e0 of each sex, the growth rates and more."""
        if self._model.hidden():
            raise ValueError("the mystery population is hidden: set reveal=True to see its "
                             "summary")
        return {k: v for k, v in self._model.summ().items() if np.ndim(v) == 0}

    def save(self, path, table="summary_projection", fmt=None):
        """Write a table's file as the app's Export page gives it, with what made it. `path`: a
        folder (the file has the app's name) or a file; `fmt`: "csv" (a zip with a README),
        "xlsx", "txt" or "json", else the path's own. Returns the file's path."""
        self._check(table)
        fmt = _form(path, fmt, projection_files.FORMATS)
        name = self._files.filename(table, fmt)
        return _write(_named(path, name), name, self._files.file(table, fmt))


class Forecast(Projection):
    """A stochastic forecast (`forecast`): the projection, and `runs` simulated populations of
    individual people. Runs are numbered from 1; a table of one run takes `run`."""

    tables = {k: v for k, v in projection_files.DATASETS.items() if k != "all"}

    def __init__(self, settings, large=False, _of=None):
        super().__init__(settings)
        self.large = large
        if _of is None:
            self._res = self._model.forecast()
            self._measures = functools.cache(lambda: projection.measures_of_runs(self._res))
        else:
            self._res, self._measures = _of._res, _of._measures
        self._observer = projection.Observer(lambda: self._res, settings.value)
        self._files = projection_files.Files(self._model, lambda: self._res,
                                             lambda: self._measures(), self._observer)

    @property
    def runs(self):
        return self._res["reps"]

    @property
    def seed(self):
        """The seed's number: what the text given stands for."""
        return self._res["seed"]

    def _run(self, run):
        if not (isinstance(run, (int, np.integer)) and 1 <= run <= self.runs):
            raise ValueError(f"there is no run {run!r}: this forecast has runs 1 to {self.runs}")
        return int(run) - 1

    def counts(self):
        """The runs' populations as an array: (run, time, sex, age group), women first. The
        projection's are `projection.counts()`."""
        return np.array(self._res["counts"])

    @functools.cached_property
    def projection(self):
        """The projection with the same inputs (Projection)."""
        return Projection(self.settings)

    def table(self, name="summary_runs", run=1):
        """One of `tables`, as a Table; `run` (from 1) for a table of one run."""
        self._check(name)
        r = self._run(run)
        if name in projection_files.SPEHR_TABLES:
            _database_allowed(self._observer.person_years(r), self.large, True, "csv")
        return Table(*self._files.table(name, r))

    def observe(self, **fieldwork):
        """The same runs with other fieldwork by the HDSS: rounds_per_year, round_months, found
        and start_date. Returns a new Forecast; nothing is simulated again."""
        s = Settings(self.settings).set("forecast", **fieldwork)
        _only(self.settings, s, ("ob_rpy", "ob_months", "ob_found", "ob_start"),
              "rounds_per_year, round_months, found and start_date")
        return Forecast(s, self.large, _of=self)

    def save(self, path, table="all", fmt=None, run=1):
        """Write a table's file, or "all" the tables that are not of one run, as the app's
        Export page gives it (Projection.save)."""
        if table != "all":
            self._check(table)
        r = self._run(run)
        fmt = _form(path, fmt, projection_files.FORMATS)
        if table in projection_files.SPEHR_TABLES:
            _database_allowed(self._observer.person_years(r), self.large, True, fmt)
        name = self._files.filename(table, fmt, r)
        return _write(_named(path, name), name, self._files.file(table, fmt, r))

    def database(self, db="observed", run=1):
        """A run's SPEHR database and its analyses, {table: Table}: `db` "observed" (the HDSS's
        record) or "truth" (the complete history)."""
        r = self._run(run)
        _one_of("db", db, ("observed", "truth"))
        self._files.check_kept(r)
        _database_allowed(self._observer.person_years(r), self.large, True, "csv")
        tabs, analysis = self._observer.spehr(r)[db]
        return {k: Table(*spehr.table_rows(t)) for k, t in (tabs | analysis).items()}

    def save_database(self, path, db="observed", fmt=None, run=1):
        """Write a run's SPEHR database: `db` "observed", "truth" or "both"; `fmt` "duckdb",
        "csv" (a zip) or "json"."""
        r = self._run(run)
        _one_of("db", db, ("observed", "truth", "both"))
        self._files.check_kept(r)
        fmt = _form(path, fmt, projection_files.SPEHR_FORMATS)
        check = _database_allowed(self._observer.person_years(r), self.large, db == "both", fmt)
        name = self._files.spehr_filename(db, fmt, r)
        return _write(_named(path, name), name, _checked(
            lambda: self._files.spehr_file(db, fmt, r, check=check)))


def _one_of(what, value, choices):
    if value not in choices:
        raise ValueError(f"{what} is {', '.join(map(repr, choices))}, not {value!r}")


def _only(old, new, ids, words):
    """Raise unless only the settings `ids` differ: the others need a new run."""
    changed = [i for i in new._values if new._values[i] != old._values.get(i) and i not in ids]
    if changed or new._files.keys() != old._files.keys():
        raise SettingsError(f"only {words} can change without a new run")


def _checked(make):
    """`make()`, with the failsafe's request to stop as this module's error."""
    try:
        return make()
    except resources.Stop as e:
        raise Stopped(f"the file was not made: {e}") from None


def _settings(settings, kind, changes):
    if settings is not None and not isinstance(settings, Settings):
        settings = Settings.load(settings)
    return Settings(settings).set(kind, **changes)


def project(settings=None, /, **inputs):
    """A cohort-component projection. `settings`: a Settings or a settings file's path, else the
    app's starting values; `inputs`: what differs, by name (`names("forecast")`)."""
    return Projection(_settings(settings, "forecast", inputs))


def forecast(settings=None, /, *, large=False, **inputs):
    """A stochastic forecast, individual by individual, with its projection. As `project`, and
    `runs` and `seed` (a number or any text). `large`: allow a SPEHR database past the usual
    limit."""
    return Forecast(_settings(settings, "forecast", inputs), large)


# ---------------------------------------------------------------------------------- SPEHS

class SpehsRun:
    """One run of SPEHS (`spehs`), with the HDSS's record of it. `db` in what follows is "truth"
    (the complete history) or "observed" (the HDSS's record)."""

    #: its tables, {name: what it holds}
    tables = dict(spehs_run.TABLES)
    _AFTER = tuple(i for n, i in vocabulary.SPEHS.items()
                   if n in ("rounds_per_year", "round_months", "found", "start_date",
                            "serosurvey_every", "consent", "verbal_autopsy", "va_sensitivity",
                            "va_specificity", "period", "age_groups"))

    def __init__(self, settings, large=False, on_year=None, _of=None):
        self.settings, self.large = settings, large
        take = spehs_schedules.Schedules(settings.value).take
        self._inputs = spehs_run.Inputs(settings.value, take)
        self._pop = _simulate(self._inputs, large, on_year) if _of is None else _of._pop
        self._results = spehs_run.Results(lambda: self._pop, self._inputs)

    @property
    def seed(self):
        """The seed's number: what the text given stands for."""
        return int(self._pop.seed)

    @property
    def person_years(self):
        return spehs_run.person_years(self._pop)

    def series(self):
        """The population at the start of each year of the record (the day it began: 1 January
        unless start_date is another), as the engine counted it: a Table."""
        rows = self._pop.series
        cols = [k for k, v in rows[0].items() if np.ndim(v) == 0]
        return Table(cols, [[r[c] for c in cols] for r in rows])

    def table(self, name="year_by_year", db="truth"):
        """One of `tables`, as a Table."""
        _one_of("db", db, ("truth", "observed"))
        if name not in self.tables:
            raise ValueError(f"there is no table {name!r}: use {', '.join(self.tables)}")
        if name == spehs_run.YEARLY:
            t, cols = self._results.year_table(db)
            keys = [k for k, *_ in cols]
            return Table(*spehr.table_rows({k: np.asarray(t[k]) for k in keys}))
        A = self._results.truth() if db == "truth" else self._results.observed()
        return Table(*spehr.table_rows(A[study.KEY_TABLES[name]]))

    def database(self, db="observed"):
        """The SPEHR database, {table: Table}, without its analyses (`table`)."""
        _one_of("db", db, ("truth", "observed"))
        return {k: Table(*spehr.table_rows(t)) for k, t in self._results.databases()[db].items()}

    def observe(self, **changes):
        """The same run with other fieldwork (rounds_per_year, found, consent, …), or its
        analyses by another `period` or `age_groups`. Returns a new SpehsRun; nothing is
        simulated again."""
        s = Settings(self.settings).set("spehs", **changes)
        _only(self.settings, s, self._AFTER, "the fieldwork, period and age_groups")
        return SpehsRun(s, self.large, _of=self)

    def save(self, path, table="year_by_year", db="truth", fmt=None):
        """Write a table's file as the app's Export gives it: a zip of the table (`fmt` "csv" or
        "json"; `db` may be "both") and a README that says what made it."""
        _one_of("db", db, ("truth", "observed", "both"))
        if table not in self.tables:
            raise ValueError(f"there is no table {table!r}: use {', '.join(self.tables)}")
        fmt = _form(path, fmt, spehs_run.TABLE_FORMATS)
        name = self._results.table_filename(table, db, fmt)
        return _write(_named(path, name), name, self._results.table_file(table, db, fmt))

    def save_database(self, path, db="observed", fmt=None):
        """Write the SPEHR database: `db` "observed", "truth" or "both"; `fmt` "duckdb", "json",
        "csv" (a zip) or "graphml" (a zip: the network of people and relations)."""
        _one_of("db", db, ("truth", "observed", "both"))
        fmt = _form(path, fmt, spehs_run.DB_FORMATS)
        check = _database_allowed(self.person_years, self.large, db == "both", fmt)
        name = self._results.filename(db, fmt)
        return _write(_named(path, name), name, _checked(
            lambda: self._results.file(db, fmt, check=check)))


def _allowed_run(years, scale, large):
    """Raise TooLarge if a SPEHS run needs `large`, or more than this computer has."""
    need = resources.spehs_run_need(years, scale)
    usual = resources.PS_YEARS_USUAL
    if years > usual and not large:
        raise TooLarge(f"a run of {years} years is past the usual {usual} and grows large: "
                       + "; ".join(resources.facts(need)) + ". Pass large=True to run it")
    if years > usual or not resources.LIMITED:
        why = resources.refusal(need)
        if why:
            raise TooLarge(why)


def _simulate(inputs, large, on_year):
    """The run, under the failsafe the app's runs are under (resources.run_failsafe)."""
    years, scale = inputs.years(), inputs.scale()
    _allowed_run(years, scale, large)
    failsafe, state = resources.run_failsafe(years, scale)

    def after_year(year, residents, lives):
        if on_year is not None:
            on_year(year, residents)
        return failsafe(year, residents, lives)
    try:
        pop = inputs.simulate(after_year)
    except spehs_rust.Stopped as e:
        raise Stopped(f"the run was {e}: {state['why']}. Use fewer years or copies") from None
    why = resources.results_refusal(spehs_run.person_years(pop))
    if why:
        raise TooLarge(f"{why}. Use fewer years or copies")
    return pop


def spehs(settings=None, /, *, large=False, on_year=None, **inputs):
    """One run of SPEHS: households, marriage and affairs, births, HIV, deaths and migration.
    `inputs`: by name (`names("spehs")`); `seed`: a number or any text; `on_year(year,
    residents)`: called after each year; `large`: allow more than 60 years, and a database past
    the usual limit."""
    return SpehsRun(_settings(settings, "spehs", inputs), large, on_year)


class Comparison:
    """Two SPEHS scenarios, A and B, over several runs (`compare`)."""

    def __init__(self, settings, on_run=None):
        self.settings = settings
        take = spehs_schedules.Schedules(settings.value).take
        inputs = comparison.Inputs(settings.value, take)
        _allowed_run(inputs.years(), inputs.scale(), False)
        self._results = inputs.run(*(() if on_run is None else (
            lambda side, r, reps: on_run(side, r + 1, reps),)))

    def table(self):
        """The measures by year of A and B, their mean and range over the runs: a Table."""
        return Table(*comparison.table(self._results))

    def save(self, path):
        """Write the by-year table as the app's download: a zip of a CSV and a README."""
        name = f"{comparison.FILE}_csv.zip"
        return _write(_named(path, name), name, comparison.file(self._results))


def model_levers(settings):
    """`settings` with every lever of both scenarios at the model's own value. (The app starts
    with B different, to show something.)"""
    return settings.set(**{f"sc_{side}_{k}": v for side in comparison.SIDES
                           for k, v in scenarios.DEFAULTS.items()})


def compare(settings=None, /, *, a=None, b=None, on_run=None, **inputs):
    """Compare two SPEHS scenarios. `a` and `b`: each one's levers, as dicts (`affairs`, `casual`,
    `marriage`, `start`, `transmission`, `outside`); a lever not given has the model's own value,
    or the settings' when `settings` is given. `inputs`: what both share
    (`names("scenarios")`); `on_run(side, run, runs)`: called before each run."""
    s = _settings(settings, "scenarios", inputs)
    if settings is None:
        model_levers(s)
    for side, levers in (("a", a), ("b", b)):
        for k in levers or {}:
            if k not in vocabulary.LEVERS:
                raise SettingsError(f"{side}: there is no lever {k!r}: use "
                                    + ", ".join(vocabulary.LEVERS))
        s.set(**{f"sc_{side}_{k}": v for k, v in (levers or {}).items()})
    return Comparison(s, on_run)
