"""The app's server: export (moved verbatim from app.py's server())."""

import exporters
import numpy as np
import observation
import provenance
import resources
import spehs_spehr
from rust import demog
from shiny import render, req, ui
from spehs import spehr, study
from common import (FEMALE, MALE, SMALLER_FORECAST, database_refused, num,
                    observation_refused, plural, run_person_years)


def register(input, output, session, ctx):
    """Register the export outputs and reactives; take earlier ones from `ctx` and add
    this block's to it."""
    det = ctx.det
    hidden = ctx.hidden
    meas_det = ctx.meas_det
    meas_runs = ctx.meas_runs
    cur_run = ctx.cur_run
    run_select = ctx.run_select
    ob_settings = ctx.ob_settings
    ob_start = ctx.ob_start
    observed = ctx.observed
    params = ctx.params
    params_model = ctx.params_model
    steps = ctx.steps
    stoch = ctx.stoch
    times_for = ctx.times_for
    # ---------------------------------------------------------------- export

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
    # the tables made from the inputs as they are now, not from the stochastic runs
    FROM_INPUTS = ("summary_projection", "counts_projection", "inputs", "lifetables")
    # the one-run tables that use the calendar date of year 0 only, not the fieldwork
    DATES_ONLY = ("micro", "events", "spehr_truth_episodes")
    # the tables made from the run's observation by the HDSS (the Observation tab's)
    HDSS_TABLES = ("obs_people", "obs_visits", "obs_rounds")
    # the SPEHR tables (Sam, 2026-12-05): each is (database, analysis table)
    SPEHR_TABLES = {"spehr_episodes": ("observed", "A_Observed_Episodes"),
                    "spehr_intervals": ("observed", "A_Observed_Intervals"),
                    "spehr_truth_episodes": ("truth", "A_Observed_Episodes")}
    SPEHR_FORMATS = {"duckdb": "DuckDB database", "csv": "CSV (a zip of tables)", "json": "JSON"}
    spehr_cache = {}
    FORMATS = {"csv": "CSV", "xlsx": "Excel (.xlsx)", "txt": "Fixed-width text", "json": "JSON"}

    @render.ui
    def export_panel():
        """Two cards (the UI audit, PF-11, 2026-12-09): the tables, their choices grouped, and
        the forecast run that the one-run tables and the database take, chosen once with the
        database beside it. Until then 15 choices in one list, a run box shown for all of
        them, and 12 lines on the database above its buttons; what the files hold is folded."""
        res = stoch()
        kept = sorted(res["micro"].keys())
        ds = {k: v for k, v in DATASETS.items()
              # a mystery population's schedules and life tables: not offered
              if not (hidden() and k in ("inputs", "lifetables"))}
        choices = {"The projection and the forecast": {k: v for k, v in ds.items()
                                                       if k not in PER_RUN},
                   "One forecast run (the run chosen on the right)": {
                       k: v.removesuffix(", one run") for k, v in ds.items() if k in PER_RUN}}
        tables = ui.card(
            ui.card_header("Tables"),
            ui.input_select("ex_data", "What to export", choices, width="100%"),
            ui.input_radio_buttons("ex_fmt", "Format", FORMATS, inline=True),
            # the button, or a note when the run is too large for the table chosen (common.py)
            ui.output_ui("ex_dl_ui"),
            ui.p("Summary tables have one row per step. 'Every table' gives one workbook with "
                 "a sheet per table (Excel), one JSON object, or a zip of files (CSV, text).",
                 class_="text-muted small mb-0"))
        run = ui.card(
            ui.card_header("One forecast run"),
            run_select("ex_run", "Forecast run"),
            ui.p(f"The run of the one-run tables and of the database below: one of the first "
                 f"{plural(len(kept), 'run')}, and the run the Observation page watches (the "
                 "two pages share it). Its HDSS tables use Observation's settings.",
                 class_="text-muted small"),
            ui.h6("The run as a SPEHR database", class_="mt-2"),
            ui.layout_columns(
                ui.input_radio_buttons("ex_spehr_db", "Database",
                                       {"observed": "HDSS record",
                                        "truth": "Complete history",
                                        "both": "Both"}),
                ui.input_radio_buttons("ex_spehr_fmt", "Format", SPEHR_FORMATS),
                col_widths=(6, 6), fill=False),
            # the button, or a note when the run is too large for a database (common.py)
            ui.output_ui("ex_spehr_dl_ui"),
            ui.p("The same database and analyses as SPEHS › One run's. Link the two databases "
                 "by Person_Key, never by Person_ID.", class_="text-muted small mb-0"))
        return ui.div(
            ui.layout_columns(tables, run, col_widths={"sm": (12, 12), "lg": (6, 6)}),
            ui.tags.details(
                ui.tags.summary("What the downloads hold"),
                ui.p("Population, sex ratio and dependency ratios refer to the year; births, "
                     "deaths, migrants and rates to the step that starts in that year."),
                ui.p(ui.strong("Every download says what made it and what its columns mean: "),
                     "the app's version, the date, the seed and the settings, and the data "
                     "dictionary (Guide › Data dictionaries). CSV and text come as a zip, the "
                     f"data file beside a {provenance.README}; an Excel workbook, a JSON file "
                     f"and a DuckDB database hold them as the tables {provenance.SETTINGS_TABLE} "
                     f"and {provenance.DICTIONARY_TABLE}. The forecast's tables record the "
                     "settings the forecast last ran with, which can differ from those on "
                     "screen."),
                ui.p("The database's event history, A_Observed_Episodes, has one row per "
                     "episode: each observed interval cut at every birth, death or move in it, "
                     "with the event that starts and the event that stops it, and the ages "
                     "then. Exposure and events by age and time follow from it. The forecast "
                     "has no pregnancy, so one woman's births can be weeks apart: use SPEHS for "
                     "birth intervals."),
                class_="text-muted small mt-2"),
            class_="p-2")

    def summary_table(m, K, flows, n, run=None):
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
                        m["cnmr"][k], None if hidden() else m["tfr"][k]]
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

    def table(name):
        p, d, md = params(), det(), meas_det()
        res, mr = stoch(), meas_runs()
        n, ages = p["n"], p["ages"]
        if name == "summary_projection":
            return summary_table(md, d["K"], d, n)
        if name == "summary_runs":
            cols, rows = None, []
            for r in range(res["reps"]):
                m = {k: v[r] for k, v in mr.items()}
                fl = {k: res[k][r] for k in demog.FLOW_KEYS}
                cols, rr = summary_table(m, res["counts"][r], fl, res["params"]["n"], run=r + 1)
                rows += rr
            return cols, rows
        if name == "counts_projection":
            return counts_table(d["K"], n, ages)
        if name == "counts_runs":
            cols, rows = None, []
            for r in range(res["reps"]):
                cols, rr = counts_table(res["counts"][r], res["params"]["n"], res["params"]["ages"],
                                        run=r + 1)
                rows += rr
            return cols, rows
        if name == "inputs":
            # one block of rows for each change of the schedules: `year` is the year from
            # which the block holds (0 alone when they do not change over the projection)
            pth, pthm = ctx.path(), ctx.path_model()
            blocks = [(0, params_model(), p)] if pth is None else [
                (t * n, pthm[t], pth[t]) for t in range(len(pth))
                if t == 0 or pth[t] is not pth[t - 1]]
            cols = ["year", "age", "mx_female_model", "mx_male_model", "mx_female", "mx_male",
                    "fx_model", "fx", "out_female", "out_male", "in_female", "in_male",
                    "nu_female", "nu_male", "srb"]
            rows = [[year, int(a), pm["mx"][0][i], pm["mx"][1][i], q["mx"][0][i], q["mx"][1][i],
                     pm["fx"][i], q["fx"][i], q["out"][0][i], q["out"][1][i], q["inr"][0][i],
                     q["inr"][1][i], q["nu"][0][i], q["nu"][1][i], q["srb"]]
                    for year, pm, q in blocks for i, a in enumerate(ages)]
            return cols, rows
        if name == "lifetables":
            # one block of rows for each change of mortality, as "inputs" (until 2026-12-09
            # only the first step's, under a title that said "used")
            pth = ctx.path()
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
            return ["year", "sex", "age", "n", "mx", "qx", "ax", "lx", "dx", "Lx", "Tx",
                    "ex"], rows
        if name in PER_RUN:
            r = cur_run()
            req(r in res["micro"])
            start = ob_start()
            if name == "micro":
                t = exporters.microdata_table(res["micro"][r], res["params"])
                tm = times_for(r)["times"]
                D = observation.DAYS
                t["birth_date"] = observation.iso_dates(tm["birth"] * D, start)
                t["entry_date"] = observation.iso_dates(tm["entry"] * D, start)
                t["exit_date"] = observation.iso_dates(tm["exit"] * D, start)
                cols = list(t.keys())
                return cols, [list(row) for row in zip(*[t[c] for c in cols])]
            if name == "events":
                d = times_for(r)
                return observation.event_history_table(d["times"], d["micro"], d["horizon"],
                                                       start)
            if name in SPEHR_TABLES:
                db, tab = SPEHR_TABLES[name]
                return spehr.table_rows(spehr_run(r, start)[db][1][tab])
            d = observed(r)
            if name == "obs_people":
                return observation.observed_people_table(d["times"], d["obs"], d["micro"], start)
            if name == "obs_visits":
                return observation.visits_table(d["obs"], start)
            return observation.rounds_table(d["obs"], start)
        raise ValueError(name)

    def spehr_run(r, start):
        """Run r's SPEHR databases and their analyses: {"truth": (tables, analysis), "observed":
        (tables, analysis)}, with the Observation page's fieldwork and start date."""
        d = observed(r)
        key = (stoch()["token"], r, ob_settings(), start)
        if key not in spehr_cache:
            if len(spehr_cache) > 4:
                spehr_cache.clear()
            with resources.busy("Building the SPEHR databases", f"forecast run {r + 1}",
                                show=(run_person_years(stoch(), r) or 0)
                                >= resources.BUSY_SPEHR_PY):
                T = observation.spehr_truth(d["times"], d["micro"], d["horizon"], start)
                Ob = observation.spehr_observed(d["times"], d["micro"], d["obs"], d["horizon"],
                                                start)
                spehr_cache[key] = {db: (tabs, spehs_spehr.analyse(tabs, 0, "standard"))
                                    for db, tabs in (("truth", T), ("observed", Ob))}
        return spehr_cache[key]

    # ---------------------------------------------------------------- what made a download

    def inputs_rows(suffix=""):
        """The schedules and the projection's settings as they are now: what the
        deterministic CCPM's tables are made from."""
        p = params()
        return provenance.projection_rows(p.get("made_from"), hidden(), p["n"], steps(),
                                          num(input, "n0"), input.init(), suffix)

    def run_rows(suffix=""):
        """The same for the stochastic runs: the settings of the last Run, kept with it."""
        res = stoch()
        p = res["params"]
        n0, init = res["start"]
        return provenance.projection_rows(p.get("made_from"), hidden(), p["n"], res["steps"],
                                          n0, init, suffix)

    def export_settings(names, run=None, fieldwork=None):
        """The settings rows of a download of the tables `names`. `run`: the run of a one-run
        table; `fieldwork`: whether it uses the Observation page's fieldwork (True) or its
        date only (False). If the inputs have changed since the last Run, the stochastic
        tables and the CCPM's have different settings, and both are given."""
        own = [k for k in names if k in FROM_INPUTS]
        if len(own) == len(names):
            return inputs_rows()
        res = stoch()
        rows = run_rows()
        if own and inputs_rows() != rows:
            rows = run_rows(" (the forecast's tables: the inputs when it last ran)") \
                + inputs_rows(" (the projection's tables: the inputs now, changed since the "
                              "forecast last ran)")
        rows += provenance.runs_rows(res["reps"], res["seed"], run)
        if fieldwork is not None:
            rows += provenance.observation_rows(ob_settings(), ob_start(), fieldwork)
        return rows

    @render.ui
    def ex_spehr_dl_ui():
        person_years = run_person_years(stoch(), cur_run())
        note = None if person_years is None else database_refused(person_years, SMALLER_FORECAST)
        if note is not None:
            return ui.TagList(note, big_spehr())
        return ui.download_button("ex_spehr_dl", "Download SPEHR database", class_="btn-primary")

    @render.ui
    def ex_dl_ui():
        """The Download button; for a one-run table that is read from the run's SPEHR database,
        or made from its observation, a note in its place when the run is too large for that
        here."""
        name = input.ex_data()
        person_years = run_person_years(stoch(), cur_run())
        note = None
        if person_years is not None and name in SPEHR_TABLES:
            note = database_refused(person_years, SMALLER_FORECAST, table=True)
        elif name in HDSS_TABLES:
            note = observation_refused(person_years)
        if note is None and input.ex_fmt() == "xlsx":
            long = exporters.too_long_for_excel(chosen_tables())
            if long is not None:
                note = ui.div(
                    ui.strong("Too many rows for Excel. "),
                    f"The table {long[0]} has {long[1]:,} rows, and an Excel sheet holds at "
                    f"most {exporters.EXCEL_ROWS - 1:,} below its header. Choose CSV, JSON or "
                    "text, which have no limit.",
                    class_="alert alert-warning mt-2", style="font-size:0.85rem")
        return note or ui.download_button("ex_dl", "Download", class_="btn-primary")

    def spehr_dl_name():
        r = cur_run() + 1
        db, f = input.ex_spehr_db() or "observed", input.ex_spehr_fmt() or "duckdb"
        if db == "both" or f == "csv":
            return f"popsims_spehr_run{r}_{db}_{f}.zip"
        return f"popsims_spehr_run{r}_{db}.{f}"

    def spehr_file(check=None):
        """The SPEHR database download of the run shown, as bytes. `check`: the failsafe of a
        download past the usual limit, called between its steps (resources.gated_download)."""
        r = cur_run()
        req(r in stoch()["micro"])
        db, f = input.ex_spehr_db() or "observed", input.ex_spehr_fmt() or "duckdb"
        which = {"both": "the complete history and the HDSS record"}.get(
            db, provenance.DATABASES.get(db, db))
        rec = provenance.Record(
            f"Forecast run {r + 1} as a SPEHR database: {which}", spehr_dl_name(),
            export_settings(["spehr"], r, fieldwork=db != "truth")
            + provenance.analysis_rows(0, "standard", fixed=True))
        if check is not None:
            check()
        dbs = {name: v for name, v in spehr_run(r, ob_start()).items() if db in (name, "both")}
        return provenance.spehr_download(spehr, rec, dbs, f, "popsims",
                                         lambda tabs: study.ad(tabs, 0, "standard"), check=check)

    @render.download(filename=spehr_dl_name)
    def ex_spehr_dl():
        yield spehr_file()

    # Past the usual limit, the database is offered after two warnings, if the computer
    # appears able to build it, and never in a limited deployment (Sam, 2026-12-10). Here the
    # SPEHR tables are built for the download, so the whole of common.database_gb is needed.
    big_spehr = resources.gated_download(
        input, "ex_spehr_big", "the SPEHR database",
        lambda: resources.database_need(
            run_person_years(stoch(), cur_run()) or 0.0,
            both=(input.ex_spehr_db() or "observed") == "both",
            fmt=input.ex_spehr_fmt() or "duckdb", built=False),
        spehr_file, spehr_dl_name,
        lambda: (stoch()["token"], cur_run(), input.ex_spehr_db(), input.ex_spehr_fmt(),
                 ob_settings(), ob_start()))

    def chosen_tables():
        name = input.ex_data()
        names = [k for k in DATASETS if k != "all" and k not in PER_RUN] if name == "all" \
            else [name]
        if hidden():
            names = [k for k in names if k not in ("inputs", "lifetables")]
        req(names)
        return {k: table(k) for k in names}

    def ex_base():
        """The download's name without its ending: popsims_<table>, with the run of a one-run
        table."""
        name = input.ex_data() or "summary_projection"
        if name in PER_RUN:
            name = f"{name}_run{cur_run() + 1}"
        return f"popsims_{name}"

    def ex_filename():
        # CSV and text: a zip of the file (or files) and README.txt (provenance.py)
        fmt = input.ex_fmt() or "csv"
        return f"{ex_base()}_{fmt}.zip" if fmt in ("csv", "txt") else f"{ex_base()}.{fmt}"

    @render.download(filename=ex_filename)
    def ex_dl():
        tables = chosen_tables()
        fmt = input.ex_fmt()
        name = input.ex_data()
        one_run = name in PER_RUN
        rec = provenance.Record(
            "Projection and forecast: " + DATASETS[name], ex_filename(),
            export_settings(list(tables), cur_run() if one_run else None,
                            (name not in DATES_ONLY) if one_run else None))
        if fmt in ("xlsx", "json"):
            tables = dict(tables, **rec.tables([(k, k, t[0]) for k, t in tables.items()]))
            yield exporters.to_xlsx(tables, rec.when) if fmt == "xlsx" else \
                exporters.to_json(tables)
            return
        writer = exporters.to_csv if fmt == "csv" else exporters.to_fixed_width
        # one table: the file is named as the download; several: each as its table
        files = {(f"{ex_base()}.{fmt}" if len(tables) == 1 else f"{k}.{fmt}"): (k, t)
                 for k, t in tables.items()}
        yield rec.zip({f: writer(t) for f, (_, t) in files.items()},
                      [(f, k, t[0]) for f, (k, t) in files.items()])

    ctx.DATASETS = DATASETS
    ctx.FORMATS = FORMATS
    ctx.PER_RUN = PER_RUN
    ctx.chosen_tables = chosen_tables
    ctx.counts_table = counts_table
    ctx.ex_dl = ex_dl
    ctx.ex_filename = ex_filename
    ctx.export_panel = export_panel
    ctx.summary_table = summary_table
    ctx.table = table
