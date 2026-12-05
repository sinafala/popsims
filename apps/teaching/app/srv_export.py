"""The app's server: export (moved verbatim from app.py's server())."""

import exporters
import numpy as np
import observation
import spehs_spehr
from rust import demog
from shiny import render, req, ui
from spehs import spehr, study
from common import FEMALE, MALE, plural


def register(input, output, session, ctx):
    """Register the export outputs and reactives; take earlier ones from `ctx` and add
    this block's to it."""
    det = ctx.det
    hidden = ctx.hidden
    meas_det = ctx.meas_det
    meas_runs = ctx.meas_runs
    ob_settings = ctx.ob_settings
    ob_start = ctx.ob_start
    observed = ctx.observed
    params = ctx.params
    params_model = ctx.params_model
    stoch = ctx.stoch
    times_for = ctx.times_for
    # ---------------------------------------------------------------- export

    DATASETS = {
        "all": "Everything below except the one-run tables",
        "summary_ccpm": "Summary by year: deterministic CCPM",
        "summary_runs": "Summary by year: stochastic runs",
        "counts_ccpm": "Population by year, sex and age: CCPM",
        "counts_runs": "Population by year, sex and age: stochastic runs",
        "inputs": "Input schedules (model and after nudges)",
        "lifetables": "Life tables used in the projection",
        "micro": "Person records (microdata) for one run",
        "events": "Event history, complete (truth) for one run",
        "obs_people": "Observed (HDSS): registered people and observed time, one run",
        "obs_visits": "Observed (HDSS): observation dates, one run",
        "obs_rounds": "Observed (HDSS): fieldwork rounds, one run",
        "spehr_episodes": "SPEHR: observed event history (A_Observed_Episodes), one run",
        "spehr_intervals": "SPEHR: observed intervals (A_Observed_Intervals), one run",
        "spehr_truth_episodes": "SPEHR: complete event history, truth (A_Observed_Episodes), "
                                "one run",
    }
    PER_RUN = ("micro", "events", "obs_people", "obs_visits", "obs_rounds", "spehr_episodes",
               "spehr_intervals", "spehr_truth_episodes")
    # the SPEHR tables (Sam, 2026-12-05): each is (database, analysis table)
    SPEHR_TABLES = {"spehr_episodes": ("observed", "A_Observed_Episodes"),
                    "spehr_intervals": ("observed", "A_Observed_Intervals"),
                    "spehr_truth_episodes": ("truth", "A_Observed_Episodes")}
    SPEHR_FORMATS = {"duckdb": "DuckDB database", "csv": "CSV (a zip of tables)", "json": "JSON"}
    spehr_cache = {}
    FORMATS = {"csv": "CSV", "xlsx": "Excel (.xlsx)", "txt": "Fixed-width text", "json": "JSON"}

    @render.ui
    def export_panel():
        res = stoch()
        kept = sorted(res["micro"].keys())
        ds = dict(DATASETS)
        if hidden():
            ds["inputs"] += " (hidden)"
            ds["lifetables"] += " (hidden)"
        return ui.div(
            ui.layout_columns(
                ui.input_select("ex_data", "What to export", ds),
                ui.input_radio_buttons("ex_fmt", "Format", FORMATS),
                ui.input_select("ex_run", "Run (for one-run tables)",
                                {str(i): f"Run {i + 1}" for i in kept}),
                col_widths=(5, 4, 3)),
            ui.download_button("ex_dl", "Download", class_="btn-primary"),
            ui.p("Summary tables have one row per year. Population, sex ratio and dependency "
                 "ratios refer to that year; births, deaths, migrants and rates refer to the step "
                 "that starts in that year. 'Everything' gives one workbook with a sheet per "
                 "table (Excel), one JSON object, or a zip of files (CSV, text). One-run tables "
                 f"are available for the first {plural(len(kept), 'run')}. The HDSS tables use the "
                 "settings on the Observation tab.", class_="text-muted mt-3"),
            ui.hr(),
            ui.h6("The run as a SPEHR database"),
            ui.p("The same database and analyses as the SPEHS tab's: the complete history "
                 "(truth) and what the HDSS recorded (observed), for the run chosen above. The "
                 "observed event history, A_Observed_Episodes, has one row per episode: each "
                 "observed interval cut at every birth, death or move in it, with the event that "
                 "starts and the event that stops it, and the ages then. Exposure and events by "
                 "age and time follow from it. This simulator has no pregnancy, so one woman's "
                 "births can be weeks apart: use SPEHS for birth intervals.",
                 class_="text-muted"),
            ui.layout_columns(
                ui.input_radio_buttons("ex_spehr_db", "Database",
                                       {"observed": "Observed (what the HDSS recorded)",
                                        "truth": "Complete history (truth)",
                                        "both": "Both"}),
                ui.input_radio_buttons("ex_spehr_fmt", "Format", SPEHR_FORMATS),
                col_widths=(6, 6), fill=False),
            ui.download_button("ex_spehr_dl", "Download SPEHR database", class_="btn-primary"),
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
                row += [flows["netmig"][k].sum(), 100 * m["growth"][k], m["cbr"][k], m["cdr"][k],
                        m["cnmr"][k], m["tfr"][k]]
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
        if name == "summary_ccpm":
            return summary_table(md, d["K"], d, n)
        if name == "summary_runs":
            cols, rows = None, []
            for r in range(res["reps"]):
                m = {k: v[r] for k, v in mr.items()}
                fl = {k: res[k][r] for k in demog.FLOW_KEYS}
                cols, rr = summary_table(m, res["counts"][r], fl, res["params"]["n"], run=r + 1)
                rows += rr
            return cols, rows
        if name == "counts_ccpm":
            return counts_table(d["K"], n, ages)
        if name == "counts_runs":
            cols, rows = None, []
            for r in range(res["reps"]):
                cols, rr = counts_table(res["counts"][r], res["params"]["n"], res["params"]["ages"],
                                        run=r + 1)
                rows += rr
            return cols, rows
        if name == "inputs":
            pm = params_model()
            cols = ["age", "mx_female_model", "mx_male_model", "mx_female", "mx_male", "fx_model",
                    "fx", "out_female", "out_male", "in_female", "in_male", "nu_female",
                    "nu_male", "srb"]
            rows = [[int(a), pm["mx"][0][i], pm["mx"][1][i], p["mx"][0][i], p["mx"][1][i],
                     pm["fx"][i], p["fx"][i], p["out"][0][i], p["out"][1][i], p["inr"][0][i],
                     p["inr"][1][i], p["nu"][0][i], p["nu"][1][i], p["srb"]]
                    for i, a in enumerate(ages)]
            return cols, rows
        if name == "lifetables":
            c = demog.components(p)
            rows = []
            for s, sname in ((FEMALE, "F"), (MALE, "M")):
                lt = c["lt"][s]
                for i, a in enumerate(ages):
                    rows.append([sname, int(a), n if i < len(ages) - 1 else None, lt["mx"][i],
                                 lt["qx"][i], lt["ax"][i], lt["lx"][i], lt["dx"][i], lt["Lx"][i],
                                 lt["Tx"][i], lt["ex"][i]])
            return ["sex", "age", "n", "mx", "qx", "ax", "lx", "dx", "Lx", "Tx", "ex"], rows
        if name in PER_RUN:
            r = int(input.ex_run() or 0)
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
        (tables, analysis)}, with the Observation tab's fieldwork and start date."""
        d = observed(r)
        key = (stoch()["token"], r, ob_settings(), start)
        if key not in spehr_cache:
            if len(spehr_cache) > 4:
                spehr_cache.clear()
            T = observation.spehr_truth(d["times"], d["micro"], d["horizon"], start)
            Ob = observation.spehr_observed(d["times"], d["micro"], d["obs"], d["horizon"], start)
            spehr_cache[key] = {db: (tabs, spehs_spehr.analyse(tabs, 0, "standard"))
                                for db, tabs in (("truth", T), ("observed", Ob))}
        return spehr_cache[key]

    def spehr_dl_name():
        r = int(input.ex_run() or 0) + 1
        db, f = input.ex_spehr_db() or "observed", input.ex_spehr_fmt() or "duckdb"
        if db == "both" or f == "csv":
            return f"popsim_spehr_run{r}_{db}_{f}.zip"
        return f"popsim_spehr_run{r}_{db}.{f}"

    @render.download(filename=spehr_dl_name)
    def ex_spehr_dl():
        r = int(input.ex_run() or 0)
        req(r in stoch()["micro"])
        db, f = input.ex_spehr_db() or "observed", input.ex_spehr_fmt() or "duckdb"
        files = {}
        for name, (tabs, analysis) in spehr_run(r, ob_start()).items():
            if db not in (name, "both"):
                continue
            if f == "duckdb":
                files[f"popsim_{name}.duckdb"] = spehr.to_duckdb(
                    tabs, ad=study.ad(tabs, 0, "standard"))
            elif f == "json":
                files[f"popsim_{name}.json"] = spehr.to_json(dict(tabs, **analysis))
            else:
                for k, v in dict(tabs, **analysis).items():
                    files[f"{name}/{k}.csv"] = spehr.table_csv(v)
        yield next(iter(files.values())) if len(files) == 1 else spehr.zip_files(files)

    def chosen_tables():
        name = input.ex_data()
        names = [k for k in DATASETS if k != "all" and k not in PER_RUN] if name == "all" \
            else [name]
        if hidden():
            names = [k for k in names if k not in ("inputs", "lifetables")]
        req(names)
        return {k: table(k) for k in names}

    def ex_filename():
        name, fmt = input.ex_data() or "summary_ccpm", input.ex_fmt() or "csv"
        if name in PER_RUN:
            name = f"{name}_run{int(input.ex_run() or 0) + 1}"
        if name == "all" and fmt in ("csv", "txt"):
            return "popsim_all.zip"
        return f"popsim_{name}.{fmt}"

    @render.download(filename=ex_filename)
    def ex_dl():
        tables = chosen_tables()
        fmt = input.ex_fmt()
        if fmt == "xlsx":
            yield exporters.to_xlsx(tables)
        elif fmt == "json":
            yield exporters.to_json(tables)
        else:
            writer = exporters.to_csv if fmt == "csv" else exporters.to_fixed_width
            if len(tables) == 1:
                yield writer(next(iter(tables.values())))
            else:
                yield exporters.to_zip({f"{k}.{fmt}": writer(t) for k, t in tables.items()})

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
