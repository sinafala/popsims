"""Population Simulators: the projection and the forecast, and SPEHS (one run, or two scenarios),
each observed by a simulated HDSS. Three levels: a section for each simulator (the top bar), its
pages (a row of pills) and their views (card tabs); common.PAGES lists them. Then the Guide (how
to use the app and how the simulators work, guide.py), Settings (save every setting to a file,
and load one: settings.py) and About (authors, licences, this copy).

Run locally:   shiny run app/app.py
Static site:   shinylive export app site --template-params '{"title": "Pop Sims"}'
               (then serve or publish the `site` folder; the title is the browser tab's)
"""

from types import SimpleNamespace

import matplotlib

matplotlib.use("Agg")

import guide  # noqa: E402
import guides  # noqa: E402
import help  # noqa: E402
import inputs  # noqa: E402
import page_inputs  # noqa: E402
import scenarios_tab  # noqa: E402
import settings  # noqa: E402
import spehs_tab  # noqa: E402
from rust import demog  # noqa: E402
from shiny import App, ui  # noqa: E402
from common import (AX_LEFT, AX_RIGHT, CSS, LABELS5, NAV_JS, OB_FOUND, PF, PG,  # noqa: E402
                    PS, WWW, keep_numbers, number, section_pages)
import srv_core  # noqa: E402
import srv_export  # noqa: E402
import srv_inputs  # noqa: E402
import srv_observation  # noqa: E402
import srv_results  # noqa: E402
import surfaces  # noqa: E402
from about import ABOUT  # noqa: E402

# Slider labels for the SVD components (demog::svd; fertility component 1 is fixed)
MORT_LABELS = ["Level (component 1)", "Child vs. adult (component 2)",
               "Young adult vs. old age (component 3)"]
FERT_LABELS = ["Timing (component 2)", "Spread (component 3)"]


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


def source_controls(prefix, kind, help_text):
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


def choice(label, control):
    """A small labelled, bordered group, so two inline radio groups side by side read as two
    choices, not one."""
    return ui.div(ui.span(label, class_="text-muted me-2", style="font-size:0.8rem"), control,
                  class_="d-flex align-items-center border rounded px-2 nudge-choice")


def input_page(prefix, title, controls, nudge_groups, nudge_note, below=None, sex_nudge=True,
               extra_ctrl=None):
    left = ui.card(ui.card_header(title), *controls)
    nudge_ctrl = [choice("Sex", ui.input_radio_buttons(
        f"{prefix}_sex", None, {"both": "Both sexes", "female": "Female", "male": "Male"},
        inline=True))] if sex_nudge else []
    right = ui.card(
        ui.card_header("Schedule: thick line = from the model or file, thin line = after your "
                       "nudges"),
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
    )
    return ui.layout_columns(left, right, col_widths=(3, 9))


# ----------------------------------------------------------------------------- UI

fert_controls = source_controls(
    "fx", "fertility", "Columns: age, fx (births per woman-year), optional srb (it then replaces the "
    "slider below). Ages are "
    "lower bounds of 1- or 5-year groups; ages not listed get zero.") + [
    ui.panel_conditional(
        f"{sliders_shown('fx')} && !input.mystery",
        ui.input_slider("s_tfr", "Total fertility rate (level)", 0.5, 8.0, 3.5, step=0.1),
        ui.input_slider("s_zf2", FERT_LABELS[0], *demog.svd_z_range("fert", 1), 0.0,
                        step=0.1),
        ui.input_slider("s_zf3", FERT_LABELS[1], *demog.svd_z_range("fert", 2), 0.0,
                        step=0.1)),
    # a mystery population has its own fertility, mortality and sex ratio at birth: the
    # sliders would do nothing, so they are hidden while it is on
    # and so does a file with a column srb: the slider is hidden, and a line gives the file's
    ui.panel_conditional(
        "!input.mystery && output.srb_from !== 'file'",
        ui.input_slider("srb", "Sex ratio at birth (males per female)", 1.00, 1.10, 1.05,
                        step=0.005)),
    ui.panel_conditional("!input.mystery && output.srb_from === 'file'",
                         ui.output_ui("srb_note")),
]

mort_controls = source_controls(
    "mx", "mortality", "Columns: age, mx_female, mx_male (deaths per person-year). Ages start "
    "at 0 and are lower bounds of 1- or 5-year groups; the last row is the open group.") + [
    ui.panel_conditional(
        f"{sliders_shown('mx')} && !input.mystery",
        ui.input_slider("s_zm1", MORT_LABELS[0], *demog.svd_z_range("mort", 0), 0.0,
                        step=0.1),
        ui.input_slider("s_zm2", MORT_LABELS[1], *demog.svd_z_range("mort", 1), 0.0,
                        step=0.1),
        ui.input_slider("s_zm3", MORT_LABELS[2], *demog.svd_z_range("mort", 2), 0.0,
                        step=0.1),
        ui.help_text("SVD weights in standard deviations across WPP 2024 country-years.")),
]

mig_controls = source_controls(
    "nu", "migration", "Columns: age, out_female, out_male, in_female, in_male (migrants per "
    "resident person-year). Ages start at 0. A file with net rates (age, nu_female, nu_male) "
    "also works: positive values become in-migration, negative ones out-migration.") + [
    ui.panel_conditional(
        sliders_shown("nu"),
        ui.input_slider("g_out", "Peak out-migration rate (per 1,000 per year)", 0.0, 40.0,
                        15.0, step=0.5),
        ui.input_slider("g_in", "Peak in-migration rate (per 1,000 residents per year)", 0.0,
                        40.0, 15.0, step=0.5),
        ui.input_slider("g_peak", "Age at the labour-migration peak", 15.0, 35.0, 23.0, step=0.5),
        ui.input_slider("g_child", "Child migration at birth (relative to the peak)", 0.0, 1.0, 0.3,
                        step=0.05),
        ui.input_slider("g_ratio", "Female rate as a share of the male rate", 0.5, 1.5, 1.0,
                        step=0.05),
        ui.help_text("Rogers-Castro model schedules with the same age shape. The projection "
                     "and the forecast use the net rate, in minus out; equal rates mean a closed "
                     "population for them. "
                     "SPEHS uses both: people leave at the out-rate, and arrivals "
                     "(returners first, then newcomers) come at the in-rate times the number of "
                     "residents.")),
]

# the section's settings: every page of Projection & forecast uses them, and nothing else does
sidebar = ui.sidebar(
    ui.input_radio_buttons("width", "Age groups and time step", {"5": "5 years", "1": "1 year"},
                           selected="5", inline=True),
    number("years", "Years to project"),
    number("n0", "Initial population size"),
    ui.input_select("init", "Initial age structure",
                    {"stable": "Stable (implied by the rates)",
                     "rect": "Rectangular (equal numbers by age)",
                     "young": "Young (everyone under 10)"}),
    ui.hr(),
    ui.h6("Forecast runs"),
    number("reps", "Number of forecast runs"),
    number("seed", "Random seed"),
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
    ui.hr(),
    ui.output_ui("readout"),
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
                                 number(f"{prefix}_run", "Forecast run shown")),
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
            number("rep_show", "Forecast run to show"),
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
                                 number("sr_run", "Run")),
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
        ui.input_slider("ob_months", "Fieldwork per round (months; at most the time "
                        "between rounds)", 0.5, 12.0, 3.0, step=0.5),
        ui.input_slider("ob_found", "Share found in a round (each round drawn between)", 50, 100,
                        OB_FOUND, step=1, post="%"),
        ui.input_date("ob_start", "Calendar date of year 0", value="2025-01-01"),
        ui.output_ui("ob_run_ui"),
        ui.help_text(
            "Round 0 is the initial census. In every round the team visits everyone on a fixed "
            "route, and finds each person with that round's probability. People are enrolled "
            "the first time they are found. Babies born to women under observation are "
            "registered from birth. Deaths and departures are recorded, with their date, at "
            "the next visit that finds the household (up to 24 rounds later). Observed time "
            "runs from enrollment (or birth) to the last date found alive (or, for a baby, "
            "reported alive by its mother), or to the death or move if it was recorded.")),
    ui.navset_card_tab(
        ui.nav_panel(
            "Lexis diagram",
            ui.layout_columns(
                number("ob_npeople", "People shown"),
                ui.output_ui("ob_window_ui"),
                number("ob_draw", "Sample"),
                col_widths=(3, 6, 3)),
            ui.output_plot("ob_lexis", height="600px")),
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
    col_widths=(3, 9))


def head(tab):
    """The top of a page: its summary, its guided example's button, its help and the guide's
    step."""
    page, topic = guide.WHERE[tab]
    return guides.head(tab, help.panel(tab, page, topic.title), help.summary(tab))

# Projection & forecast: the schedules, the results, an HDSS watching one forecast run, and the
# downloads, all under the section's one sidebar
projection = ui.layout_sidebar(sidebar, section_pages(
    PF,
    ui.nav_panel("Fertility", head("fx"), input_page(
        "fx", "Fertility", fert_controls, inputs.FERT_NUDGE,
        "Each click: ±0.01 births per woman-year.", sex_nudge=False)),
    ui.nav_panel("Mortality", head("mx"), input_page(
        "mx", "Mortality", mort_controls, list(range(inputs.N5)),
        "Each click: death rate ×1.1 or ÷1.1.",
        below=[ui.h6("Life tables used in the projection and the forecast (radix 1)",
                     class_="mt-3"),
               ui.output_ui("lt_table")])),
    ui.nav_panel("Migration", head("nu"), input_page(
        "nu", "Migration", mig_controls, list(range(inputs.N5)),
        "Each click: ±1 migrant per 1,000 per year.",
        extra_ctrl=[choice("Rate", ui.input_radio_buttons("nu_dir", None,
                                                          {"out": "Out", "in": "In"},
                                                          inline=True))])),
    ui.nav_panel("Results", head("res"), results),
    ui.nav_panel("Observation", head("ob"), observation_page),
    ui.nav_panel("Export",
                 ui.p("Download the projection's and the forecast's results, the forecast "
                      "runs' microdata, and what the Observation page's HDSS recorded.",
                      class_="tab-summary mb-2"),
                 ui.output_ui("export_panel"))))

# SPEHS: one run and its HDSS, or two scenarios compared; each page has its own sidebar
spehs = section_pages(
    PS,
    ui.nav_panel("One run", spehs_tab.page(head("ps"))),
    ui.nav_panel("Scenarios", scenarios_tab.page(head("sc"))))

settings_page = settings.page()

app_ui = ui.page_navbar(
    ui.nav_panel(PF, projection),
    ui.nav_panel(PS, spehs),
    # the Guide gives each control's range and starting value as the two sections above have them
    ui.nav_panel(PG, section_pages(
        PG, *guide.panels(page_inputs.read(ui.TagList(projection, spehs, settings_page))))),
    ui.nav_panel("Settings", settings_page),
    ui.nav_panel("About", ui.div(ui.markdown(ABOUT), class_="about-text")),
    title="Population Simulators",
    fillable=False,
    header=ui.TagList(ui.tags.style(CSS + guides.GUIDE_CSS), ui.tags.script(NAV_JS),
                      ui.tags.script(guides.GUIDE_JS), surfaces.head()),
    id="main",
)
# the page's inputs, read once: the guides set them by their kinds and defaults
PAGE = page_inputs.read(app_ui)


# ----------------------------------------------------------------------------- server


def server(input, output, session):
    """The server, in blocks that share their reactives through `ctx` (each in its own
    `srv_*.py`, registered in this order)."""
    ctx = SimpleNamespace()
    keep_numbers(input)          # a number typed out of range goes back to its range
    srv_core.register(input, output, session, ctx)
    srv_inputs.register(input, output, session, ctx)
    srv_results.register(input, output, session, ctx)
    srv_observation.register(input, output, session, ctx)
    ctx.spehs = spehs_tab.server(input, ctx.params, ctx.hidden, ctx.hidden_fig,
                                 ctx.spehs_schedules)
    ctx.scenarios = scenarios_tab.server(input, session, ctx.spehs_schedules)
    srv_export.register(input, output, session, ctx)
    guides.server(input, session, PAGE, ctx)
    settings.server(input, PAGE, ctx)
    guide.server(input)


# www/: the paper (the Guide links to it) and, in the desktop program, Plotly
app = App(app_ui, server, static_assets={"/www": str(WWW)} if WWW.is_dir() else None)
