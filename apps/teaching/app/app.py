"""popsims (Population Simulators): the projection and the forecast, and SPEHS (one run, or two scenarios),
each observed by a simulated HDSS. Three levels: a section for each simulator (the top bar), its
pages (a row of pills) and their views (card tabs); common.PAGES lists them. Then the Guide (how
to use the app and how the simulators work, guide.py), Save & load (save every setting to a file,
and load one: settings.py) and About (authors, licences, this copy).

Run locally:   shiny run app/app.py
Static site:   shinylive export app site --template-params '{"title": "popsims (Population Simulators)"}'
               (then serve or publish the `site` folder; the title is the browser tab's)
"""

from types import SimpleNamespace

import matplotlib

matplotlib.use("Agg")

import guide  # noqa: E402
import guide_parts  # noqa: E402
import guides  # noqa: E402
import help  # noqa: E402
from popsims import inputs  # noqa: E402
import knots  # noqa: E402
from popsims import page_inputs  # noqa: E402
from popsims import paths  # noqa: E402
import scenarios_tab  # noqa: E402
import settings  # noqa: E402
import spehs_inputs  # noqa: E402
import spehs_tab  # noqa: E402
from popsims.rust import demog  # noqa: E402
from shiny import App, ui  # noqa: E402
from common import (AX_LEFT, AX_RIGHT, CSS, LABELS5, NAV_JS, OB_FOUND, PF, PG,  # noqa: E402
                    PS, WWW, keep_numbers, number, section_pages,
                    seed_box, seed_notes)
import srv_core  # noqa: E402
import srv_export  # noqa: E402
import srv_inputs  # noqa: E402
import srv_observation  # noqa: E402
import srv_results  # noqa: E402
import surfaces  # noqa: E402
from about import ABOUT  # noqa: E402

# Slider labels for the SVD components (demog::svd; fertility component 1 is fixed). Plain
# names; the component numbers are in the help, the Guide and the paper (the UI audit's
# decision 10, 2026-12-09)
MORT_LABELS = ["Level", "Child vs. adult", "Young adult vs. old age"]
FERT_LABELS = ["Timing", "Spread"]
# The models' sliders that may change over the projection (paths.SERIES): label, lowest,
# highest, starting value, step. Each is on its page twice at most: the value (at the start)
# and the value at the end. SPEHS has sliders of its own (spehs_inputs.py).
MODEL_SLIDERS = {
    "s_tfr": ("Total fertility rate (level)", 0.5, 8.0, 3.5, 0.1),
    "s_zf2": (FERT_LABELS[0], *demog.svd_z_range("fert", 1), 0.0, 0.1),
    "s_zf3": (FERT_LABELS[1], *demog.svd_z_range("fert", 2), 0.0, 0.1),
    "s_zm1": (MORT_LABELS[0], *demog.svd_z_range("mort", 0), 0.0, 0.1),
    "s_zm2": (MORT_LABELS[1], *demog.svd_z_range("mort", 1), 0.0, 0.1),
    "s_zm3": (MORT_LABELS[2], *demog.svd_z_range("mort", 2), 0.0, 0.1),
    "g_out": ("Peak out-migration rate (per 1,000 per year)", 0.0, 40.0, 15.0, 0.5),
    "g_in": ("Peak in-migration rate (per 1,000 residents per year)", 0.0, 40.0, 15.0, 0.5),
}


# a page's controls card beside its plot or views: a quarter of the row on a wide screen, a
# third on a laptop's (at 1,100 px a quarter was some 165 px, "Model / (sliders)" broken over two
# lines: the UI audit, PF-17), the two stacked on a narrow one
CONTROLS_AND_VIEW = {"sm": (12, 12), "lg": (4, 8), "xxl": (3, 9)}


def model_slider(i, id=None, before=""):
    """The slider of model parameter `i`; with `id` and `before`, a copy of it for another
    use ("At the end: …")."""
    label, lo, hi, value, step = MODEL_SLIDERS[i]
    # a copy stands under a heading that says whose it is ("At the end"), so the page does
    # not repeat it; the label's text still does, for the Guide's tables and the settings
    if before:
        label = ui.TagList(ui.span(before, class_="visually-hidden"), label)
    return ui.input_slider(id or i, label, lo, hi, value, step=step)


def nudge_grid(prefix, groups):
    cells = [ui.div(ui.input_action_button(f"{prefix}_up_{i}", "▲",
                                           **{"aria-label": f"Raise ages {LABELS5[i]}"}),
                    ui.div(LABELS5[i], class_="nudge-lab"),
                    ui.input_action_button(f"{prefix}_dn_{i}", "▼",
                                           **{"aria-label": f"Lower ages {LABELS5[i]}"}),
                    class_="nudge-cell") for i in groups]
    return ui.div(*cells, class_="nudge-grid",
                  style=f"grid-template-columns:repeat({len(groups)},minmax(0,1fr));"
                        f"margin-left:{AX_LEFT * 100:.1f}%;margin-right:{(1 - AX_RIGHT) * 100:.1f}%;")


def sliders_shown(prefix):
    """The JavaScript condition for a schedule page's sliders: shown while they make the
    schedule, which is until a file does ("My own file" with a file chosen: the server says so
    in `output.<prefix>_from`, since the browser does not know whether a file is there). Until
    2026-12-08 they were hidden as soon as "My own file" was chosen, though with no file yet
    they still made the schedule."""
    return f"output.{prefix}_from !== 'file'"


def source_controls(prefix, help_text):
    # a mystery population has its own fertility and mortality: while it is on, the controls
    # that would set them (the source, the file, the nudges) are not shown, since they would do
    # nothing (migration stays the student's)
    free = "true" if prefix == "nu" else "!input.mystery"
    return [
        ui.panel_conditional(
            free,
            ui.input_radio_buttons(f"{prefix}_src", "Schedule from",
                                   {"model": "Model (sliders)", "upload": "My own file"},
                                   inline=True)),
        ui.panel_conditional(
            f"input.{prefix}_src === 'upload' && ({free})",
            ui.input_file(f"{prefix}_file", "Upload a CSV", accept=[".csv"]),
            ui.help_text(help_text + " Until a file is chosen, the sliders below make the "
                         "schedule.")),
        ui.panel_conditional(
            "false" if prefix == "nu" else "input.mystery",
            ui.help_text("A mystery population is on (sidebar): its fertility and mortality "
                         "replace this page's, and cannot be changed here.")),
        # a hidden schedule (a mystery population's fertility or mortality, until revealed)
        # has nothing to download
        ui.panel_conditional(
            "true" if prefix == "nu" else "!(input.mystery && !input.reveal)",
            ui.download_button(f"{prefix}_dl", "Download this schedule (CSV)",
                               class_="btn-sm btn-outline-secondary mb-2")),
    ]


def free(prefix):
    """The JavaScript condition for a page's schedule being the student's: always for
    migration; for fertility and mortality, while no mystery population is on."""
    return "true" if prefix == "nu" else "!input.mystery"


def changes_shown(prefix):
    """The JavaScript condition for the page's parameters changing over the projection (the
    server says so in `output.<prefix>_changes`: "Changes" is chosen and the model's sliders
    make the schedule)."""
    return f"output.{prefix}_changes === 'yes'"


def over_time(prefix):
    """Whether the page's model parameters change over the projection (paths.py): the choice,
    shown while the model's sliders make the schedule. It goes above the sliders, which then
    give the values at the start."""
    return [
        ui.panel_conditional(
            f"{sliders_shown(prefix)} && ({free(prefix)})",
            ui.input_radio_buttons(f"{prefix}_time", "Over the projection",
                                   {"same": "Stays the same", "changes": "Changes"},
                                   inline=True)),
        ui.panel_conditional(changes_shown(prefix), ui.h6("At the start", class_="mt-2")),
    ]


def how_it_changes(prefix):
    """How the page's parameters change, shown while they do: the form (a line, a curve, or
    a file of values), the years and the values at the end. (Until 2026-12-09 Mortality and
    Migration had a tab here with SPEHS's own values; SPEHS now has a page of its own.)"""
    ids = [i for i, _ in paths.SERIES[prefix]]
    cols = ", ".join(paths.columns(prefix))
    how = [
        ui.input_select(f"{prefix}_form", "How it changes", paths.FORMS),
        ui.panel_conditional(
            f"input.{prefix}_form !== 'file'",
            ui.input_slider(f"{prefix}_span", "Years of change (from, to)", 0, 300, (10, 50),
                            step=5),
            ui.h6("At the end", class_="mt-2"),
            *[model_slider(i, paths.end_id(i), "At the end: ") for i in ids]),
        ui.panel_conditional(
            f"input.{prefix}_form === 'curve'",
            ui.h6("The curves", class_="mt-2"),
            ui.help_text("Each starts as the straight line. Click on a line to add a knot (three "
                         "at most), drag a knot to move it, double-click it to remove it. The "
                         "dots are the values the steps take."),
            *[knots.editor(i, *MODEL_SLIDERS[i][:3], MODEL_SLIDERS[i][4]) for i in ids]),
        ui.panel_conditional(
            f"input.{prefix}_form === 'file'",
            ui.input_file(f"{prefix}_values", "Upload the values (CSV)", accept=[".csv"]),
            ui.help_text(f"Columns: {cols}. Download the values by step below, change them, "
                         "and upload the file. A row's values hold from its year until the "
                         "next row's. Until a file is chosen, the values stay the start's.")),
        ui.download_button(f"{prefix}_values_dl", "Download the values by step (CSV)",
                           class_="btn-sm btn-outline-secondary my-2"),
        ui.output_ui(f"{prefix}_series_note"),
    ]
    return [ui.panel_conditional(changes_shown(prefix), ui.hr(), *how)]


def choice(label, control):
    """A small labelled, bordered group, so two inline radio groups side by side read as two
    choices, not one."""
    return ui.div(ui.span(label, class_="text-muted me-2", style="font-size:0.8rem"), control,
                  class_="d-flex align-items-center border rounded px-2 nudge-choice")


def input_page(prefix, title, controls, nudge_groups, nudge_note, below=None, sex_nudge=True,
               extra_ctrl=None, plot_title=""):
    left = ui.card(ui.card_header(title), *controls)
    nudge_ctrl = [choice("Sex", ui.input_radio_buttons(
        f"{prefix}_sex", None, {"both": "Both sexes", "female": "Female", "male": "Male"},
        inline=True))] if sex_nudge else []
    right = ui.card(
        # the plot's name; its legend says what each line is (until 2026-12-09 this header
        # said "thick line = from the model or file, thin line = after your nudges", while
        # under Changes thin lines also meant the steps between)
        ui.card_header(plot_title),
        ui.output_plot(f"{prefix}_plot", height="380px"),
        # the nudges do nothing to a mystery population's fertility and mortality: not shown
        ui.panel_conditional(
            "true" if prefix == "nu" else "!input.mystery",
            nudge_grid(prefix, nudge_groups),
            ui.div(ui.span(nudge_note, class_="text-muted me-3", style="font-size:0.8rem"),
                   *(extra_ctrl or []), *nudge_ctrl,
                   ui.input_action_button(f"{prefix}_reset", "Reset nudges",
                                          class_="btn-sm btn-outline-secondary"),
                   class_="d-flex flex-wrap align-items-center gap-2 mt-2")),
        ui.output_ui(f"{prefix}_readout"),
        *(below or []),
        # its own height, whatever the controls' card beside it: a card fills its row, and the
        # plot then grew with the controls (to some 870 px with the curves of a page that
        # changes; Sam, 2026-12-09). tests/test_time_varying.py checks it.
        fill=False,
        class_="plot-card",
    )
    return ui.layout_columns(left, right, col_widths=CONTROLS_AND_VIEW)


def schedule_table(prefix, title, out=None):
    """The table of a page's schedule as it is used, under its plot. While the page changes
    over the projection, a choice beside the title gives the step shown (`<prefix>_step_ui`;
    until 2026-12-09 the table showed the first step's alone, under a title that said
    "used")."""
    return [ui.div(ui.h6(title, class_="mb-0 me-2"), ui.output_ui(f"{prefix}_step_ui"),
                   class_="d-flex flex-wrap align-items-center gap-2 mt-3 mb-2"),
            ui.output_ui(out or f"{prefix}_table")]


# ----------------------------------------------------------------------------- UI

fert_controls = source_controls(
    "fx", "Columns: age, fx (births per woman-year), optional srb (it then replaces the "
    "slider below). Ages are "
    "lower bounds of 1- or 5-year groups; ages not listed get zero.") + [
    # a mystery population has its own fertility, mortality and sex ratio at birth: the
    # sliders would do nothing, so they are hidden while it is on
    # and so does a file with a column srb: the slider is hidden, and a line gives the file's.
    # It sits under the source, above "Over the projection", since it never changes over the
    # projection (until 2026-12-09 it came last, some 2,500 px down under Changes' curves)
    ui.panel_conditional(
        "!input.mystery && output.srb_from !== 'file'",
        ui.input_slider("srb", "Sex ratio at birth (males per female)", 1.00, 1.10, 1.05,
                        step=0.005)),
    ui.panel_conditional("!input.mystery && output.srb_from === 'file'",
                         ui.output_ui("srb_note")),
    ] + over_time("fx") + [
    ui.panel_conditional(
        f"{sliders_shown('fx')} && !input.mystery",
        model_slider("s_tfr"), model_slider("s_zf2"), model_slider("s_zf3")),
    *how_it_changes("fx"),
]

mort_controls = source_controls(
    "mx", "Columns: age, mx_female, mx_male (deaths per person-year). Ages start "
    "at 0 and are lower bounds of 1- or 5-year groups; the last row is the open group.") + \
    over_time("mx") + [
    ui.panel_conditional(
        f"{sliders_shown('mx')} && !input.mystery",
        model_slider("s_zm1"), model_slider("s_zm2"), model_slider("s_zm3"),
        ui.help_text("SVD weights in standard deviations across WPP 2024 country-years.")),
    *how_it_changes("mx"),
]

mig_controls = source_controls(
    "nu", "Columns: age, out_female, out_male, in_female, in_male (migrants per "
    "resident person-year). Ages start at 0. A file with net rates (age, nu_female, nu_male) "
    "also works: positive values become in-migration, negative ones out-migration.") + \
    over_time("nu") + [
    ui.panel_conditional(
        sliders_shown("nu"),
        model_slider("g_out"), model_slider("g_in"),
        *how_it_changes("nu"),
        # the three below shape the schedule, and do not change over the projection
        ui.panel_conditional(changes_shown("nu"), ui.hr(),
                             ui.h6("The age pattern (the same throughout)", class_="mt-2")),
        ui.input_slider("g_peak", "Age at the labour-migration peak", 15.0, 35.0, 23.0, step=0.5),
        ui.input_slider("g_child", "Child migration at birth (relative to the peak)", 0.0, 1.0, 0.3,
                        step=0.05),
        ui.input_slider("g_ratio", "Female rate as a share of the male rate", 0.5, 1.5, 1.0,
                        step=0.05),
        ui.help_text("Rogers-Castro model schedules. Only the net, in − out, moves people in "
                     "the projection and the forecast: equal rates make a closed population. "
                     f"SPEHS has rates of its own, on {spehs_inputs.WHERE}.")),
]

# the section's settings: every page of Projection & forecast uses them, and nothing else does
sidebar = ui.sidebar(
    ui.input_radio_buttons("width", "Age groups and time step", {"5": "5 years", "1": "1 year"},
                           selected="5", inline=True),
    number("years", "Years to project"),
    number("n0", "Initial population size"),
    ui.input_select("init", "Initial age structure",
                    # short enough for the sidebar's box (the UI audit, PF-8: "Stable (implied
                    # by the startin" was cut off); provenance.INIT names them the same
                    {"stable": "Stable (from the rates)", "rect": "Rectangular (equal by age)",
                     "young": "Young (everyone under 10)"}),
    ui.hr(),
    # what the schedules imply, near the top, where it stays in view as the sliders move (the
    # UI audit, PF-8: at the foot it started below the fold)
    ui.output_ui("readout"),
    ui.hr(),
    ui.h6("Forecast runs"),
    number("reps", "Number of forecast runs"),
    seed_box("seed", "Random seed (a number or any text)"),
    ui.input_checkbox("auto", "Re-run when inputs change", True),
    # while the forecast re-runs by itself the button would do nothing: not shown
    ui.panel_conditional(
        "!input.auto",
        ui.input_action_button("run", "Run the forecast", class_="btn-primary")),
    ui.output_ui("stale_note"),
    ui.hr(),
    ui.input_checkbox("mystery", "Mystery population", False),
    ui.panel_conditional(
        "input.mystery",
        ui.input_text("code", "Mystery code", "demo"),
        ui.input_checkbox("reveal", "Reveal fertility and mortality", False)),
    title=PF, width=300, id="pf_sidebar", open="desktop",
)

SURFACE_SOURCES = {"ccpm": "Projection", "mean": "Forecast mean",
                   "run": "One forecast run"}


def surface_page(prefix, title):
    """A Results view of rotatable surfaces (surfaces.py): A and B side by side on one scale,
    their cameras linked, and B − A below."""
    return ui.nav_panel(
        title,
        ui.layout_columns(
            ui.input_select(f"{prefix}_a", "A", SURFACE_SOURCES, selected="ccpm"),
            ui.input_select(f"{prefix}_b", "B", SURFACE_SOURCES, selected="mean"),
            # the run's number matters only while A or B shows one forecast run
            ui.panel_conditional(f"input.{prefix}_a === 'run' || input.{prefix}_b === 'run'",
                                 number(f"{prefix}_run", "Forecast run")),
            ui.input_select(f"{prefix}_sex", "Sex", {"both": "Both sexes", "female": "Female",
                                                     "male": "Male"}),
            col_widths=(3, 3, 3, 3)),
        ui.layout_columns(
            ui.input_checkbox(f"{prefix}_diff", "Show B − A", True),
            ui.input_checkbox(f"{prefix}_coh", "Birth cohorts, every 10 years", False),
            ui.p("Drag to rotate (the panels turn together); scroll to zoom.",
                 class_="text-muted small mt-1"),
            col_widths=(3, 4, 5)),
        ui.layout_columns(surfaces.panel(f"{prefix}_pa"), surfaces.panel(f"{prefix}_pb"),
                          col_widths=(6, 6)),
        ui.panel_conditional(f"input.{prefix}_diff", surfaces.panel(f"{prefix}_pd", 480)))


results = ui.navset_card_tab(
    ui.nav_panel("Population size", ui.output_plot("plot_total", height="430px"),
                 ui.input_checkbox("logy", "Log scale", False), ui.output_ui("total_note")),
    ui.nav_panel("Growth rate", ui.output_plot("plot_growth", height="430px")),
    ui.nav_panel("Sex ratio", ui.output_plot("plot_sexratio", height="430px")),
    ui.nav_panel("Dependency", ui.output_plot("plot_dep", height="430px")),
    ui.nav_panel("Rates",
                 ui.output_plot("plot_rates", height="680px")),
    ui.nav_panel(
        "Age pyramid", ui.output_ui("time_slider"),
        ui.layout_columns(
            number("rep_show", "Forecast run"),
            ui.input_radio_buttons("pyr_scale", "Scale",
                                   {"count": "Counts", "share": "Percent of total"}, inline=True),
            # the stable shape would give a hidden population's rates away
            ui.panel_conditional("!(input.mystery && !input.reveal)",
                                 ui.input_checkbox("show_stable", "Show stable shape", False)),
            col_widths=(4, 4, 4)),
        ui.output_plot("plot_pyramid", height="560px")),
    surface_page("sf", "Population (3D)"),
    surface_page("sp", "Age shares (3D)"),
    ui.nav_panel(
        "Sex ratio by age",
        ui.layout_columns(
            ui.input_select("sr_src", "Show", {"ccpm": "Projection",
                                               "mean": "Forecast mean",
                                               "run": "One forecast run"}),
            # the run number matters only for one stochastic run
            ui.panel_conditional("input.sr_src === 'run'",
                                 number("sr_run", "Forecast run")),
            col_widths=(4, 4)),
        ui.output_ui("heat_sexratio")),
    id="res_tabs",
)

observation_page = ui.layout_columns(
    ui.card(
        ui.card_header("Fieldwork (simulated HDSS or census)"),
        # a note when the run is too large to observe in a browser (common.OB_LIMIT_PY)
        ui.output_ui("ob_refused"),
        number("ob_rpy", "Rounds per year"),
        # short labels, the rules folded (the UI audit, PF-9: labels of three lines and 18
        # lines of rules); one name for the chance a round finds someone (PF-10)
        ui.input_slider("ob_months", "Fieldwork per round (months)", 0.5, 12.0, 3.0, step=0.5),
        ui.input_slider("ob_found", "Chance of being found in a round (a range)", 50, 100,
                        OB_FOUND, step=1, post="%"),
        ui.input_date("ob_start", "Calendar date of year 0", value="2025-01-01"),
        ui.output_ui("ob_run_ui"),
        ui.tags.details(
            ui.tags.summary("How the fieldwork works", class_="small"),
            ui.help_text(
                "Round 0 is the initial census. In every round the team visits everyone on a "
                "fixed route, and finds each person with that round's chance, drawn evenly "
                "from the range. Fieldwork lasts at most the time between rounds. People are "
                "enrolled the first time they are found. Babies born to women under "
                "observation are registered from birth. Deaths and departures are recorded, "
                "with their date, at the next visit that finds the household (up to 24 rounds "
                "later). Observed time runs from enrollment (or birth) to the last date found "
                "alive (or, for a baby, reported alive by its mother), or to the death or move "
                "if it was recorded."))),
    ui.navset_card_tab(
        ui.nav_panel(
            "Lexis diagram",
            ui.layout_columns(
                number("ob_npeople", "People shown"),
                ui.output_ui("ob_window_ui"),
                number("ob_draw", "Sample"),
                col_widths=(3, 6, 3)),
            # the diagram's height follows from its years (lives at 45 degrees)
            ui.div(ui.output_plot("ob_lexis", height="auto", fill=False),
                   class_="lexis-plot")),
        ui.nav_panel("Coverage", ui.output_plot("ob_coverage", height="520px"),
                     ui.output_ui("ob_summary")),
        ui.nav_panel("Death rates", ui.output_plot("ob_mx", height="480px"),
                     ui.output_ui("ob_rates_note")),
        ui.nav_panel("Fertility rates", ui.output_plot("ob_fx", height="420px")),
        ui.nav_panel(
            "One person",
            number("ob_pid", "Person id"),
            ui.output_ui("ob_person")),
        ui.nav_panel("Rounds", ui.output_ui("ob_rounds")),
        id="ob_tabs",
    ),
    col_widths=CONTROLS_AND_VIEW)


def head(tab):
    """The top of a page: its summary, its guided example's button, its help and the guide's
    step."""
    page, topic = guide.WHERE[tab]
    top = guides.head(tab, help.panel(tab, page, topic.title, topic.key), help.summary(tab))
    if tab != "fx":
        return top
    # the app opens on Fertility: a way in for a first visit (Sam's decision 13, 2026-12-09)
    return ui.TagList(ui.p(ui.tags.a("New here? Start here: a first session, step by step",
                                     href="#gd-first", id="start_here"),
                           class_="small mb-1"), top)

def help_head(tab, key):
    """The top of a page with Help but no guided example (help.HELP_ONLY): its summary and its
    Help, which links to the Guide's topic `key`."""
    page, topic = next((name, t) for name, topics in guide.GUIDE.items() for t in topics
                       if t.key == key)
    return ui.div(ui.p(help.summary(tab), class_="mb-2 tab-summary"),
                  help.panel(tab, page, topic.title, topic.key), class_="tab-head")


# Projection & forecast: the schedules, the results, an HDSS watching one forecast run, and the
# downloads, all under the section's one sidebar
projection = ui.layout_sidebar(sidebar, section_pages(
    PF,
    ui.nav_panel("Fertility", head("fx"), input_page(
        "fx", "Fertility", fert_controls, inputs.FERT_NUDGE,
        "Each click: ±0.01 births per woman-year.", sex_nudge=False,
        plot_title="Fertility rates by age of mother",
        below=schedule_table("fx", "Fertility rates used in the projection and the forecast"))),
    ui.nav_panel("Mortality", head("mx"), input_page(
        "mx", "Mortality", mort_controls, list(range(inputs.N5)),
        "Each click: death rate ×1.1 or ÷1.1.", plot_title="Death rates by age and sex",
        below=schedule_table("mx", "Life tables used in the projection and the forecast "
                                   "(radix 1)", out="lt_table"))),
    ui.nav_panel("Migration", head("nu"), input_page(
        "nu", "Migration", mig_controls, list(range(inputs.N5)),
        "Each click: ±1 migrant per 1,000 per year.",
        extra_ctrl=[choice("Rate", ui.input_radio_buttons("nu_dir", None,
                                                          {"out": "Out", "in": "In"},
                                                          inline=True))],
        plot_title="Migration rates by age and sex",
        below=schedule_table("nu", "Migration rates used in the projection and the forecast "
                                   "(per 1,000 a year)"))),
    ui.nav_panel("Results", head("res"), ui.output_ui("res_forecast"), results),
    ui.nav_panel("Observation", head("ob"), ui.output_ui("ob_forecast"), observation_page),
    ui.nav_panel("Export", help_head("ex", "pf-export"), ui.output_ui("export_panel"))),
    # the class lets the main area clip rather than scroll, so a schedule page's plot card can
    # stay in view as the window scrolls (common.CSS, .plot-card)
    class_="pf-layout")

# SPEHS: one run and its HDSS, or two scenarios compared, each page with its own sidebar; and
# SPEHS's own input schedules (it reads nothing of Projection & forecast)
spehs = section_pages(
    PS,
    ui.nav_panel("One run", spehs_tab.page(head("ps"))),
    ui.nav_panel("Scenarios", scenarios_tab.page(head("sc"))),
    ui.nav_panel(spehs_inputs.PAGE, spehs_inputs.page(head("sm"))))

settings_page = settings.page()

app_ui = ui.page_navbar(
    ui.nav_panel(PF, projection),
    ui.nav_panel(PS, spehs),
    # the Guide gives each control's range and starting value as the two sections above have them
    ui.nav_panel(PG, section_pages(
        PG, *guide.panels(page_inputs.read(ui.TagList(projection, spehs, settings_page))))),
    ui.nav_panel("Save & load", settings_page),
    ui.nav_panel("About", ui.div(ui.markdown(ABOUT), class_="about-text")),
    title="popsims (Population Simulators)",
    fillable=False,
    header=ui.TagList(ui.tags.style(CSS + guides.GUIDE_CSS + knots.CSS), ui.tags.script(NAV_JS),
                      ui.tags.script(knots.JS),
                      ui.tags.script(guides.GUIDE_JS), surfaces.head()),
    id="main",
)
# the page's inputs, read once: the guides set them by their kinds and defaults
PAGE = page_inputs.read(app_ui)
PAGE.names = {i: guide_parts.label(i, PAGE) for i in guide_parts.CONTROLS
              if i in PAGE.inputs and not PAGE.inputs[i].label}


# ----------------------------------------------------------------------------- server


def server(input, output, session):
    """The server, in blocks that share their reactives through `ctx` (each in its own
    `srv_*.py`, registered in this order)."""
    ctx = SimpleNamespace(page=PAGE)     # the page's inputs: their ranges and labels
    keep_numbers(input)          # a number typed out of range goes back to its range
    seed_notes(input, output)    # the number a seed's text stands for
    srv_core.register(input, output, session, ctx)
    srv_inputs.register(input, output, session, ctx)
    srv_results.register(input, output, session, ctx)
    srv_observation.register(input, output, session, ctx)
    ctx.spehs_take = spehs_inputs.server(input, output)
    ctx.spehs = spehs_tab.server(input, ctx.spehs_take)
    ctx.scenarios = scenarios_tab.server(input, session, ctx.spehs_take)
    srv_export.register(input, output, session, ctx)
    guides.server(input, session, PAGE, ctx)
    settings.server(input, PAGE, ctx)
    guide.server(input, session)


# www/: the paper (the Guide links to it) and, in the desktop program, Plotly
app = App(app_ui, server, static_assets={"/www": str(WWW)} if WWW.is_dir() else None)
