"""The tables and files of Projection & forecast: what the Export page downloads and what the API
gives (api.py), from one `projection.Model` and one `projection.Observer`."""

import numpy as np

from popsims import exporters, observation, provenance
from popsims.base import FEMALE, MALE
from popsims.rust import demog
from spehs import spehr, study

DATASETS = {
    "all": "Every table of the projection and the forecast, at once",
    "summary_projection": "Summary by year: the projection",
    "summary_runs": "Summary by year: forecast runs",
    "counts_projection": "Population by year, sex and age: projection",
    "counts_runs": "Population by year, sex and age: forecast runs",
    "inputs": "Input schedules (model and after nudges)",
    "lifetables": "Life tables used in the projection and the forecast",
    "micro": "Person records (microdata) for one run",
    "events": "Complete history: event history, one run",
    "obs_people": "HDSS record: registered people and observed time, one run",
    "obs_visits": "HDSS record: observation dates, one run",
    "obs_rounds": "HDSS record: fieldwork rounds, one run",
    "spehr_episodes": "SPEHR, HDSS record: event history (A_Observed_Episodes), one run",
    "spehr_intervals": "SPEHR, HDSS record: observed intervals (A_Observed_Intervals), one run",
    "spehr_truth_episodes": "SPEHR, complete history: event history (A_Observed_Episodes), "
                            "one run",
}
PER_RUN = ("micro", "events", "obs_people", "obs_visits", "obs_rounds", "spehr_episodes",
           "spehr_intervals", "spehr_truth_episodes")
# the tables made from the inputs as they are now, not from the forecast's runs
FROM_INPUTS = ("summary_projection", "counts_projection", "inputs", "lifetables")
# the one-run tables that use the calendar date of year 0 only, not the fieldwork
DATES_ONLY = ("micro", "events", "spehr_truth_episodes")
# the tables made from the run's observation by the HDSS (the Observation page's)
HDSS_TABLES = ("obs_people", "obs_visits", "obs_rounds")
# the SPEHR tables (Sam, 2026-12-05): each is (database, analysis table)
SPEHR_TABLES = {"spehr_episodes": ("observed", "A_Observed_Episodes"),
                "spehr_intervals": ("observed", "A_Observed_Intervals"),
                "spehr_truth_episodes": ("truth", "A_Observed_Episodes")}
# not given while a mystery population is hidden
SCHEDULES = ("inputs", "lifetables")
SPEHR_FORMATS = {"duckdb": "DuckDB database", "csv": "CSV (a zip of tables)", "json": "JSON"}
FORMATS = {"csv": "CSV", "xlsx": "Excel (.xlsx)", "txt": "Fixed-width text", "json": "JSON"}


def summary_table(m, flows, n, run=None, hide_tfr=False):
    """The summary measures `m` and the `flows` of one projection or run, a row a time."""
    T = len(m["total"]) - 1
    cols = (["run"] if run is not None else []) + [
        "year", "population", "females", "males", "sex_ratio", "dependency_ratio",
        "child_dependency", "old_age_dependency", "step_to_year", "births", "deaths"]
    mig_cols = ["immigrants", "emigrants"] if "immigrants" in flows else []
    cols += mig_cols + ["net_migrants", "growth_rate_pct", "cbr", "cdr", "net_migration_rate",
                        "tfr"]
    rows = []
    for k in range(T + 1):
        row = ([run] if run is not None else []) + [
            k * n, m["total"][k], m["female"][k], m["male"][k], m["sex_ratio"][k],
            m["dep_ratio"][k], m["child_dep"][k], m["old_dep"][k]]
        if k < T:
            row += [(k + 1) * n, flows["births"][k].sum(), flows["deaths"][k].sum()]
            row += [flows[c][k].sum() for c in mig_cols]
            # a mystery population's TFR is hidden with its fertility (blank until revealed)
            row += [flows["netmig"][k].sum(), 100 * m["growth"][k], m["cbr"][k], m["cdr"][k],
                    m["cnmr"][k], None if hide_tfr else m["tfr"][k]]
        else:
            row += [None] * (3 + len(mig_cols) + 6)
        rows.append(row)
    return cols, rows


def counts_table(K, n, ages, run=None):
    cols = (["run"] if run is not None else []) + ["year", "sex", "age", "count"]
    rows = []
    for k in range(K.shape[0]):
        for s, name in ((FEMALE, "F"), (MALE, "M")):
            for i, a in enumerate(ages):
                v = K[k, s, i]
                if np.isfinite(v):
                    rows.append(([run] if run is not None else []) + [k * n, name, int(a), v])
    return cols, rows


class Files:
    """`model`: projection.Model; `res()`: the forecast; `runs()`: its runs' measures
    (projection.measures_of_runs); `observer`: projection.Observer."""

    def __init__(self, model, res, runs, observer):
        self.model, self.res, self.runs, self.observer = model, res, runs, observer

    # ------------------------------------------------------------------ tables

    def names(self, name):
        """The tables of the choice `name`: "all" is every table that is not of one run. A
        hidden mystery population's schedules are left out."""
        names = [k for k in DATASETS if k != "all" and k not in PER_RUN] if name == "all" \
            else [name]
        return [k for k in names if not (k in SCHEDULES and self.model.hidden())]

    def table(self, name, run=0):
        """The table `name` as (columns, rows); `run` (from 0) for a table of one run."""
        if name in PER_RUN:
            return self._run_table(name, run)
        make = {"summary_projection": self._summary_projection,
                "summary_runs": self._summary_runs, "counts_projection": self._counts_projection,
                "counts_runs": self._counts_runs, "inputs": self._inputs,
                "lifetables": self._lifetables}.get(name)
        if make is None:
            raise ValueError(f"no table {name!r}")
        return make()

    def _summary_projection(self):
        m = self.model
        return summary_table(m.meas_det(), m.det(), m.params()["n"], hide_tfr=m.hidden())

    def _summary_runs(self):
        res, mr, cols, rows = self.res(), self.runs(), None, []
        for r in range(res["reps"]):
            cols, more = summary_table({k: v[r] for k, v in mr.items()},
                                       {k: res[k][r] for k in demog.FLOW_KEYS},
                                       res["params"]["n"], r + 1, self.model.hidden())
            rows += more
        return cols, rows

    def _counts_projection(self):
        p = self.model.params()
        return counts_table(self.model.det()["K"], p["n"], p["ages"])

    def _counts_runs(self):
        res, cols, rows = self.res(), None, []
        for r in range(res["reps"]):
            cols, more = counts_table(res["counts"][r], res["params"]["n"], res["params"]["ages"],
                                      run=r + 1)
            rows += more
        return cols, rows

    def _inputs(self):
        # one block of rows for each change of the schedules: `year` is the year from which the
        # block holds (0 alone when they do not change over the projection)
        p, pth, model = self.model.params(), self.model.path(), self.model.path_model()
        blocks = [(0, self.model.params_model(), p)] if pth is None else [
            (t * p["n"], model[t], pth[t]) for t in range(len(pth))
            if t == 0 or pth[t] is not pth[t - 1]]
        cols = ["year", "age", "mx_female_model", "mx_male_model", "mx_female", "mx_male",
                "fx_model", "fx", "out_female", "out_male", "in_female", "in_male",
                "nu_female", "nu_male", "srb"]
        rows = [[year, int(a), pm["mx"][0][i], pm["mx"][1][i], q["mx"][0][i], q["mx"][1][i],
                 pm["fx"][i], q["fx"][i], q["out"][0][i], q["out"][1][i], q["inr"][0][i],
                 q["inr"][1][i], q["nu"][0][i], q["nu"][1][i], q["srb"]]
                for year, pm, q in blocks for i, a in enumerate(p["ages"])]
        return cols, rows

    def _lifetables(self):
        # one block of rows for each change of mortality, as "inputs" (until 2026-12-09 only
        # the first step's, under a title that said "used")
        p, pth = self.model.params(), self.model.path()
        n, ages = p["n"], p["ages"]
        blocks = [(0, p)] if pth is None else [
            (t * n, pth[t]) for t in range(len(pth))
            if t == 0 or not np.array_equal(pth[t]["mx"], pth[t - 1]["mx"])]
        rows = []
        for year, q in blocks:
            c = demog.components(q)
            for s, sname in ((FEMALE, "F"), (MALE, "M")):
                lt = c["lt"][s]
                for i, a in enumerate(ages):
                    rows.append([year, sname, int(a), n if i < len(ages) - 1 else None,
                                 lt["mx"][i], lt["qx"][i], lt["ax"][i], lt["lx"][i],
                                 lt["dx"][i], lt["Lx"][i], lt["Tx"][i], lt["ex"][i]])
        return ["year", "sex", "age", "n", "mx", "qx", "ax", "lx", "dx", "Lx", "Tx", "ex"], rows

    def check_kept(self, run):
        """Raise ValueError unless the forecast kept run `run`'s people (from 0)."""
        micro = self.res()["micro"]
        if run not in micro:
            raise ValueError(f"run {run + 1}'s people were not kept: the forecast keeps the "
                             f"person records of its first {len(micro)} runs")

    def _run_table(self, name, run):
        res, ob = self.res(), self.observer
        self.check_kept(run)
        start = ob.start()
        if name == "micro":
            t = exporters.microdata_table(res["micro"][run], res["params"])
            tm = ob.times(run)["times"]
            for c in ("birth", "entry", "exit"):
                t[f"{c}_date"] = observation.iso_dates(tm[c] * observation.DAYS, start)
            return list(t), [list(row) for row in zip(*t.values())]
        if name == "events":
            d = ob.times(run)
            return observation.event_history_table(d["times"], d["micro"], d["horizon"], start)
        if name in SPEHR_TABLES:
            db, tab = SPEHR_TABLES[name]
            return spehr.table_rows(ob.spehr(run)[db][1][tab])
        d = ob.observed(run)
        if name == "obs_people":
            return observation.observed_people_table(d["times"], d["obs"], d["micro"], start)
        if name == "obs_visits":
            return observation.visits_table(d["obs"], start)
        return observation.rounds_table(d["obs"], start)

    # ------------------------------------------------------------------ what made them

    def _inputs_rows(self, suffix=""):
        """The schedules and the projection's settings as they are now: what the
        projection's tables are made from."""
        m = self.model
        p = m.params()
        return provenance.projection_rows(p.get("made_from"), m.hidden(), p["n"], m.steps(),
                                          *m.start(), suffix)

    def _run_rows(self, suffix=""):
        """The same for the forecast's runs: the settings of the last Run, kept with it."""
        res = self.res()
        p = res["params"]
        return provenance.projection_rows(p.get("made_from"), self.model.hidden(), p["n"],
                                          res["steps"], *res["start"], suffix)

    def settings(self, names, run=None, fieldwork=None):
        """The settings rows of a file of the tables `names`. `run`: the run of a one-run
        table; `fieldwork`: whether it uses the fieldwork (True) or its date only (False). If
        the inputs have changed since the last Run, the forecast's tables and the projection's
        have different settings, and both are given."""
        own = [k for k in names if k in FROM_INPUTS]
        if len(own) == len(names):
            return self._inputs_rows()
        res, rows = self.res(), self._run_rows()
        if own and self._inputs_rows() != rows:
            rows = self._run_rows(" (the forecast's tables: the inputs when it last ran)") \
                + self._inputs_rows(" (the projection's tables: the inputs now, changed since "
                                    "the forecast last ran)")
        rows += provenance.runs_rows(res["reps"], res["seed_text"], run)
        if fieldwork is not None:
            rows += provenance.observation_rows(self.observer.settings(), self.observer.start(),
                                                fieldwork)
        return rows

    # ------------------------------------------------------------------ files

    @staticmethod
    def _base(name, run):
        return f"popsims_{name}" + (f"_run{run + 1}" if name in PER_RUN else "")

    def filename(self, name, fmt, run=0):
        # CSV and text: a zip of the file (or files) and README.txt (provenance.py)
        base = self._base(name, run)
        return f"{base}_{fmt}.zip" if fmt in ("csv", "txt") else f"{base}.{fmt}"

    def file(self, name, fmt="csv", run=0):
        """The file of the table (or "all" the tables) `name` in the form `fmt`: its bytes, or
        a JSON file's text."""
        if fmt not in FORMATS:
            raise ValueError(f"no format {fmt!r}: use {', '.join(FORMATS)}")
        tables = {k: self.table(k, run) for k in self.names(name)}
        long = exporters.too_long_for_excel(tables) if fmt == "xlsx" else None
        if long is not None:       # the app's page says so before its button
            raise ValueError(f"the table {long[0]} has {long[1]:,} rows, and an Excel sheet holds "
                             f"at most {exporters.EXCEL_ROWS - 1:,} below its header: choose "
                             "csv, json or txt")
        one_run = name in PER_RUN
        rec = provenance.Record(
            "Projection and forecast: " + DATASETS[name], self.filename(name, fmt, run),
            self.settings(list(tables), run if one_run else None,
                          (name not in DATES_ONLY) if one_run else None))
        if fmt in ("xlsx", "json"):
            tables = dict(tables, **rec.tables([(k, k, t[0]) for k, t in tables.items()]))
            return exporters.to_xlsx(tables, rec.when) if fmt == "xlsx" else \
                exporters.to_json(tables)
        writer = exporters.to_csv if fmt == "csv" else exporters.to_fixed_width
        # one table: the file is named as the download; several: each as its table
        base = self._base(name, run)
        files = {(f"{base}.{fmt}" if len(tables) == 1 else f"{k}.{fmt}"): (k, t)
                 for k, t in tables.items()}
        return rec.zip({f: writer(t) for f, (_, t) in files.items()},
                       [(f, k, t[0]) for f, (k, t) in files.items()])

    def spehr_filename(self, db="observed", fmt="duckdb", run=0):
        if db == "both" or fmt == "csv":
            return f"popsims_spehr_run{run + 1}_{db}_{fmt}.zip"
        return f"popsims_spehr_run{run + 1}_{db}.{fmt}"

    def spehr_file(self, db="observed", fmt="duckdb", run=0, check=None):
        """Run `run`'s SPEHR database (`db`: "observed", "truth" or "both"), as bytes or a JSON
        file's text. `check`: the failsafe of a file past the usual limit, called between its
        steps (resources.gated_download)."""
        which = {"both": "the complete history and the HDSS record"}.get(
            db, provenance.DATABASES.get(db, db))
        rec = provenance.Record(
            f"Forecast run {run + 1} as a SPEHR database: {which}",
            self.spehr_filename(db, fmt, run),
            self.settings(["spehr"], run, fieldwork=db != "truth")
            + provenance.analysis_rows(0, "standard", fixed=True))
        if check is not None:
            check()
        dbs = {name: v for name, v in self.observer.spehr(run).items() if db in (name, "both")}
        return provenance.spehr_download(spehr, rec, dbs, fmt, "popsims",
                                         lambda tabs: study.ad(tabs, 0, "standard"), check=check)
