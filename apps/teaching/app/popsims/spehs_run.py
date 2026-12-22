"""One SPEHS run without the page: from its inputs to the run, the HDSS's record of it, the
SPEHR databases, their analyses and the files (SPEHS › One run; the API, api.py).

As in projection.py, inputs come through one function, `v(id)`, and `cache` keeps results."""

import functools

import numpy as np

from popsims import (provenance, resources, scenarios, seeds, spehs_hdss, spehs_rust,
                     spehs_schedules, spehs_spehr, yearly)
from popsims.base import clamp
from spehs import hdss, spehr, study

# the model the app runs: the latest (Sam, 2026-12-04: no choice of version in the app)
MODEL = "v0.3"
# the tables of Export's "One table", from either database: every analysis the views draw, and
# Overview's year-by-year table
YEARLY = "year_by_year"
TABLE_GROUPS = {
    "By year": {YEARLY: "Year by year: Overview's table"},
    "Lives": {"episodes": "Each life cut at every event (A_Observed_Episodes)",
              "histories": "Every event of each person (A_Observed_Event_Histories)",
              "intervals": "Observed intervals (A_Observed_Intervals)"},
    "Rates by period, sex and age": {
        "rates": "Fertility and mortality (A_Time_Sex_Age_Rates)",
        "event_rates": "Every kind of event (A_Time_Sex_Age_Event_Rates)",
        "hiv_prevalence": "HIV prevalence (A_HIV_Prevalence)",
        "hiv_incidence": "HIV incidence (A_HIV_Incidence)"},
    "Counts by period": {
        "population": "Population by sex and age (A_Time_Sex_Age_Population)",
        "marital": "Marital status by sex and age (A_Time_Sex_Age_Marital_Status)",
        "households": "Household sizes (A_Time_Household_Sizes)",
        "mothers": "Children and their mothers (A_Time_Age_Mothers)",
        "sources": "HIV infections by source (A_Time_Sex_Age_Infection_Sources)"},
    "Relations between people": {
        "relations": "Relations at each event (A_Relations)",
        "kin": "Ancestors (A_Kin)",
        "partners": "Partners (A_Partners)",
        "networks": "Partner networks (A_Partner_Networks)"}}
TABLES = {k: v for group in TABLE_GROUPS.values() for k, v in group.items()}
TABLE_FORMATS = ("csv", "json")
DB_FORMATS = ("duckdb", "json", "csv", "graphml")


class Inputs:
    """What a run and its fieldwork are set to. `v(id)`: an input's value; `take()`: the
    schedules (spehs_schedules.Schedules.take)."""

    def __init__(self, v, take):
        self.v, self.take = v, take

    def years(self):
        return clamp("ps_years", self.v("ps_years"))

    def scale(self):
        return int(self.v("ps_scale") or 1)

    def seed(self):
        return seeds.text(self.v("ps_seed"))

    def outside(self):
        """Infection from outside, per 10,000 a month (the slider's unit)."""
        x = self.v("ps_outside")
        return scenarios.DEFAULTS["outside"] if x is None else float(x)

    def start_date(self):
        return str(self.v("ps_start") or "2025-01-01")

    def run_settings(self):
        """Everything the simulation depends on, as it is set now (to say when the results are
        out of date). The HDSS's settings are not here: they apply at once."""
        return (self.years(), seeds.number(self.seed()), self.scale(),
                float(self.v("ps_seedprev") or 0), self.outside(),
                *spehs_schedules.fingerprint(self.take()))

    def simulate(self, on_year=None):
        """The run (spehs_rust.simulate), with `ran_with` (`run_settings`), `seed_text` and
        `app_params`, the schedules it was given with their record. `on_year`: called after each
        year; a true answer stops the run (spehs_rust.Stopped)."""
        p = self.take()
        # by single years of age, so that infant mortality is not averaged over ages 0-4, nor a
        # migration peak over its 5-year group; None: the Gwembe table, no migration
        background, migration = spehs_schedules.engine(p)
        # infection from outside is a parameter of the model: the tables with the slider's
        # value, as a scenario's are made (the model's own tables at its own value)
        tables = None if self.outside() == scenarios.DEFAULTS["outside"] else \
            scenarios.params_dir({"outside": self.outside()}, MODEL)
        ran_with, seed = self.run_settings(), self.seed()
        pop = spehs_rust.simulate(model=MODEL, years=self.years(),
                                  burnin=0,     # the start is the model's steady state
                                  seed=seeds.number(seed), scale=self.scale(),
                                  seed_prevalence=float(self.v("ps_seedprev") or 0) / 100,
                                  random_incidence=True, params_dir=tables,
                                  background=background, migration=migration, on_year=on_year)
        pop.ran_with, pop.seed_text, pop.app_params = ran_with, seed, p
        return pop

    def fieldwork(self):
        """The fieldwork as it is set now: what the HDSS uses, and what the files record."""
        v = self.v
        lo, hi = v("ps_found") or (90, 98)
        k = clamp("ps_sero", v("ps_sero"))
        return study.Fieldwork(
            rounds_per_year=clamp("ps_rpy", v("ps_rpy")),
            round_months=float(v("ps_months") or 3.0), found=(lo / 100.0, hi / 100.0),
            start_date=self.start_date(),
            sero=hdss.Serosurvey(every=max(k, 1), enabled=k > 0,
                                 consent=float(v("ps_consent") or 80) / 100.0),
            va=hdss.VerbalAutopsy(completion=float(v("ps_va") or 0) / 100.0,
                                  sensitivity=float(v("ps_va_sens") or 80) / 100.0,
                                  specificity=float(v("ps_va_spec") or 90) / 100.0,
                                  enabled=float(v("ps_va") or 0) > 0))

    def periods_and_ages(self):
        """The periods (0: the whole record; 5 or 1 years) and age groups of the analyses."""
        return int(self.v("ps_period") or 0), self.v("ps_ages") or "standard"


def person_years(pop):
    """Resident person-years of the record (from the yearly counts)."""
    r = np.array([s["residents"] for s in pop.series], float)
    return float(((r[:-1] + r[1:]) / 2).sum()) if len(r) > 1 else float(r.sum())


class Results:
    """What follows from a run: the HDSS's record of it, the two SPEHR databases ("truth", the
    complete history, and "observed", the record), their analyses, tables and files. `pop()`:
    the run; `inputs`: `Inputs`, whose fieldwork, periods and age groups apply as they are now."""

    KEPT = ("ob", "databases", "truth", "observed", "by_year")

    def __init__(self, pop, inputs, cache=functools.cache):
        self.pop, self.inputs = pop, inputs
        for name in self.KEPT:
            setattr(self, name, cache(getattr(self, name)))

    def _busy(self, message, detail=None):
        """A progress window for the computing after a large run (resources.py, measured)."""
        return resources.busy(message, detail,
                              show=person_years(self.pop()) >= resources.BUSY_PY)

    def ob(self):
        """The HDSS's record, on the fieldwork's own random stream, from the run's own seed."""
        pop, fw = self.pop(), self.inputs.fieldwork()
        with self._busy("Observing the run with the HDSS"):
            ob = spehs_hdss.observe(pop, fw.rounds_per_year, fw.round_months, tuple(fw.found),
                                    fw.sero, fw.va, seed=spehs_hdss.stream_seed(int(pop.seed)))
        ob["start_date"] = fw.start_date
        return ob

    def databases(self):
        """The SPEHR tables, one record of the run for both databases."""
        pop, o, start = self.pop(), self.ob(), self.inputs.start_date()
        with self._busy("Building the SPEHR databases", "the complete history and the HDSS "
                        "record"):
            rec = spehs_spehr.record(pop)
            return {"truth": spehs_spehr.build_truth(pop, start, rec=rec)[0],
                    "observed": spehs_spehr.build_observed(pop, o, start, rec=rec)[0]}

    # the SPEHR analyses in Rust (Sam, 2026-12-03); the SQL equivalents (spehs/spehr_sql.py)
    # are kept equal by tests/test_spehr_analysis.py and write the DuckDB export's views

    def truth(self):
        """The complete history's analyses."""
        d = self.databases()
        with self._busy("Computing the results", "from the complete history"):
            return spehs_spehr.analyse(d["truth"], *self.inputs.periods_and_ages())

    def observed(self):
        """The record's analyses."""
        d = self.databases()
        with self._busy("Computing the results", "from the HDSS record"):
            return spehs_spehr.analyse(d["observed"], *self.inputs.periods_and_ages())

    def by_year(self):
        """Both databases' analyses with 1-year periods (the others when those are chosen: the
        age groups do not change the sums)."""
        if self.inputs.periods_and_ages()[0] == 1:
            return {"truth": self.truth(), "observed": self.observed()}
        return {name: spehs_spehr.analyse(T, 1, "standard")
                for name, T in self.databases().items()}

    def year_table(self, db="truth"):
        """The year-by-year table of a database, and its columns (yearly.py)."""
        if db == "truth":
            return yearly.history(self.pop(), self.by_year()["truth"]), yearly.HISTORY
        return yearly.recorded(self.by_year()["observed"]), yearly.RECORDED

    # ------------------------------------------------------------------ files

    def _record(self, title, filename, observed=True, yearly_periods=False):
        """What made a file of this run (provenance.py): the run's own settings, the fieldwork
        (its date only, for a file of the complete history alone) and the analyses' periods
        and age groups."""
        rows = provenance.spehs_rows(self.pop()) + \
            provenance.fieldwork_rows(self.inputs.fieldwork(), observed)
        rows += provenance.analysis_rows(1, "standard", fixed=True) if yearly_periods else \
            provenance.analysis_rows(*self.inputs.periods_and_ages())
        return provenance.Record("SPEHS: " + title, filename, rows)

    def _chosen(self, db):
        """{database: (its tables, what gives its analyses)}, the record first."""
        return {name: (self.databases()[name], analysis)
                for name, analysis in (("observed", self.observed), ("truth", self.truth))
                if db in (name, "both")}

    @staticmethod
    def _which(db):
        return {"both": "the complete history and the HDSS record"}.get(
            db, provenance.DATABASES.get(db, db))

    @staticmethod
    def filename(db="observed", fmt="duckdb"):
        # one DuckDB or JSON file holds its settings and dictionary as tables; anything else is
        # a zip with README.txt (provenance.py)
        return f"popsims_spehs_{db}_{fmt}.zip" if db == "both" or fmt in ("csv", "graphml") \
            else f"popsims_spehs_{db}.{fmt}"

    def file(self, db="observed", fmt="duckdb", check=None):
        """The SPEHR database (`db`: "observed", "truth" or "both"; `fmt`: one of DB_FORMATS,
        "graphml" being the network), as bytes or a JSON file's text. `check`: as
        projection_files.Files.spehr_file."""
        rec = self._record(("the network of " if fmt == "graphml" else "the SPEHR database, ")
                           + self._which(db), self.filename(db, fmt), observed=db != "truth")
        return provenance.spehr_download(
            spehr, rec, self._chosen(db), fmt, "popsims_spehs",
            lambda tabs: study.ad(tabs, *self.inputs.periods_and_ages()), check=check)

    @staticmethod
    def table_filename(table="episodes", db="observed", fmt="csv"):
        # a zip: the table (from each database chosen) and README.txt
        return f"popsims_spehs_{table}_{fmt}.zip" if db == "both" else \
            f"popsims_spehs_{db}_{table}_{fmt}.zip"

    def table_file(self, table="episodes", db="observed", fmt="csv"):
        """One of TABLES from the database `db` (or "both"), CSV or JSON, in a zip."""
        rec = self._record(f"{TABLES[table]}, {self._which(db)}",
                           self.table_filename(table, db, fmt), observed=db != "truth",
                           yearly_periods=table == YEARLY)
        files, described, lines = {}, [], {}
        for name, (_tabs, analysis) in self._chosen(db).items():
            fname = f"popsims_spehs_{name}_{table}.{fmt}"
            if table == YEARLY:
                tab, cols = self.year_table(name)
                files[fname] = yearly.csv(tab, cols) if fmt == "csv" else yearly.json(tab, cols)
                key, about = f"yearly_{name}", "year by year"
                described.append((fname, key, [h for _, h, _ in cols]))
            else:
                key = about = study.KEY_TABLES[table]
                tab = analysis()[key]
                files[fname] = spehr.table_csv(tab) if fmt == "csv" else spehr.table_json(tab)
                described.append((fname, key, list(tab)))
            lines[fname] = f"{about}, {provenance.DATABASES[name]}" + \
                ("" if fmt == "csv" else ": a JSON array of rows")
        return rec.zip(files, described, lines=lines)
