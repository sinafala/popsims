"""SPEHS › One run: the full SPEHS model (households, marriage and affairs, coital acts and
fecundability, HIV) observed by a simulated HDSS with a serosurvey and verbal autopsy, with
SPEHR output.

The computation is Rust (docs/design/spehs-tab-rust.md): the engine with its households and
migration add-on (spehs_rust, through spehs_rs.spehs), the household HDSS (spehs_hdss) and the
SPEHR tables and their analyses (spehs_spehr). The SQL equivalents of the analyses
(spehs.spehr_sql, kept equal by test) write the DuckDB download. The Python spehs package
(vendored in app/spehs/) gives this page its constants, settings classes, writers and the SQL."""

import time

import duckdb  # noqa: F401  (imported here so Shinylive loads its browser wheel)
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.lines import Line2D
from shiny import reactive, render, ui
from shiny.types import SilentException

import fertility_view
import networks
import nuptiality_view
import spehs_inputs
import structure_view
from common import (COL_DET, COL_F, COL_M, COL_STO, FEMALE, GREY, MALE, PS, PS_SCALE_MAX,
                    calendar_axis, constrained, database_refused, decimal_year, fmt, goto, grid,
                    guarded, html_table, legend_cols, lexis_figure, lexis_layout, link, narrow,
                    num, number, seed_box, thousands)
from popsims import provenance, resources, spehs_run, spehs_rust, spehs_spehr, yearly
from popsims.spehs_run import TABLE_GROUPS, YEARLY, person_years
from scenarios_tab import lever_slider
from spehs import population as S
from spehs import spehr

# legends inside the axes: a light frame without a border, so lines do not run through the text
LEGEND = dict(framealpha=0.85, edgecolor="none")
# the sources of infection (spec 4.17) in the order drawn, and their colours
# off the sexes' orange and blue (the UI audit's decision 3, 2026-12-09: the affair partner had
# exactly the women's colour)
# Outside is a light grey: the darker #6b7280 was within ΔE 4.9 of the spouse's teal for
# deuteranopes (the dataviz validator, 2026-12-09). Every pair of the five now passes its
# separation checks (ΔE ≥ 8.4 in colour blindness, ≥ 15 in normal vision); the greys are neutral
SOURCES = (("spouse", "Spouse", "#0d9488"), ("affair partner", "Affair partner", "#a16207"),
           ("mother", "Mother (at birth)", "#7c3aed"), ("outside", "Outside", "#9ca3af"),
           ("other", "Other", "#d1d5db"))

COL_TRUE = "#9ca3af"
COL_HIV = "#7c3aed"


def fertility_title(label, truth, observed):
    """The title of the Rates view's fertility panel. It names no input TFR: SPEHS has none,
    and reads nothing of Projection & forecast (until 2026-12-09 the panel drew that
    section's fertility for comparison, and this title gave its TFR)."""
    return (f"Fertility rates, {label}. TFR: complete history {truth:.2f}, "
            f"recorded {observed:.2f}")


#: One run's sidebar groups, titled by when their settings take effect
GROUPS = ("This run (press Run SPEHS)", "The HDSS's fieldwork (re-observes this run at once)",
          "Rates: periods and age groups (at once)")


def after_run(*tags):
    """A view's controls, shown once there is a run (the UI audit, SP-20: before one, the views
    showed controls that did nothing)."""
    return ui.panel_conditional("input.ps_run > 0", *tags)


def page(head=None):
    # the run: these settings wait for Run SPEHS
    run = (
        ui.input_slider("ps_scale", "Starting population (copies of the 2,524 people of the "
                        "SPEHS Gwembe base population)", 1, PS_SCALE_MAX, 1, step=1),
        number("ps_years", "Years recorded"),
        seed_box("ps_seed", "Random seed (a number or any text)"),
        # the run's HIV: the same two settings, in the same form and units, as a scenario's
        # levers on SPEHS › Scenarios (until 2026-12-08 infection from outside was a tick box
        # here, "0.00015 a month", and a slider there, "per 10,000 a month")
        lever_slider("ps_seedprev", "start"),
        lever_slider("ps_outside", "outside"),
        # what the run takes from SPEHS's inputs page, which decides for One run and Scenarios
        # alike (spehs_inputs.py; until 2026-12-09 a radio and a tick box here chose)
        *spehs_inputs.sidebar_block("ps"))
    # the HDSS: observes the run again at once
    hdss = (
        number("ps_rpy", "Rounds per year"),
        ui.input_slider("ps_months", "Fieldwork per round (months)", 0.5, 12.0, 3.0, step=0.5),
        ui.input_slider("ps_found", "Chance a household is found in a round (a range)", 50,
                        100, (90, 98), step=1, post="%"),
        ui.input_date("ps_start", "Calendar date of year 0", value="2025-01-01"),
        number("ps_sero", "Serosurvey every … rounds (0 = none)"),
        # a setting that does nothing is not shown: consent without a serosurvey, the verbal
        # autopsy's sensitivity and specificity when none is done
        ui.panel_conditional(
            "input.ps_sero > 0",
            ui.input_slider("ps_consent", "Consent to an HIV test", 50, 100, 80, step=1,
                            post="%")),
        ui.input_slider("ps_va", "Verbal autopsy done", 0, 100, 90, step=5, post="%"),
        ui.panel_conditional(
            "input.ps_va > 0",
            ui.input_slider("ps_va_sens", "VA sensitivity for AIDS", 50, 100, 80, step=1,
                            post="%"),
            ui.input_slider("ps_va_spec", "VA specificity for AIDS", 50, 100, 90, step=1,
                            post="%")))
    # the rates: counted again at once. Plain names: the SPEHR tables they set
    # (AD_Time_Intervals, AD_Age_Groups) are in the Guide (the UI audit, SP-6)
    rates = (
        ui.input_radio_buttons("ps_period", "Periods",
                               {"0": "Whole HDSS", "5": "5 years", "1": "1 year"}),
        ui.input_radio_buttons("ps_ages", "Age groups",
                               {"standard": "0, 1–4, 5–9, …", "five": "5-year",
                                "single": "Single years"}),
        ui.output_ui("ps_period_ui"))
    # the settings in a sidebar: open beside the results on a desktop, folded away on a phone
    # (where they would otherwise come before every result). Three groups, titled by when they
    # take effect (the UI audit's decision 2, 2026-12-09): the run's settings wait for Run; the
    # fieldwork and the rates' grouping observe and count the same run again at once (the same
    # population seen again is a teaching point). Until then one column 2,961 px tall, with
    # nothing to say which settings needed Run. (A note on fertility and the start stood at its
    # foot; Help's Limits says it: SP-13.)
    controls = ui.sidebar(
        ui.input_action_button("ps_run", "Run SPEHS", class_="btn-primary"),
        ui.output_ui("ps_status"),
        ui.accordion(*(ui.accordion_panel(title, *group, value=key)
                       for title, group, key in zip(GROUPS, (run, hdss, rates),
                                                    ("run", "hdss", "rates"))),
                     open="run", multiple=True, class_="ps-groups"),
        title="One run", id="ps_sidebar", width=340, open="desktop")
    tabs = ui.navset_card_tab(
        ui.nav_panel(
            "Overview",
            ui.div(ui.output_plot("ps_overview", height="720px"),
                   ui.output_ui("ps_summary"),
                   ui.h6("Year by year", class_="mt-3"),
                   after_run(ui.layout_columns(
                       ui.input_radio_buttons("ps_ytab", None,
                                              {"truth": "Complete history",
                                               "observed": "HDSS record"},
                                              inline=True),
                       ui.download_button("ps_ydl", "Download (CSV, in a zip)", class_="btn-sm"),
                       col_widths=(9, 3), fill=False)),
                   ui.output_ui("ps_year_table"))),
        ui.nav_panel(
            "Structure",
            ui.div(ui.output_ui("ps_syear_ui"),
                   ui.output_plot("ps_pyramids", height="420px"),
                   ui.output_plot("ps_households", height="320px"),
                   ui.output_plot("ps_structure", height="470px"),
                   ui.output_ui("ps_structure_note"))),
        ui.nav_panel("Partnerships", ui.div(ui.output_plot("ps_partners", height="340px"),
                                            ui.hr(),
                                            ui.output_ui("ps_nyear_ui"),
                                            ui.output_plot("ps_married_by_age", height="340px"),
                                            ui.output_plot("ps_nuptiality", height="470px"),
                                            ui.output_ui("ps_nuptiality_note"))),
        ui.nav_panel("HIV", ui.div(ui.output_plot("ps_hiv", height="760px"),
                                   ui.output_ui("ps_hiv_note"),
                                   ui.output_plot("ps_sources", height="380px"),
                                   ui.output_ui("ps_sources_note"))),
        ui.nav_panel(
            "Lexis diagram",
            ui.div(
                after_run(ui.layout_columns(
                    number("ps_npeople", "People shown"),
                    ui.output_ui("ps_window_ui"),
                    number("ps_draw", "Sample"),
                    ui.input_checkbox("ps_movers", "Only people who left", False),
                    col_widths=(2, 5, 2, 3), fill=False)),
                # the diagram's height follows from its years (lives at 45 degrees)
                ui.div(ui.output_plot("ps_lexis", height="auto", fill=False),
                       class_="lexis-plot"))),
        ui.nav_panel("Rates", ui.div(ui.output_plot("ps_rates", height="760px"),
                                     ui.output_ui("ps_rates_note"),
                                     ui.hr(),
                                     ui.output_plot("ps_fertility", height="330px"),
                                     ui.output_ui("ps_fertility_note"),
                                     ui.hr(),
                                     ui.output_ui("ps_kind_ui"),
                                     ui.output_plot("ps_event_rates", height="420px"))),
        ui.nav_panel("One person",
                     ui.div(after_run(number("ps_pid", "Person (simulation key; the same "
                                             "person as on Networks)")),
                            ui.output_ui("ps_person"))),
        ui.nav_panel(
            "Networks",
            ui.div(ui.output_plot("ps_networks", height="330px"),
                   ui.output_ui("ps_networks_note"),
                   ui.hr(),
                   after_run(number("ps_gpid", "Person (simulation key; the same person as "
                                    "on One person)")),
                   ui.output_plot("ps_family", height="360px"),
                   ui.output_plot("ps_partner_graph", height="380px"),
                   ui.output_plot("ps_chain", height="260px"),
                   ui.output_ui("ps_graph_note"))),
        ui.nav_panel("Rounds", ui.div(ui.output_ui("ps_rounds"))),
        ui.nav_panel(
            "Export",
            # the UI audit, SP-11 and D6 (2026-12-09): what to know first; one database choice
            # above the four downloads it serves; the network apart (it was a "format" of the
            # database); the year-by-year table here too (it was on Overview only); the
            # database's inner workings folded (about 300 words of them came first)
            ui.div(after_run(
                ui.output_ui("ps_export_know"),
                ui.input_radio_buttons("ps_db", "Database, for every download below",
                                       {"observed": "HDSS record", "truth": "Complete history",
                                        "both": "Both"}, inline=True),
                ui.layout_columns(
                    ui.card(ui.card_header("The whole database"),
                            ui.input_radio_buttons("ps_fmt", "Format",
                                                   {"duckdb": "DuckDB database", "json": "JSON",
                                                    "csv": "CSV (a zip of tables)"}),
                            # the button, or a note when the run is too large (common.py)
                            ui.output_ui("ps_dl_ui")),
                    ui.card(ui.card_header("One table"),
                            ui.input_select("ps_tab", "Table", TABLE_GROUPS,
                                            selected="episodes", width="100%"),
                            ui.input_radio_buttons("ps_tfmt", "Format",
                                                   {"csv": "CSV",
                                                    "json": "JSON (an array of rows)"},
                                                   inline=True),
                            ui.download_button("ps_tdl", "Download table", class_="btn-primary")),
                    ui.card(ui.card_header("The network"),
                            ui.p("The people and their relations and partnerships, as GraphML "
                                 "for Gephi or Cytoscape.", class_="small"),
                            ui.output_ui("ps_net_ui")),
                    col_widths={"sm": (12, 12, 12), "lg": (3, 6, 3)}, fill=False)),
                ui.output_ui("ps_export_note"))),
        id="ps_tabs",
    )
    return ui.layout_sidebar(controls, ui.div(head, ui.output_ui("ps_placeholder"), tabs))


def server(input, take):
    """Register the page's outputs, and return the reactives the guide reads. take: SPEHS's own
    input schedules, `take()` (spehs_inputs.server). Nothing here reads Projection &
    forecast."""

    # ---------------------------------------------------------------- the run's gate
    # Runs approved: the Run button starts a run of up to 60 years at once; a longer one only
    # after the two warnings about the computer's resources, and not at all where it appears
    # the computer cannot cope (resources.py; Sam, 2026-12-10). `ran()` says a run exists. None
    # until then: an event waits for a value that is not None, and took the 0 that was here for
    # a run (a page that opened ran SPEHS at its starting settings, under "Nothing simulated
    # yet": found by the audit of 1.3.0, 2026-12-23).
    go = reactive.value(None)
    stopped = reactive.value(None)   # why the last run was stopped by the failsafe, if it was
    last_run = {"pop": None}         # the last complete run: kept when a run is stopped

    def ran():
        return go() is not None

    def run_need():
        return resources.spehs_run_need(num(input, "ps_years"), int(input.ps_scale() or 1))

    def approve():
        stopped.set(None)
        with reactive.isolate():
            go.set((go() or 0) + 1)

    @reactive.effect
    @reactive.event(input.ps_run)
    def _ask_to_run():
        if num(input, "ps_years") <= resources.PS_YEARS_USUAL:
            approve()
            return
        need = run_need()
        why = resources.refusal(need)
        if why:
            resources.refused(why)
            return
        resources.confirm("ps_long", need, also=(
            f"Runs of more than {resources.PS_YEARS_USUAL} years grow large: the population "
            "keeps growing, and the app holds every life, event and observation of the run "
            "to draw its views."))

    resources.confirm_server(input, "ps_long", run_need, approve)

    # ---------------------------------------------------------------- the input schedules
    @reactive.effect
    @reactive.event(input.ps_open)
    def _():
        goto(PS, spehs_inputs.PAGE)

    @render.ui
    def ps_uses():
        return spehs_inputs.block(take)

    # the run's inputs, and what follows from a run (popsims/spehs_run.py)
    inputs = spehs_run.Inputs(lambda i: input[i](), take)
    start_date, fieldwork, ad_args = \
        inputs.start_date, inputs.fieldwork, inputs.periods_and_ages

    def stop(why):
        """A run stopped by the failsafe: say why, and keep the last complete run, if any."""
        why += " Use fewer years or fewer copies."
        if last_run["pop"] is not None:
            why += " The views show the last complete run."
        stopped.set(why)
        resources.refused(why, title="The run was stopped")
        if last_run["pop"] is None:
            raise SilentException()
        return last_run["pop"]

    @reactive.calc
    @reactive.event(go)
    def sim():
        t = time.time()
        with ui.Progress() as bar:
            bar.set(message="Simulating the population",
                    detail="large or long runs take a while")
            # the bar moves year by year, and the failsafe may stop the run (resources.py)
            on_year, state = resources.run_failsafe(inputs.years(), inputs.scale(), bar)
            try:
                pop = inputs.simulate(on_year)
            except spehs_rust.Stopped as e:
                return stop(f"The run was {e}: {state['why']}.")
        # its results (the HDSS, the databases, the analyses) are computed from it next: the
        # memory they need is known now, from the run's own size
        why = resources.results_refusal(person_years(pop))
        if why is not None:
            del pop
            return stop(f"The run was stopped: {why}.")
        stopped.set(None)
        pop.wall = time.time() - t
        last_run["pop"] = pop
        return pop

    results = spehs_run.Results(sim, inputs, reactive.calc)
    ob, dbs, truth_a, obs_a, yearly_a = (results.ob, results.databases, results.truth,
                                         results.observed, results.by_year)

    def period():
        """The period shown: (its position, its label in the observed database). The periods
        are calendar periods from the start of the record to its end, so the complete history's
        have the same labels, but its last runs to the end of the record (a little after the
        last visit); its periods are matched by position."""
        labels = list(obs_a()["AD_Time_Intervals"]["Time_Interval"])
        # the selector is drawn in the sidebar, which is folded away on a narrow screen: until
        # it exists, the first period is shown (the plots were blank there: audit 2026-12-07)
        try:
            sel = input.ps_tsel()
        except SilentException:
            sel = None
        k = labels.index(sel) if sel in labels else 0
        return k, labels[k]

    def rows(A, table, k):
        """The rows of `table` in the database's `k`-th period."""
        labels = list(A["AD_Time_Intervals"]["Time_Interval"])
        r = A[table]
        keep = r["Time_Interval"] == labels[k] if k < len(labels) else np.zeros(
            len(r["Time_Interval"]), bool)
        return {c: v[keep] for c, v in r.items()}

    # ---------------------------------------------------------------- status and overview

    # Past the usual limit, the download is offered after two warnings, if the computer
    # appears able to build it, and never in a limited deployment (resources.gated_download;
    # Sam, 2026-12-10). The prepared file is offered only for the run and choices it was made
    # from, and those include the fieldwork, the start date and the periods and ages, which
    # change the results without a new run.
    def observed_as():
        return repr(inputs.fieldwork()), str(inputs.start_date()), repr(inputs.periods_and_ages())

    big_db = resources.gated_download(
        input, "ps_dl_big", "the SPEHR database",
        lambda: resources.database_need(person_years(sim()),
                                        both=(input.ps_db() or "observed") == "both",
                                        fmt=input.ps_fmt() or "duckdb"),
        lambda check: results.file(*db_choice(), check=check),
        lambda: results.filename(*db_choice()),
        lambda: (go(), input.ps_db(), input.ps_fmt(), *observed_as()))
    big_net = resources.gated_download(
        input, "ps_net_big", "the network",
        lambda: resources.network_need(person_years(sim())),
        lambda check: results.file(*network(), check=check),
        lambda: results.filename(*network()), lambda: (go(), input.ps_db(), *observed_as()))

    @render.ui
    def ps_dl_ui():
        if not ran():
            return ui.help_text("Press Run SPEHS first: there is nothing to download yet.")
        note = database_refused(
            person_years(sim()),
            "Use fewer copies of the starting population or fewer years, and run again.")
        if note is not None:
            return ui.TagList(note, big_db())
        return ui.download_button("ps_dl", "Download database", class_="btn-primary")

    @render.ui
    def ps_net_ui():
        if not ran():
            return None
        note = database_refused(
            person_years(sim()),
            "Use fewer copies of the starting population or fewer years, and run again.")
        if note is not None:
            return ui.TagList(note, big_net())
        return ui.download_button("ps_net", "Download the network (GraphML, in a zip)",
                                  class_="btn-primary")

    @render.ui
    def ps_placeholder():
        if ran():
            return None
        return ui.div(
            ui.p(ui.strong("Nothing simulated yet."), " Choose the settings on the "
                 "left and press ", ui.strong("Run SPEHS"), ". The run simulates the population "
                 "month by month (marriage, affairs, births, deaths, migration and HIV); a "
                 "simulated HDSS then visits its households, with a serosurvey and verbal "
                 "autopsies, and the views compare the HDSS record with the complete history "
                 "of what happened."),
            class_="alert alert-info", style="font-size:0.9rem")

    @render.ui
    def ps_status():
        if not ran():
            return ui.p("Press Run SPEHS. A run of the default size takes a few seconds (longer in "
                        "the browser version).", class_="text-muted mt-2",
                        style="font-size:0.85rem")
        if stopped() is not None:
            # the failsafe stopped the last run (resources.py): say why, in place of its line
            return ui.div(stopped(), class_="alert alert-warning mt-2",
                          style="font-size:0.85rem")
        pop = sim()
        # the line starts "Done": the smoke and explore tools wait for that word. The run's
        # events are Overview's (the line repeated them: the UI audit, SP-13)
        done = ui.p(f"Done in {pop.wall:.1f} s: {pop.series[0]['residents']:,} people at the "
                    f"start, {pop.series[-1]['residents']:,} at the end. Its events are on "
                    "Overview.", class_="text-muted mt-2", style="font-size:0.85rem")
        try:
            changed = pop.ran_with != inputs.run_settings()
        except Exception:  # noqa: BLE001 - a file with a fault on the schedules' page: the line
            changed = True  # under the settings says what it is, and the run cannot be repeated
        if changed:
            return ui.TagList(done, ui.div("Settings changed since this run: the results below are for the earlier "
                              "settings. Press Run SPEHS to update them.",
                              class_="alert alert-warning mt-2", style="font-size:0.8rem"))
        return done

    def kept(i, choices, start=None):
        """What the select `i` shows when its choices are drawn again: the choice it had, if it
        is still there, else `start`, else the first."""
        try:
            with reactive.isolate():
                had = input[i]()
        except SilentException:       # not drawn yet
            had = None
        return next((x for x in (had, start) if x in choices), choices[0])

    @render.ui
    def ps_period_ui():
        if not ran():
            return None
        labels = list(obs_a()["AD_Time_Intervals"]["Time_Interval"])
        # a choice of one is no choice: the whole record is one period (the UI audit, SP-6)
        if len(labels) < 2:
            return None
        return ui.input_select("ps_tsel", "Period shown", labels, selected=kept("ps_tsel", labels))

    @render.plot(alt="SPEHS overview: people, households, partnerships, HIV prevalence, events "
                     "per year, and birth and death rates over the record")
    def ps_overview():
        pop, o = sim(), ob()
        S_ = pop.series
        t = np.array([s["t"] for s in S_])
        g = lambda k: np.array([s[k] for s in S_], float)  # noqa: E731
        # the year-by-year table's counts: events in the area, by calendar year of the record
        H = yearly.history(pop, yearly_a()["truth"])
        Y = len(H["year"]) - 1                         # the years; the last row is "End"
        # a record that does not begin on 1 January has part-years at its ends: their events
        # are drawn at their middle, as a number per year
        mid, size = yearly.spans(yearly_a()["truth"])
        fig, axes = grid(3, 2, figsize=(10, 7.4))
        ax = axes[0, 0]
        ax.plot(t, g("residents"), color=COL_DET, lw=2, label="Living in the area")
        ax.plot(t, g("away"), color=COL_STO, lw=1.4, label="Away (left, still alive)")
        ax.set_title("People")
        ax.legend(**LEGEND)
        ax = axes[0, 1]
        ax.plot(t, g("households"), color=COL_DET, lw=2)
        ax.set_title("Households")
        ax = axes[1, 0]
        for key, col, lab in (("births", COL_F, "Births"), ("deaths", COL_DET, "Deaths"),
                              ("infections", COL_HIV, "HIV infections")):
            ax.plot(mid, H[key][:Y] / size, color=col, lw=1.6, label=lab)
        ax.set_title("Events a year in the area")
        ax = axes[1, 1]
        for key, col, lab in (("cbr", COL_F, "Births"), ("cdr", COL_DET, "Deaths")):
            ax.plot(mid, H[key][:Y], color=col, lw=1.6, label=lab)
        ax.set_title("Births and deaths per 1,000 person-years")
        with np.errstate(divide="ignore", invalid="ignore"):
            ax = axes[2, 0]
            ax.plot(t, 100 * g("married_women_15_49") / g("women_15_49"), color=COL_F, lw=2,
                    label="Women 15–49 married")
            ax.plot(t, 100 * g("in_affair_15_49") / g("adults_15_49"), color=COL_DET, lw=1.6,
                    label="Adults 15–49 in an affair")
            ax.set_title("Partnerships (%)")
            ax = axes[2, 1]
            ax.plot(t, 100 * g("hiv_15_49") / g("adults_15_49"), color=COL_TRUE, lw=2,
                    ls="--", label="Complete history")
        ts = o["tests"]
        if len(ts["pid"]):
            r = o["visits"]["round"][ts["visit"]]
            done = ts["result"] >= 0
            R = int(r.max()) + 1
            tested = np.bincount(r[done], minlength=R)
            pos = np.bincount(r[done & (ts["result"] == 1)], minlength=R)
            k = tested > 0
            ax.plot(np.arange(R)[k] * o["cycle"] + o["fieldwork"] / 2,
                    100 * pos[k] / tested[k], color=COL_STO, lw=1.6, marker="o", ms=3,
                    label="Recorded (serosurvey)")
        ax.set_title("HIV prevalence, ages 15–49 (%)")
        thousands(*np.ravel(axes))
        y0 = decimal_year(start_date())
        for a in axes.ravel():
            a.grid(alpha=0.25)
            calendar_axis(a, y0, 0.0, float(t[-1]))
            # every panel from zero, so that a small change does not look like a large one, with
            # room for the legend above the lines
            a.set_ylim(0, max(a.get_ylim()[1], 1.0) * (1.3 if a.get_legend_handles_labels()[0]
                                                       else 1.05))
        for a in axes.ravel()[2:]:
            a.legend(**LEGEND, loc="upper center", ncol=legend_cols(3))
        return fig

    @render.ui
    def ps_summary():
        pop = sim()
        a, b = pop.series[0], pop.series[-1]
        ev = yearly.totals(yearly_a()["truth"])
        pct = lambda x, y: f"{100 * x / y:.1f}%" if y else "—"  # noqa: E731
        rows_ = [["People living in the area", f"{a['residents']:,}", f"{b['residents']:,}"],
                 ["Away (alive, may return)", f"{a['away']:,}", f"{b['away']:,}"],
                 ["Households", f"{a['households']:,}", f"{b['households']:,}"],
                 ["Mean household size", fmt(a["mean_hh_size"]), fmt(b["mean_hh_size"])],
                 ["Women 15–49 married", pct(a["married_women_15_49"], a["women_15_49"]),
                  pct(b["married_women_15_49"], b["women_15_49"])],
                 ["Adults 15–49 in an affair", pct(a["in_affair_15_49"], a["adults_15_49"]),
                  pct(b["in_affair_15_49"], b["adults_15_49"])],
                 ["HIV prevalence 15–49", pct(a["hiv_15_49"], a["adults_15_49"]),
                  pct(b["hiv_15_49"], b["adults_15_49"])]]
        events = [["Births", f"{ev['births']:,}"],
                  ["Pregnancy losses", f"{ev['losses']:,}"],
                  ["Deaths", f"{ev['deaths']:,}"],
                  ["  of them AIDS", f"{ev['aids']:,}"],
                  ["Marriages", f"{ev['marriages']:,}"],
                  ["Separations", f"{ev['separations']:,}"],
                  ["Affairs", f"{ev['affairs']:,}"],
                  ["HIV infections", f"{ev['infections']:,}"],
                  ["Out-migrations", f"{ev['out']:,}"],
                  ["In-migrations", f"{ev['in']:,}"]]
        return ui.div(ui.layout_columns(
            html_table(["", "Start", "End"], rows_),
            html_table(["Events in the area over the record (complete history)", "Number"],
                       events),
            col_widths=(7, 5)))

    # ---------------------------------------------------------------- partnerships

    @render.plot(alt="Partnerships in the complete history: the share of women and men in an "
                     "affair by age and married men by number of wives, at the end of the run, "
                     "and the length of the marriages and affairs that ended by separation")
    def ps_partners():
        pop = sim()
        P, U = pop.P, pop.U
        res = P.view("status") == S.RES
        sex = P.view("sex")
        age = pop.t - P.view("dob")
        fig, axes = grid(1, 3, figsize=(10, 3.4))
        ax = axes[0]
        edges = np.arange(10, 85, 5)
        for s, col, lab in ((FEMALE, COL_F, "Women"), (MALE, COL_M, "Men")):
            sel = res & (sex == s)
            tot = np.histogram(age[sel], edges)[0]
            yes = np.histogram(age[sel & (P.view("n_aff") > 0)], edges)[0]
            with np.errstate(divide="ignore", invalid="ignore"):
                ax.plot(edges[:-1] + 2.5, 100 * yes / tot, color=col, lw=1.8, marker="o", ms=3,
                        label=lab)
        ax.set_title("In an affair, at the end (%)", fontsize=10)
        ax.set_xlabel("Age")
        ax.set_ylim(0, max(ax.get_ylim()[1], 1.0) * 1.15)
        ax.legend(**LEGEND, loc="upper right")
        ax = axes[1]
        nw = P.view("n_marr")[res & (sex == MALE) & (P.view("n_marr") > 0)]
        if len(nw):
            k = np.bincount(nw)[1:]
            ax.bar(np.arange(1, len(k) + 1), k, color=COL_M, width=0.75)
            # whole wives only (the UI audit, SP-9: the axis had half-integer ticks)
            ax.set_xticks(np.arange(1, len(k) + 1))
        ax.set_title("Married men by number of wives, at the end", fontsize=10)
        ax.set_xlabel("Wives")
        ax.set_ylabel("Men")
        thousands(ax)
        ax = axes[2]
        rec = U.view("start_ev") >= 0
        ended = rec & ~np.isnan(U.view("end")) & (U.view("end_type") == S.SEPARATED)
        for typ, col, lab in ((S.MARRIAGE, COL_DET, "Marriages"), (S.AFFAIR, COL_STO, "Affairs")):
            k = ended & (U.view("type") == typ)
            d = (U.view("end") - U.view("start"))[k] * 12
            if len(d):
                # shares of all that ended, in 6-month groups; the last holds 60 months or more
                n = np.histogram(np.minimum(d, 60), bins=np.arange(0, 72, 6))[0]
                ax.stairs(100 * n / len(d), np.arange(0, 72, 6), lw=1.8, color=col,
                          label=f"{lab} ({len(d):,} ended)")
        ax.set_xticks([0, 12, 24, 36, 48, 63], ["0", "12", "24", "36", "48", "60+"])
        ax.set_xlabel("Months")
        ax.set_ylabel("% of those that ended")
        ax.set_ylim(bottom=0)
        ax.set_title("Length, if ended by separation", fontsize=10)
        ax.legend(**LEGEND)
        for a in axes:
            a.grid(alpha=0.25)
        return fig

    # ---------------------------------------------------------------- HIV

    @render.plot(alt="HIV prevalence and incidence by age from the complete history and the serosurvey, and deaths by cause")
    def ps_hiv():
        kp, label = period()
        At, Ao = truth_a(), obs_a()
        x = age_middles(Ao)
        fig, axes = plt.subplots(3, 1, figsize=(10, 9.5), layout=constrained())
        pt, po = rows(At, "A_HIV_Prevalence", kp), rows(Ao, "A_HIV_Prevalence", kp)
        # with no serosurvey the record has no test: no line of it is drawn, or named
        fw = fieldwork()
        sero, none = fw.sero.enabled, "" if fw.sero.enabled else " (no serosurvey)"
        ax = axes[0]
        for s, col in (("Female", COL_F), ("Male", COL_M)):
            k = pt["Sex"] == s
            ax.plot(x, 100 * _f(pt["Prevalence_Person_Time"][k]), color=col, lw=1.3, ls="--",
                    label=f"{s}s, complete history")
            k = po["Sex"] == s
            if sero:
                ax.plot(x, 100 * _f(po["Prevalence_Tested"][k]), color=col, lw=2, marker="o",
                        ms=3, label=f"{s}s, serosurvey")
        ax.set_title(f"HIV prevalence by age (%), {label}{none}")
        ax.legend(**LEGEND, ncol=2)
        it, io = rows(At, "A_HIV_Incidence", kp), rows(Ao, "A_HIV_Incidence", kp)
        ax = axes[1]
        for s, col in (("Female", COL_F), ("Male", COL_M)):
            k = (it["Sex"] == s) & (it["Source"] == "infections")
            ax.plot(x, _f(it["Incidence_per_1000"][k]), color=col, lw=1.3, ls="--",
                    label=f"{s}s, complete history")
            k = (io["Sex"] == s) & (io["Source"] == "serosurvey")
            if sero:
                ax.plot(x, _f(io["Incidence_per_1000"][k]), color=col, lw=2, marker="o", ms=3,
                        label=f"{s}s, serosurvey")
        ax.set_title(f"HIV incidence by age (per 1,000 person-years at risk), {label}{none}")
        ax.legend(**LEGEND, ncol=2)
        for a in axes[:2]:
            a.set_xlim(0, 105)
            a.set_xticks(np.arange(0, 101, 10))
            a.set_xlabel("Age")
            a.grid(alpha=0.25)
            # no HIV: an axis from 0, not one centred on a line of zeros
            a.set_ylim(0, max(a.get_ylim()[1], 1.0))
        ax = axes[2]
        et_, eo = rows(At, "A_Time_Sex_Age_Event_Rates", kp), \
            rows(Ao, "A_Time_Sex_Age_Event_Rates", kp)
        cats = ["AIDS", "Other"]
        tv = [et_["Events"][et_["Event_Kind"] == f"Death: {c}"].sum() for c in cats]
        ov = [eo["Events"][eo["Event_Kind"] == f"Death (VA): {c}"].sum() for c in cats]
        nv = eo["Events"][eo["Event_Kind"] == "Death (VA): no VA"].sum()
        xx = np.arange(2)
        ax.bar(xx - 0.2, tv, 0.4, color=COL_TRUE, label="Complete history")
        # with no verbal autopsy there is no bar, and no death "without one" to count
        va = (f"Verbal autopsy ({int(nv):,} recorded deaths without one)"
              if fw.va.enabled else "Verbal autopsy: none done (set to 0%)")
        ax.bar(xx + 0.2, ov, 0.4, color=COL_STO, label=va)
        ax.set_xticks(xx)
        ax.set_xticklabels(["AIDS", "Other causes"])
        ax.set_ylabel("Deaths")
        ax.set_title(f"Deaths by cause, {label}")
        ax.legend(**LEGEND)
        ax.grid(alpha=0.25, axis="y")
        return fig

    @render.ui
    def ps_hiv_note():
        o = ob()
        ts = o["tests"]
        done = ts["result"] >= 0
        kp, label = period()
        it = rows(truth_a(), "A_HIV_Incidence", kp)
        mtct = int(it["New_Infections"][it["Source"] == "mother-to-child"].sum())
        return ui.p(f"Serosurvey: {len(ts['pid']):,} tests offered, {done.sum():,} done, "
                    f"{(ts['result'] == 1).sum():,} positive. Incidence from the serosurvey "
                    "puts each seroconversion at the midpoint between the last negative and "
                    "the first positive test (a person seroconverts at most once), and counts "
                    "the time at risk between tests only while the person is observed. In the "
                    "complete history, incidence counts infections after birth among those "
                    f"not yet infected; mother-to-child infections at birth ({mtct:,} in "
                    f"{label}) are counted apart.",
                    class_="text-muted mt-2", style="font-size:0.85rem")

    # ---------------------------------------------------------------- Lexis

    @render.ui
    def ps_window_ui():
        # in calendar years, whole ones (decision 5); the diagram turns them back into years
        # since the start
        y0, H_ = decimal_year(start_date()), float(sim().horizon)
        lo, hi = int(np.floor(y0)), int(np.ceil(y0 + H_))
        return ui.input_slider("ps_window", "Years shown", lo, hi, (lo, hi), step=1, sep="")

    # equal scales, lives at 45 degrees: the figure's size comes from the diagram
    # (common.lexis_layout), so the output's height is "auto"
    @render.plot(alt="Lexis diagram of sampled people: lives in the area, observed intervals, visits, tests, moves and deaths",
                 width=0, height=0)
    def ps_lexis():
        pop, o = sim(), ob()
        P = pop.P
        Hz = pop.horizon
        y0 = decimal_year(start_date())
        w0, w1 = ((float(np.clip(v - y0, 0.0, Hz)) for v in input.ps_window())
                  if input.ps_window() else (0.0, Hz))
        ep = o["episodes"]
        e_end = np.where(np.isfinite(ep["end"]), ep["end"], Hz)
        inwin = (ep["start"] <= w1) & (e_end >= w0)
        cand = np.unique(ep["pid"][inwin])
        if input.ps_movers():
            cand = np.intersect1d(cand, np.unique(ep["pid"][ep["end_kind"] == S.EV_OUT]))
        fig, ax = lexis_figure()
        if not len(cand):
            why = ("Nobody left the area in these years: untick “Only people who left” "
                   "to see everyone" if input.ps_movers() else "Nobody to show")
            ax.text(0.5, 0.5, why, transform=ax.transAxes, ha="center", color=GREY)
            return fig
        k = max(1, min(num(input, "ps_npeople"), 200, len(cand)))
        rng = np.random.default_rng([num(input, "ps_draw"), 7])
        pick = np.sort(rng.choice(cand, k, replace=False))
        dob = P.view("dob")
        for i in np.flatnonzero(np.isin(ep["pid"], pick)):
            p_ = ep["pid"][i]
            x0, x1 = ep["start"][i], e_end[i]
            ax.plot([x0, x1], [x0 - dob[p_], x1 - dob[p_]], color="#cbd5e1", lw=1.2, zorder=1)
            if ep["end_kind"][i] == S.EV_OUT:
                ax.scatter([x1], [x1 - dob[p_]], marker=">", s=26, zorder=4,
                           color="#111827" if ep["out_rec"][i] else "#9ca3af")
            if ep["start_kind"][i] == S.EV_IN:
                ax.scatter([x0], [x0 - dob[p_]], marker=">", s=26, color="#059669", zorder=4)
            if ep["end_kind"][i] == S.EV_DEATH:
                ax.scatter([x1], [x1 - dob[p_]], marker="x", s=36, zorder=4,
                           color="#111827" if ep["death_rec"][i] else "#9ca3af")
        per = o["periods"]
        for j in np.flatnonzero(np.isin(per["pid"], pick)):
            p_ = per["pid"][j]
            s0, s1 = per["start"][j], per["end"][j]
            ax.plot([s0, s1], [s0 - dob[p_], s1 - dob[p_]], color=COL_STO, lw=2.6, zorder=2,
                    solid_capstyle="butt")
        hv = P.view("hiv")[pick] & (P.view("doi")[pick] < Hz)
        for p_ in pick[hv]:
            d = max(P.doi[p_], 0.0)
            ax.scatter([d], [d - dob[p_]], marker="*", s=40, color="#dc2626", zorder=5)
        oo = o["obs"]
        so = np.isin(oo["pid"], pick)
        ax.scatter(oo["t"][so], oo["t"][so] - dob[oo["pid"][so]], s=9, color=COL_STO, zorder=3,
                   lw=0)
        ts = o["tests"]
        st = np.isin(ts["pid"], pick) & (ts["result"] >= 0)
        ax.scatter(ts["t"][st], ts["t"][st] - dob[ts["pid"][st]], s=28, facecolors="none",
                   edgecolors=np.where(ts["result"][st] == 1, "#dc2626", "#059669"), lw=1,
                   zorder=4)
        handles = [
            Line2D([], [], color="#cbd5e1", lw=1.2, label="Living in the area (complete history)"),
            Line2D([], [], color=COL_STO, lw=2.6, label="Observed interval"),
            Line2D([], [], marker="o", ls="", color=COL_STO, ms=4, label="Visit: found"),
            Line2D([], [], marker="o", ls="", mfc="none", mec="#059669", ms=6,
                   label="HIV test: negative"),
            Line2D([], [], marker="o", ls="", mfc="none", mec="#dc2626", ms=6,
                   label="HIV test: positive"),
            Line2D([], [], marker="*", ls="", color="#dc2626", ms=8, label="HIV infection"),
            Line2D([], [], marker="x", ls="", color="#111827", label="Death, recorded"),
            Line2D([], [], marker="x", ls="", color="#9ca3af", label="Death, not recorded"),
            Line2D([], [], marker=">", ls="", color="#059669", label="Moved in"),
            Line2D([], [], marker=">", ls="", color="#111827", label="Moved out, recorded"),
            Line2D([], [], marker=">", ls="", color="#9ca3af", label="Moved out, not recorded"),
        ]
        ax.set_xlim(w0, w1)
        calendar_axis(ax, y0, w0, w1)
        ax.set_ylabel("Age")
        ax.set_title(f"Lexis diagram: {k} people"
                     + (", only people who left" if input.ps_movers() else ""))
        ax.grid(alpha=0.2)
        _, _, wide = lexis_layout(fig, ax, handles, legend_cols(4))
        # a narrow diagram (a short run) has fewer years marked, about 40 pixels apart
        calendar_axis(ax, y0, w0, w1, nbins=min(8, int(wide // 40)))
        return fig

    # ---------------------------------------------------------------- rates

    @render.plot(alt="Death and fertility rates by age: input, complete history and HDSS record")
    def ps_rates():
        pop = sim()
        At, Ao = truth_a(), obs_a()
        kp, label = period()
        ag = Ao["AD_Age_Groups"]
        edges = np.append(ag["Start_Age"], min(float(ag["Stop_Age"][-1]), 105.0))
        rt, ro = rows(At, "A_Time_Sex_Age_Rates", kp), rows(Ao, "A_Time_Sex_Age_Rates", kp)
        order = {g: i for i, g in enumerate(ag["Age_Group"])}

        def by_age(r, sex, col):
            k = r["Sex"] == sex
            out = np.full(len(order), np.nan)
            for g, v, py in zip(r["Age_Group"][k], r[col][k], r["Person_Years_Observed"][k]):
                out[order[g]] = v / 1000.0 if py > 0 else np.nan
            return out

        fig, axes = plt.subplots(3, 1, figsize=(10, 9.5), layout=constrained())
        bg = pop.p.background_mx
        made = ((getattr(pop, "app_params", None) or {}).get("made_from") or {}).get("mortality")
        src = spehs_inputs.source(made) if made else "from the inputs page"
        for s_, sex, ax, col in ((FEMALE, "Female", axes[0], COL_F),
                                 (MALE, "Male", axes[1], COL_M)):
            if bg is not None:
                # the background's own groups (single years), the last one open
                w = pop.p.background_width
                e_bg = np.r_[np.arange(len(bg[s_])) * w, 120.0]
                ax.stairs(np.where(bg[s_] > 0, bg[s_], np.nan), e_bg, baseline=None,
                          color=COL_DET, lw=2.6, label=f"Background mortality: {src}")
            else:
                g = np.r_[0, 1, np.arange(5, 120, 5)]
                q = -np.log1p(-pop.p.mx[s_]) * 12
                ax.stairs(q[:len(g) - 1], g, baseline=None, color=COL_DET, lw=2.6,
                          label="Background mortality: Gwembe table")
            # the history is drawn over the record, dashed: where they agree both show
            for r, kw in ((rt, dict(color=COL_TRUE, lw=1.3, ls="--", zorder=3,
                                    label="Complete history")),
                          (ro, dict(color=col, lw=1.8, label="Recorded"))):
                y = by_age(r, sex, "Mx_per_1000")
                ax.stairs(np.where(y > 0, y, np.nan), edges, baseline=None, **kw)
            ax.set_yscale("log")
            ax.set_xlim(0, 105)
            ax.set_title(f"Death rates, {sex.lower()}s, {label} (all causes, HIV included)")
            ax.set_ylabel("Deaths per person-year")
            ax.legend(**LEGEND, loc="upper left")
            ax.grid(alpha=0.25)
        ax = axes[2]
        tfr = {}
        for name, r, kw in (("truth", rt, dict(color=COL_TRUE, lw=1.3, ls="--", zorder=3,
                                                label="Women, complete history")),
                            ("observed", ro, dict(color=COL_F, lw=1.8,
                                                  label="Women, recorded"))):
            y = np.nan_to_num(by_age(r, "Female", "Fx_per_1000"))
            ax.stairs(y, edges, **kw)
            tfr[name] = float(np.sum(y * np.diff(edges)))
        # births count for each parent: men's fertility, from the fathers' births
        y = np.nan_to_num(by_age(ro, "Male", "Fx_per_1000"))
        ax.stairs(y, edges, color=COL_M, lw=1.2, label="Men, recorded (fathers' births)")
        ax.set_xlim(10, 75)
        ax.set_title(fertility_title(label, tfr["truth"], tfr["observed"]))
        ax.set_xlabel("Age")
        ax.set_ylabel("Births per person-year")
        ax.legend(**LEGEND)
        ax.grid(alpha=0.25)
        return fig

    @render.ui
    def ps_rates_note():
        kp, label = period()
        t, o = rows(truth_a(), "A_Time_Sex_Age_Rates", kp), \
            rows(obs_a(), "A_Time_Sex_Age_Rates", kp)
        s = lambda r, c: float(np.sum(r[c]))  # noqa: E731
        # births count for each parent: a birth once, from the mothers' rows
        b = lambda r: float(np.sum(r["Births_Observed"][r["Sex"] == "Female"]))  # noqa: E731
        te, oe = s(t, "Person_Years_Observed"), s(o, "Person_Years_Observed")
        return ui.p(
            f"{label}. Complete history: {s(t, 'Deaths_Observed'):,.0f} deaths and "
            f"{b(t):,.0f} births in {te:,.0f} person-years lived in the "
            f"area. HDSS record: {s(o, 'Deaths_Observed'):,.0f} deaths and "
            f"{b(o):,.0f} births in {oe:,.0f} observed person-years "
            f"({100 * oe / max(te, 1e-9):.1f}% of the time lived in the area). Births and "
            "deaths count when the person was observed; births count for both parents, so "
            "men's fertility comes from the fathers' births.",
            class_="text-muted mt-2", style="font-size:0.85rem")

    @render.ui
    def ps_kind_ui():
        if not ran():
            return None
        kinds = sorted(set(obs_a()["A_Time_Sex_Age_Event_Rates"]["Event_Kind"]) |
                       set(truth_a()["A_Time_Sex_Age_Event_Rates"]["Event_Kind"]))
        sel = kept("ps_kind", kinds, "Marriage")
        return ui.input_select("ps_kind", "Rate of (A_Time_Sex_Age_Event_Rates)", kinds,
                               selected=sel)

    @render.plot(alt="Event rates by age from the SPEHR analysis")
    def ps_event_rates():
        kp, label = period()
        kind = input.ps_kind()
        At, Ao = truth_a(), obs_a()
        x = age_middles(Ao)
        fig, ax = plt.subplots(figsize=(10, 4.2), layout=constrained())
        for A, ls, name in ((At, "--", "complete history"), (Ao, "-", "recorded")):
            r = rows(A, "A_Time_Sex_Age_Event_Rates", kp)
            for s, col in (("Female", COL_F), ("Male", COL_M)):
                m = (r["Sex"] == s) & (r["Event_Kind"] == kind)
                if m.any():
                    ax.plot(x, _f(r["Rate_per_1000"][m]), color=col, ls=ls, lw=1.6,
                            marker="o", ms=3, label=f"{s}s, {name}")
        ax.set_xlim(0, 105)
        ax.set_xticks(np.arange(0, 101, 10))
        ax.set_xlabel("Age")
        ax.set_ylim(0, max(ax.get_ylim()[1], 1.0))
        ax.set_title(f"{kind}: events per 1,000 person-years, {label}")
        ax.legend(**LEGEND, ncol=2)
        ax.grid(alpha=0.25)
        return fig

    # ---------------------------------------------------------------- one person

    HEAD = ["Interval", "Start", "Stop", "Began with", "Ended with", "Years"]
    HHEAD = ["Date", "Influence", "Observation", "Detail", "Other person", "Recorded"]

    @reactive.calc
    def state_keys():
        out = {}
        for name, T in dbs().items():
            n = T["State_Numbers"]
            k = n["Attribute_Type_ID"] == spehr.AT_KEY
            out[name] = dict(zip(n["State_ID"][k].tolist(), n["State_Number"][k].tolist()))
        return out

    # One person, chosen in either of two views (One person, Networks): each has a box, and a
    # key typed in one goes to the other (until 2026-12-08 the two boxes were separate, and
    # each view showed its own person).
    person_shown = reactive.value(0)

    def person():
        return max(0, int(person_shown() or 0))

    show_person = link(input, person_shown, ("ps_pid", "ps_gpid"),
                       lambda i: None if input[i]() is None else num(input, i),
                       lambda i, key: ui.update_numeric(i, value=key))

    @reactive.effect
    @guarded
    def _default_person():
        # `sim` is read here, inside `guarded`, and not by reactive.event, which would read it
        # outside: a run that fails (a file of rates with a fault) ended the session there
        # (the audit of 1.3.0, 2026-12-23)
        sim()
        with reactive.isolate():
            _show_default_person()

    def _show_default_person():
        # after each run (only then: not when the periods change), show someone whose family,
        # partners and infection draw readably on Networks; if there is none, someone with a
        # full life: the most events in the complete history (marriages, births, affairs,
        # moves...), the lowest key among ties
        x = networks.example_person(truth_a(), networks.infection_types(dbs()["truth"]))
        key = graph_people()["truth"].get(x, (None, None))[0] if x is not None else None
        if key is None:
            h = truth_a()["A_Observed_Event_Histories"]
            keys = [k for k, kind in zip(h["Person_Key"].tolist(), h["Kind"])
                    if kind is not None and k is not None]
            if keys:
                counts = np.bincount(np.asarray(keys, dtype=np.intp))   # intp: int32, Pyodide
                key = int(np.argmax(counts))
        if key is not None:
            show_person(int(key))

    def interval_rows(A, key):
        iv = A["A_Observed_Intervals"]
        k = iv["Person_Key"] == key
        return [[int(n_), str(a)[:10], str(b)[:10], sa, sb, fmt(y, 2)] for n_, a, b, sa, sb, y in
                zip(iv["Interval"][k], iv["Start"][k], iv["Stop"][k], iv["Start_Type"][k],
                    iv["Stop_Type"][k], iv["Years"][k])]

    def history_rows(A, key, keys):
        """The person's event history; the other person shown by simulation key (`keys`: SPEHR
        state ID to key), as people are chosen here."""
        h = A["A_Observed_Event_Histories"]
        k = h["Person_Key"] == key
        out = []
        for n_, d, inf, oa, det, oth, rec in zip(h["Interval"][k], h["Event_Timestamp"][k],
                                                  h["Influence_Name"][k],
                                                  h["Observation_Action"][k], h["Detail"][k],
                                                  h["Other_Person_ID"][k],
                                                  h["Recorded_Timestamp"][k]):
            o = keys.get(int(oth)) if oth is not None and oth == oth else None
            out.append([f"{int(n_)}: {str(d)[:10]}", inf, oa, det or "",
                        "" if o is None else str(o), str(rec)[:10]])
        return out

    @render.ui
    def ps_person():
        pop = sim()
        i = person()
        P = pop.P
        if not (0 <= i < P.n):
            return ui.p(f"Keys go up to {P.n - 1:,}.", class_="text-muted")
        sex = "female" if P.sex[i] == FEMALE else "male"
        born = str(spehr.timestamps([P.dob[i]], start_date())[0])[:10]
        extra = []
        if P.mother[i] >= 0:
            extra.append(f"mother {int(P.mother[i])}")
        extra.append(f"sex drive {int(P.sex_drive[i])}")
        if P.hiv[i]:
            extra.append("HIV+ from " + str(spehr.timestamps([P.doi[i]], start_date())[0])[:10])
        out = [ui.p(f"Person {i}: {sex}, born {born}; " + ", ".join(extra), class_="mt-2"),
               ui.h6("Complete history: intervals in the area and the events within them")]
        At, Ao = truth_a(), obs_a()
        ti = interval_rows(At, i)
        if not ti:
            out.append(ui.p("Not in the record (born and died, or left for good, before it "
                            "started).", class_="text-muted"))
            return ui.div(*out)
        out.append(html_table(HEAD, ti))
        # boxes tall enough to read a life in (the UI audit, SP-15: 300 px, about four rows)
        out.append(ui.div(html_table(HHEAD, history_rows(At, i, state_keys()["truth"])),
                          class_="scroll-box", style="max-height:560px"))
        out.append(ui.h6("HDSS record: observed intervals and event histories",
                         class_="mt-3"))
        oi = interval_rows(Ao, i)
        if not oi:
            out.append(ui.p("Never registered.", class_="text-muted"))
            return ui.div(*out)
        out.append(html_table(HEAD, oi))
        out.append(ui.div(html_table(HHEAD, history_rows(Ao, i, state_keys()["observed"])),
                          class_="scroll-box", style="max-height:560px"))
        out.append(ui.p("Rows come from A_Observed_Intervals and A_Observed_Event_Histories: "
                        "every event of the person within each interval, which starts and "
                        "ends with a legal event. 'Other person' is the person on the other "
                        "side of the event (the baby for a parent, the mother for a baby, the "
                        "other spouse at a wedding or separation, the deceased for a widow, "
                        "the source of an infection), shown by simulation key; 'Recorded' is "
                        "the date of the visit that recorded it.",
                        class_="text-muted", style="font-size:0.85rem"))
        return ui.div(*out)

    # ---------------------------------------------------------------- year by year

    @render.ui
    def ps_year_table():
        t, cols = results.year_table(input.ps_ytab() or "truth")
        head, body = yearly.rows(t, cols)
        truth = (input.ps_ytab() or "truth") == "truth"
        note = ("The population at the start of the year comes from the run's yearly snapshots, on "
                "the day of each year on which the record began (End: at the end of the "
                "record). The year's events and rates come from the SPEHR analyses "
                "of the complete history with 1-year periods: events to people while they are "
                "in the area, per 1,000 person-years in the area. HIV infections include "
                "mother-to-child ones." if truth else
                "From the SPEHR analyses of the observed database with 1-year periods: what "
                "the HDSS recorded, per 1,000 person-years observed. AIDS deaths are as the "
                "verbal autopsies classified them; tests and positives come from the "
                "serosurvey. The HDSS does not count the population on a date: compare "
                "person-years.")
        once = ("Marriages, separations and affairs are" if truth else
                "Marriages and separations are")
        # it scrolls both ways, and says so: at 1,440 px five of its columns were out of sight
        # with nothing to show it (the UI audit, SP-15)
        return ui.div(ui.p(f"{len(head)} columns: the table scrolls sideways as well as down, "
                           "the year kept in view.", class_="text-muted mb-1",
                           style="font-size:0.8rem"),
                      ui.div(html_table(head, body), class_="scroll-box year-table",
                             style="max-height:640px"),
                      ui.p(f"{note} {once} counted for the woman, so once each.",
                           class_="text-muted", style="font-size:0.85rem"))

    @render.download_button(filename=lambda: results.table_filename(YEARLY, input.ps_ytab() or "truth"))
    def ps_ydl():
        yield results.table_file(YEARLY, input.ps_ytab() or "truth")

    # ---------------------------------------------------------------- nuptiality

    # One year, chosen in either of two views (Structure's counts, Partnerships' marital
    # status): each has a chooser, and a year picked in one is the other's too (until
    # 2026-12-08 they were separate).
    year_shown = reactive.value(None)

    def year():
        ys = structure_view.years(structure_a()["truth"])
        y = year_shown()
        return y if y in ys else ys[len(ys) // 2]

    nyear = syear = year

    link(input, year_shown, ("ps_syear", "ps_nyear"), lambda i: input[i](),
         lambda i, y: ui.update_select(i, selected=y))

    def year_select(id, label):
        ys = structure_view.years(structure_a()["truth"])
        with reactive.isolate():
            y = year()
        return ui.input_select(id, label, ys, selected=y)

    @render.ui
    def ps_nyear_ui():
        if not ran():
            return None
        return year_select("ps_nyear", "Marital status on 1 January of")

    @render.plot(alt="Proportions currently married by age, women and men, on 1 January of the "
                     "chosen year: the complete history, the record and the Gwembe sample")
    def ps_married_by_age():
        A = structure_a()
        fig, axes = grid(1, 2, figsize=(10, 3.4))
        nuptiality_view.draw_by_age(np.ravel(axes), (
            (A["truth"], "Complete history", COL_DET, "--"),
            (A["observed"], "Recorded", COL_STO, "-")), nyear())
        return fig

    @render.plot(alt="By year: women married, polygyny, the singulate mean age at marriage and "
                     "women formerly married")
    def ps_nuptiality():
        A = structure_a()
        fig, axes = grid(2, 2, figsize=(10, 4.7))
        nuptiality_view.draw_by_year(axes, ((A["truth"], "Complete history", COL_DET, "--"),
                                            (A["observed"], "Recorded", COL_STO, "-")))
        return fig

    @render.ui
    def ps_nuptiality_note():
        if not ran():
            return None
        return ui.p("Marital status on 1 January of each year: married (to one spouse, or to two "
                    "or more), formerly married (widowed or separated), or never married. The "
                    "black marks are the Gwembe Tonga sample's proportions married, averaged over "
                    "1957–95 (Clark 2001, Tables 31–32), which the model's marriage odds were fitted "
                    "to with no HIV. With HIV, infected partners separate much more often (more than "
                    "three times the divorces at the default settings), so fewer people are "
                    "married than the marks. The singulate mean age at marriage comes from the proportions never "
                    "married (Hajnal). The complete history knows every marriage, those that ended "
                    "before the record too. The HDSS learns of a marriage only by seeing a spouse "
                    "while it lasts, so it counts people widowed or separated before it first saw "
                    "them as never married: its 'formerly married' start near zero and rise, and "
                    "its mean age at marriage for women starts years too low. Men's mean age at "
                    "marriage leans on the few men not yet married at 45–54, so it moves by a few "
                    "years as cohorts pass. From A_Time_Sex_Age_Marital_Status.",
                    class_="text-muted mt-2", style="font-size:0.85rem")

    # ---------------------------------------------------------------- fertility by year

    @render.plot(alt="By year: the total fertility rate and the mean age at childbearing, the "
                     "complete history and the record against the Gwembe sample; and conceptions, "
                     "births and pregnancy losses per 1,000 women 15-49")
    def ps_fertility():
        A = structure_a()
        fig, axes = grid(1, 3, figsize=(10, 3.3))
        fertility_view.draw(np.ravel(axes), ((A["truth"], "Complete history", COL_DET, "--"),
                                             (A["observed"], "Recorded", COL_STO, "-")))
        return fig

    @render.ui
    def ps_fertility_note():
        if not ran():
            return None
        lost = fertility_view.lost(structure_a()["truth"])
        # the run's own setting, not the slider's now (it may have moved since the run)
        start = ("" if not sim().p.seed_prevalence else
                 " HIV is put in when the record starts, so fertility starts near its level "
                 "without HIV and falls over the first years, as infected couples separate and "
                 "infected women conceive less; one run's years also differ by chance.")
        return ui.p("Fertility by year, from the age-specific rates of 5-year age groups (women "
                    "of every age): the total fertility rate, and the mean age of the fertility "
                    "schedule. The grey bands are the Gwembe Tonga sample's (Clark 2001, Table "
                    "39). The HDSS records births, but not conceptions or pregnancy losses, so "
                    "only the complete history has them"
                    + (f": {100 * lost:.0f} losses per 100 conceptions in this run."
                       if np.isfinite(lost) else ".")
                    + start + " From A_Time_Sex_Age_Rates and A_Time_Sex_Age_Event_Rates with "
                    "1-year periods.",
                    class_="text-muted mt-2", style="font-size:0.85rem")

    # ---------------------------------------------------------------- sources of infection


    def sources_by(A, by):
        """Infections by source and `by` (Time_Interval or Age_Group, in the analysis's order),
        both sexes or one: {source: {key: count}} for 'all', 'Female', 'Male'."""
        S = A["A_Time_Sex_Age_Infection_Sources"]
        src, key = np.asarray(S["Source"], dtype=object), np.asarray(S[by], dtype=object)
        sex, n = np.asarray(S["Sex"], dtype=object), np.asarray(S["Infections"], float)
        keys = list(A["AD_Time_Intervals" if by == "Time_Interval" else "AD_Age_Groups"][by])
        out = {}
        for s, *_ in SOURCES:
            for x in ("all", "Female", "Male"):
                k = (src == s) & ((sex == x) if x != "all" else True)
                out[(s, x)] = np.array([n[k & (key == g)].sum() for g in keys])
        return keys, out

    @render.plot(alt="New HIV infections by source: by year, and by age and sex over the record "
                     "(complete history)")
    def ps_sources():
        A = yearly_a()["truth"]
        fig, axes = grid(1, 2, figsize=(10, 3.8))
        ys, by_y = sources_by(A, "Time_Interval")
        x = np.arange(len(ys))
        bottom = np.zeros(len(ys))
        shown = [q for q in SOURCES if by_y[(q[0], "all")].sum()]     # no empty legend entry
        for s, label, col in shown:
            axes[0].bar(x, by_y[(s, "all")], bottom=bottom, color=col, label=label, width=0.8)
            bottom += by_y[(s, "all")]
        step = max(1, -(-len(ys) // 8))           # at most 8 labels
        axes[0].set_xticks(x[::step], [y.split("-")[0] for y in ys][::step], fontsize=8)
        axes[0].set_title("New infections a year, by source", fontsize=10)
        axes[0].set_ylabel("Infections")
        axes[0].grid(alpha=0.25, axis="y")
        A5 = structure_a()["truth"]
        ages, by_a = sources_by(A5, "Age_Group")
        start = structure_view.starts(A5)
        keep = [i for i, g in enumerate(ages) if start[g] < 65]     # few infections after 65
        y = np.array([start[ages[i]] for i in keep])
        for side, sex in ((-1, "Male"), (1, "Female")):
            left = np.zeros(len(keep))
            for s, _label, col in shown:
                v = by_a[(s, sex)][keep] * side
                axes[1].barh(y + 2.5, v, left=left, color=col, height=4.3)
                left += v
        structure_view.two_sided(axes[1], xlabel="Infections")
        axes[1].set_ylim(0, 65)
        axes[1].set_title("Over the record, by age and sex", fontsize=10)
        handles, labels = axes[0].get_legend_handles_labels()
        if handles:
            fig.legend(handles, labels, fontsize=8, frameon=False, loc="outside lower center",
                       ncol=legend_cols(len(labels)))
        return fig

    @render.ui
    def ps_sources_note():
        if not ran():
            return None
        _, by_y = sources_by(yearly_a()["truth"], "Time_Interval")
        tot = {s: by_y[(s, "all")].sum() for s, *_ in SOURCES}
        n = sum(tot.values())
        share = "; ".join(f"{label.lower()} {100 * tot[s] / n:.0f}%" for s, label, _ in SOURCES
                          if tot[s]) if n else "none"
        return ui.p(f"Who infected whom, in the complete history ({int(n):,} infections: "
                    f"{share}). The source is the person who transmitted the infection: a "
                    "spouse or an affair partner (by their union), the mother at birth, or no "
                    "one (infection from outside the population). The HDSS records no "
                    "infections or sources: a serosurvey sees only who tests positive. From "
                    "A_Time_Sex_Age_Infection_Sources.",
                    class_="text-muted mt-2", style="font-size:0.85rem")

    # ---------------------------------------------------------------- structure

    @reactive.calc
    def structure_a():
        """Both databases' analyses with 1-year periods and 5-year age groups (the tab's own
        when those are chosen)."""
        if ad_args() == (1, "five"):
            return {"truth": truth_a(), "observed": obs_a()}
        return {name: spehs_spehr.analyse(T, 1, "five") for name, T in dbs().items()}

    @render.ui
    def ps_syear_ui():
        if not ran():
            return None
        return year_select("ps_syear", "Year (the counts are on 1 January)")

    @render.plot(alt="Age-sex pyramids on 1 January of the chosen year: the complete history "
                     "and the HDSS record")
    def ps_pyramids():
        A, y = structure_a(), syear()
        fig, axes = grid(1, 2, figsize=(10, 4.2))
        lim = structure_view.draw_pyramid(axes[0], A["truth"], y, "Complete history")
        structure_view.draw_pyramid(axes[1], A["observed"], y, "HDSS record",
                                    xmax=lim)
        return fig

    @render.plot(alt="People by the size of their household on 1 January of the chosen year: "
                     "the complete history and the HDSS record")
    def ps_households():
        A, y = structure_a(), syear()
        fig, ax = plt.subplots(figsize=(10, 3.2), layout=constrained())
        structure_view.draw_households(ax, ((A["truth"], "Complete history", COL_TRUE),
                                            (A["observed"], "Recorded", COL_STO)), y)
        return fig

    @render.plot(alt="By year: the dependency ratio, the mean household size, and children "
                     "under 15 living with their mother and whose mother has died")
    def ps_structure():
        A = structure_a()
        fig, axes = grid(2, 2, figsize=(10, 4.7))
        structure_view.draw_by_year(axes, ((A["truth"], "Complete history", COL_DET, "--"),
                                           (A["observed"], "Recorded", COL_STO, "-")))
        return fig

    @render.ui
    def ps_structure_note():
        if not ran():
            return None
        return ui.p("Counted on 1 January of each year: everyone alive and in the area (complete "
                    "history), or under observation then (recorded). On 1 January of the first "
                    "year the HDSS has seen no one: its first round takes months. A household is "
                    "where a person's residence is current then; the record knows a residence "
                    "only between the visits that saw it, so some people, children among them, "
                    "have no household recorded on a date and count as not with their mother. A "
                    "mother is the one recorded at the child's birth. From "
                    "A_Time_Sex_Age_Population, A_Time_Household_Sizes and A_Time_Age_Mothers.",
                    class_="text-muted mt-2", style="font-size:0.85rem")

    # ---------------------------------------------------------------- networks

    @render.plot(alt="Partner networks: the share of people with a partner by the size of "
                     "their network, in the complete history and the HDSS record")
    def ps_networks():
        fig, axes = grid(1, 2, figsize=(10, 3.3))
        for ax, (A, title) in zip(axes, ((truth_a(), "Complete history"),
                                         (obs_a(), "HDSS record"))):
            share, n, _ = networks.size_shares(A)
            x = np.arange(len(networks.SIZE_BINS))
            ax.bar(x, share, color=COL_STO, width=0.75)
            slant = dict(rotation=40, ha="right") if narrow() else {}
            ax.set_xticks(x, [b[2].replace("\n", " ") if slant else b[2]
                              for b in networks.SIZE_BINS], fontsize=8, **slant)
            ax.set_ylim(0, 100)
            ax.set_xlabel("Size of the person's network")
            ax.set_ylabel("% of people with a partner")
            ax.set_title(f"{title}\n{n:,} people with a partner", fontsize=10)
            ax.grid(alpha=0.25, axis="y")
        return fig

    @render.ui
    def ps_networks_note():
        _, nt, lt = networks.size_shares(truth_a())
        _, no, lo = networks.size_shares(obs_a())
        pct = f" ({100 * lt / nt:.0f}% of them)" if nt else ""
        return ui.p(f"A partner network links people through their partners, their partners' "
                    f"partners, and so on, over the whole record (not at one moment). In the "
                    f"complete history {nt:,} people had a partner, in a marriage or an affair, "
                    f"and the largest network holds {lt:,}{pct}. The HDSS records marriages but "
                    f"not affairs: it saw {no:,} people with a spouse, and its largest network "
                    f"holds {lo:,}. HIV spreads through the network the HDSS cannot see. From "
                    "A_Partner_Networks.", class_="text-muted mt-2", style="font-size:0.85rem")

    @reactive.calc
    def graph_people():
        return {name: networks.people(T) for name, T in dbs().items()}

    def graph_ids():
        """The chosen person's Person_ID in each database (None if not in it)."""
        key = person()
        return {name: next((pid for pid, (k, _) in who.items() if k == key), None)
                for name, who in graph_people().items()}

    @render.plot(alt="The chosen person's family tree: ancestors to great-grandparents, "
                     "children and grandchildren, in the complete history and as recorded")
    def ps_family():
        ids = graph_ids()
        fig, axes = grid(1, 2, figsize=(10, 3.6))
        who = graph_people()
        networks.draw_family(axes[0], truth_a(), who["truth"], ids["truth"],
                             "Family: complete history")
        networks.draw_family(axes[1], obs_a(), who["observed"], ids["observed"],
                             "Family: HDSS record")
        return fig

    @render.plot(alt="The chosen person's partners and their partners, in the complete "
                     "history and as recorded; marriages solid, affairs dashed")
    def ps_partner_graph():
        ids = graph_ids()
        fig, axes = grid(1, 2, figsize=(10, 3.8))
        who = graph_people()
        networks.draw_partners(axes[0], truth_a(), who["truth"], ids["truth"],
                               "Partners: complete history")
        networks.draw_partners(axes[1], obs_a(), who["observed"], ids["observed"],
                               "Partners: HDSS record")
        return fig

    @render.plot(alt="The HIV transmission chain through the chosen person, in the complete "
                     "history and as recorded")
    def ps_chain():
        ids = graph_ids()
        fig, axes = grid(1, 2, figsize=(10, 2.6))
        who = graph_people()
        for ax, name, A, title in ((axes[0], "truth", truth_a(), "Infections: complete history"),
                                   (axes[1], "observed", obs_a(), "Infections: HDSS record")):
            networks.draw_chain(ax, A, who[name], ids[name],
                                networks.infection_types(dbs()[name]), title)
        return fig

    @render.ui
    def ps_graph_note():
        return ui.p("Drawn from the graph extracts: the family from A_Kin (parents come from "
                    "the birth's mother and father influences, the counterparts of the "
                    "baby's birth); partners from A_Partners (memberships of unions); the "
                    "chain from A_Relations (the source of each infection). Women orange, men "
                    "blue; numbers are simulation keys, the chosen person ringed. The "
                    "Export view downloads the whole network as GraphML, for Gephi or "
                    "Cytoscape.", class_="text-muted mt-2", style="font-size:0.85rem")

    # ---------------------------------------------------------------- rounds and export

    @render.ui
    def ps_rounds():
        rs = spehs_spehr.rounds_table(ob())
        st = spehr.timestamps(rs["start"], start_date())
        en = spehr.timestamps(rs["end"], start_date())
        # the chance set beside the share found (the UI audit, SP-17: "Found rate" was the
        # chance, and read as the result)
        r_ = [[int(r), str(a)[:10], str(b)[:10], f"{100 * f:.1f}%", f"{v:,}", f"{fo:,}",
               f"{100 * fo / v:.1f}%" if v else "–", f"{po:,}", f"{to:,}", f"{td:,}"]
              for r, a, b, f, v, fo, po, to, td in
              zip(rs["round"], st, en, rs["found_rate"], rs["households_visited"],
                  rs["households_found"], rs["people_observed"], rs["tests_offered"],
                  rs["tests_done"])]
        return ui.div(html_table(["Round", "Starts", "Fieldwork ends", "Chance of being found",
                                  "Households visited", "Found", "Found (%)",
                                  "People observed", "Tests offered", "Tests done"], r_),
                      class_="scroll-box", style="max-height:600px")

    @render.ui
    def ps_export_know():
        """What a student must know before using the databases, first (the UI audit, SP-11: it
        came last, after about 300 words on the database's inner workings)."""
        return ui.div(
            ui.p(ui.strong("Three things to know.")),
            ui.tags.ul(
                ui.tags.li("Link the complete history to the record by ", ui.code("Person_Key"),
                           ", never by ", ui.code("Person_ID"), ": a person's Person_ID differs "
                           "between the two databases (Mother_ID, Other_Person_ID and "
                           "Partner_ID are Person_IDs)."),
                ui.tags.li("In A_Time_Sex_Age_Rates a birth counts once for the mother (Female "
                           "rows) and once for the father (Male rows): for births and birth rates "
                           "use the Female rows."),
                ui.tags.li("With the period 'Whole HDSS', the tables that count people at a "
                           "period's start (population, household sizes, mothers, marital "
                           "status) are empty in the HDSS record: its one period starts before "
                           "the first visit. Choose 1-year or 5-year periods for them.")),
            class_="small mb-2")

    @render.ui
    def ps_export_note():
        if not ran():
            return ui.p("Run SPEHS first.", class_="text-muted mt-2")
        T, O = dbs()["truth"], dbs()["observed"]
        nt, no = spehr.counts(T), spehr.counts(O)
        return ui.div(
            ui.p(f"Complete history: {nt['States']:,} states, {nt['Events']:,} events, "
                 f"{nt['Influences']:,} influences. HDSS record: {no['States']:,} states, "
                 f"{no['Events']:,} events, {no['Influences']:,} influences. The analysis "
                 "tables use the periods and age groups of the sidebar's third group.",
                 class_="text-muted mt-3"),
            ui.p(ui.strong("Every download says what made it and what its columns mean: "),
                 "the app's version, the date, the seed and every setting on the left, and "
                 "the data dictionary (Guide › Data dictionaries). A DuckDB or a JSON file holds "
                 f"them as the tables {provenance.SETTINGS_TABLE} and "
                 f"{provenance.DICTIONARY_TABLE}; every other download is a zip with a "
                 f"{provenance.README} beside the data.", class_="text-muted"),
            ui.tags.details(
                ui.tags.summary("What else the databases hold (for database users)"),
                ui.p("Both follow the SPEHR 2.0 example schema, with SPEHS's partnerships, "
                     "pregnancies, infections and HIV tests added. Their meaning is in the "
                     "metadata tables each one carries (the *_Types tables, the analysis "
                     "concepts, Metadata_Version). A_Observed_Event_Histories lists every event "
                     "of each person within each observed interval; A_Observed_Intervals is "
                     "enough to compute fertility and mortality rates."),
                ui.p("The app computes the analyses in Rust. The DuckDB file also holds them as "
                     "SQL, kept equal to the Rust: the Select_ views and the tmp_ and A_ tables, "
                     "and the views Check_Influences, Check_State_Lives and Check_During, which "
                     "list any breach of the metadata's rules (they are empty). "
                     "A_Dropped_Influences lists any influence row the analyses could not read "
                     "(it is empty too). A_Partner_Networks is a view, computed when queried."),
                class_="text-muted small"))

    def db_choice():
        return input.ps_db() or "observed", input.ps_fmt() or "duckdb"

    def network():
        return input.ps_db() or "observed", "graphml"

    def table_choice():
        return input.ps_tab() or "episodes", input.ps_db() or "observed", input.ps_tfmt() or "csv"

    @render.download_button(filename=lambda: results.filename(*db_choice()))
    def ps_dl():
        yield results.file(*db_choice())

    @render.download_button(filename=lambda: results.filename(*network()))
    def ps_net():
        yield results.file(*network())

    @render.download_button(filename=lambda: results.table_filename(*table_choice()))
    def ps_tdl():
        yield results.table_file(*table_choice())

    # what the guide's texts read (guides.FACTS["ps"])
    return {"sim": sim, "yearly_a": yearly_a, "structure_a": structure_a, "syear": syear,
            "nyear": nyear, "sources_by": sources_by}


def age_middles(A):
    """The middle of each age group of the analyses, in years (the open group's: 2.5 years
    after its start), for a line over age on a true scale."""
    lo, hi = np.asarray(A["AD_Age_Groups"]["Start_Age"], float), \
        np.asarray(A["AD_Age_Groups"]["Stop_Age"], float)
    return np.where(hi > 105, lo + 2.5, (lo + hi) / 2)


def _f(a):
    """Object arrays with None -> floats with NaN."""
    return np.array([np.nan if v is None else v for v in np.asarray(a, dtype=object)], float)
