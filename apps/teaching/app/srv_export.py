"""The app's server: the Export page: tables, databases and their downloads."""

from shiny import render, req, ui

from common import (SMALLER_FORECAST, database_refused, observation_refused, plural,
                    run_person_years)
from popsims import exporters, projection_files, provenance, resources
from popsims.projection_files import (DATASETS, FORMATS, HDSS_TABLES, PER_RUN, SCHEDULES,
                                    SPEHR_FORMATS, SPEHR_TABLES)


def register(input, output, session, ctx):
    """Register the export outputs and reactives; take earlier ones from `ctx` and add
    this block's to it."""
    cur_run, run_select = ctx.cur_run, ctx.run_select
    hidden, observer, stoch = ctx.hidden, ctx.observer, ctx.stoch
    # the tables and the files themselves (popsims/projection_files.py)
    files = projection_files.Files(ctx.model, stoch, ctx.meas_runs, observer)

    # ---------------------------------------------------------------- export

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
              if not (hidden() and k in SCHEDULES)}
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
            _, _, run = table_choice()
            long = exporters.too_long_for_excel({k: files.table(k, run)
                                                 for k in files.names(name)})
            if long is not None:
                note = ui.div(
                    ui.strong("Too many rows for Excel. "),
                    f"The table {long[0]} has {long[1]:,} rows, and an Excel sheet holds at "
                    f"most {exporters.EXCEL_ROWS - 1:,} below its header. Choose CSV, JSON or "
                    "text, which have no limit.",
                    class_="alert alert-warning mt-2", style="font-size:0.85rem")
        return note or ui.download_button("ex_dl", "Download", class_="btn-primary")

    def spehr_choice():
        return input.ex_spehr_db() or "observed", input.ex_spehr_fmt() or "duckdb", cur_run()

    def spehr_dl_name():
        return files.spehr_filename(*spehr_choice())

    def spehr_file(check=None):
        req(cur_run() in stoch()["micro"])
        return files.spehr_file(*spehr_choice(), check=check)

    @render.download_button(filename=spehr_dl_name)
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
                 observer.settings(), observer.start()))

    def table_choice():
        """(the table chosen, the format, the run), and nothing where the choice has no table
        now (a hidden mystery population's, a run that was not kept)."""
        name = input.ex_data() or "summary_projection"
        req(files.names(name))
        req(name not in PER_RUN or cur_run() in stoch()["micro"])
        return name, input.ex_fmt() or "csv", cur_run()

    def ex_filename():
        return files.filename(*table_choice())

    @render.download_button(filename=ex_filename)
    def ex_dl():
        yield files.file(*table_choice())
