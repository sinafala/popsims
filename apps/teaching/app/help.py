"""The help of every page with a guide: what it does, how to use it, how to read its results, and
its limits. The texts are here, to edit in one place; the Guide (guide.py) shows the same texts
in its topic on each page, and the page's help links there. A `{name}` in a text is filled
from the app's own constants (`values`): the number boxes' defaults and ranges (common.NUMBERS,
as `{id}`, `{id_min}` and `{id_max}`) and a few others, so that what the help says is what the
app does."""

from dataclasses import dataclass

from shiny import ui

from common import MAX_ALIVE, MAX_KEEP_MICRO, NUMBERS, PG, where


@dataclass(frozen=True)
class TabHelp:
    """One page's help: `what` it does (its first sentence is the page's summary), `how` to use it
    (steps), how to `read` the results, and its `limits`."""

    what: str
    how: tuple
    read: str
    limits: str


#: Every guided page's help, by the guides' keys (guides.TABS)
HELP = {
    "fx": TabHelp(
        what=("Set the fertility schedule: births per woman a year at each age of the mother, "
              "and the sex ratio at birth. The schedule comes from a model with three numbers "
              "(the TFR, timing and spread) or from your own file; the projection and the "
              "forecast both use it."),
        how=("Move **Total fertility rate** to set the level: the children a woman would have "
             "at these rates.",
             "Move **Timing** and **Spread** (components 2 and 3 of an SVD of the UN's "
             "schedules) to change the age pattern.",
             "Use ▲▼ under the plot to change one age group by hand (±0.01 births per woman a "
             "year a click); **Reset nudges** undoes them.",
             "Or choose **My own file** and upload a CSV (columns: age, fx, optional srb)."),
        read=("The solid line is the schedule from the model or the file; the grey one is after "
              "your nudges, and it is what the projection and the forecast use. The line under "
              "the plot gives both schedules' TFR, mean age at childbearing and net reproduction "
              "rate (NRR, which also depends on the Mortality page)."),
        limits=("The model's shapes come from the UN's country-years since 1950, so a very "
                "unusual schedule needs a file or nudges. With **Mystery population** on, the "
                "schedule is hidden. SPEHS makes its own fertility from coital acts and does not "
                "use this page.")),
    "mx": TabHelp(
        what=("Set the mortality schedule: death rates by age and sex, and the life table that "
              "follows from them. The schedule comes from a model with three numbers (level, "
              "child against adult, young adult against old age) or from your own file."),
        how=("Move **Level** to raise or lower mortality at every age.",
             "Move **Child vs. adult** and **Young adult vs. old age** to change the age "
             "pattern.",
             "Use ▲▼ under the plot to change one age group by hand (each click multiplies or "
             "divides its rate by 1.1), for both sexes or one.",
             "Or choose **My own file** (columns: age, mx_female, mx_male)."),
        read=("The plot is on a log scale: each grid line is ten times the one below. Its title "
              "gives life expectancy at birth (e₀) for each sex, from the model and as used. The "
              "life table under it has, by age group, mx (the death rate), qx (the probability "
              "of dying in the group), lx (the share alive at its start, radix 1) and ex (the "
              "years still to live)."),
        limits=("One set of weights moves both sexes together; to change one sex, use the "
                "nudges or a file. SPEHS › One run uses this page's rates only if its "
                "**Background mortality** is set to Projection & forecast › Mortality.")),
    "nu": TabHelp(
        what=("Set out- and in-migration rates by age and sex, from a Rogers–Castro model "
              "schedule or your own file. The projection and the forecast use the net rate (in "
              "minus out); SPEHS uses both."),
        how=("Move the **peak** out- and in-migration rates (per 1,000 a year) and the **age** "
             "of the peak.",
             "Move **Child migration** (how much children move, relative to the peak; in SPEHS each "
             "person moves on their own, children too) and **Female rate** "
             "(women's rate as a share of men's).",
             "Use ▲▼ under the plot to change one age group by hand (±1 per 1,000 a year a "
             "click); **Rate** chooses out or in.",
             "Or upload a CSV of out and in rates, or of net rates."),
        read=("In-migration is drawn above zero and out-migration below it; the black lines are "
              "the net rates. The line under the plot gives the long-run growth rate with and "
              "without migration."),
        limits=("Equal out and in rates (the default) are a closed population for the "
                "projection and the forecast, but not for SPEHS, where people still leave and "
                "others arrive.")),
    "res": TabHelp(
        what=("Move the population forward from the three schedules, two ways: the projection "
              "(the cohort-component method, with no chance) and the forecast (the same model "
              "run person by person, with chance, many times). The views show population "
              "size, growth, sex ratio, dependency, rates, age pyramids and rotatable surfaces."),
        how=("In the section's sidebar, set the age groups and step (5 "
             "or 1 years), the years to project (default {years}), the starting size (default "
             "{n0}) and age structure.",
             "Set the number of forecast runs (default {reps}, at most {reps_max}) and the "
             "seed; the runs follow the inputs unless **Re-run when inputs change** is off.",
             "Choose a view. On **Age pyramid**, move the year and show the stable shape; on "
             "the 3D views, drag to rotate.",
             "The **Export** page downloads the results and the runs' microdata; every download "
             "carries the settings that made it and a dictionary of its columns."),
        read=("Black is the projection; blue lines are the forecast runs, the dashed blue "
              "their mean and the band their middle 90% (with 10 runs or more). The projection "
              "is exactly the expected value of the forecast, so the mean of many forecast runs "
              "comes close to it."),
        limits=("The rates are fixed over time. A forecast run stops early if more than "
                "{max_alive} people are alive at once. The microdata (each person's life) are "
                "kept for the first {keep} runs. The forecast draws births independently, with "
                "no pregnancy or recovery after a birth: totals and rates are right, but one "
                "woman's births can be weeks apart. For birth intervals, use SPEHS, which models "
                "pregnancy and recovery.")),
    "ob": TabHelp(
        what=("Watch one forecast run the way a health and demographic surveillance system "
              "(HDSS) or a repeated census would: rounds of visits that find most people, but "
              "not all, and record births, deaths and moves only when they find them. Compare "
              "the record with the complete history."),
        how=("Set the rounds per year (default {ob_rpy}), the months of fieldwork in a round "
             "and the range of the share found in a round.",
             "Choose the forecast run to observe (the forecast must have run). It is the "
             "run of Export's one-run tables too: the two pages share the choice.",
             "Choose a view: the Lexis diagram, coverage, death and fertility rates, one "
             "person's record, or the rounds."),
        read=("Rates are shown three ways: the input, the rate from the complete history "
              "(truth) and the rate from the record alone. On the Lexis diagram, grey is a life "
              "in the area and blue the time observed."),
        limits=("The HDSS here visits people, not households (SPEHS's HDSS visits households). "
                "What people report about their past is taken as fact. The forecast run it "
                "observes can give one woman births weeks apart (the forecast has no "
                "pregnancy); SPEHS's cannot.")),
    "ps": TabHelp(
        what=("Run SPEHS, a simulation of the Gwembe Tonga of Zambia (Clark 2001): every "
              "person, household, marriage, affair, birth, death, move and HIV infection, month "
              "by month, then a simulated HDSS that visits the households. The views compare "
              "what the HDSS recorded with what happened."),
        how=("Set the run in the sidebar: the starting population, the years recorded "
             "(default {ps_years}), the seed, HIV at the start and infection from outside "
             "(the same two settings as a scenario's on Scenarios), "
             "and whether mortality and migration come from Projection & forecast's pages.",
             "Set the fieldwork: rounds a year, the share of households found, the serosurvey "
             "and verbal autopsies.",
             "Press **Run SPEHS**. A run of the default size takes a few seconds (longer in the "
             "browser).",
             "Choose a view; the period and age groups of the rates are at the foot of the "
             "sidebar. The **Export** view downloads both databases (SPEHR schema), each with the "
             "run's "
             "settings and a dictionary of its tables."),
        read=("Black or grey is the complete history (truth) and blue what the HDSS recorded; "
              "where a figure separates women (orange) and men (blue), the complete history is "
              "the dashed line and the record the solid one. "
              "Counts on a date are on 1 January. The HDSS records births, deaths and moves "
              "when it finds them, but not conceptions, affairs or infections."),
        limits=("Fertility comes from the model's coital acts and fecundability (Gwembe "
                "parameters), not from Projection & forecast › Fertility. The base population "
                "is in the model's steady state with no HIV, so with HIV the first years change: marriages "
                "break up, and the share married, fertility and household size fall. That is "
                "the model's result, not a quirk of the start. The rates "
                "are fixed over time (no treatment or prevention yet).")),
    "sc": TabHelp(
        what=("Compare two SPEHS scenarios, A and B, each run several times with the same "
              "seeds. Set what differs (affairs and marriage; HIV at the start, "
              "transmission and infection from outside) and see the difference by year and "
              "as surfaces by age and year."),
        how=("Set A and B with their sliders (B starts with half A's affairs).",
             "Set what A and B share in the sidebar: the years (default {sc_years}), the "
             "starting population, the runs of each scenario and migration.",
             "Press **Run scenarios**.",
             "Read **By year**, then **Surfaces** (drag to rotate; the panels turn together). "
             "The by-year results can be downloaded."),
        read=("Blue is A and orange B: each line is the mean of the runs and its band their "
              "range. The table gives the end of the record and totals. On the surfaces, B − A "
              "is red where B is higher and blue where it is lower."),
        limits=("More runs narrow the bands of chance but take longer. The levers scale the "
                "model's parameters; they are not fitted to data.")),
}


def values():
    """The numbers the texts name: each number box's default, smallest and largest value, and
    the app's limits."""
    out = {"max_alive": f"{MAX_ALIVE:,}", "keep": str(MAX_KEEP_MICRO)}
    for k, (lo, hi, default, _step) in NUMBERS.items():
        out |= {k: f"{default:,}", f"{k}_min": f"{lo:,}", f"{k}_max": f"{hi:,}"}
    return out


def fill(text):
    return text.format_map(values())


def summary(tab):
    """The page's first sentence of what it does."""
    text = fill(HELP[tab].what)
    end = text.find(". ")
    return text if end < 0 else text[:end + 1]


def panel(tab, guide_page, guide_topic):
    """The page's whole help, folded, with a link to the Guide's topic on the page (`guide_topic`
    on the Guide's page `guide_page`)."""
    h = HELP[tab]
    body = ui.div(
        ui.h6("What this page does"), ui.p(fill(h.what)),
        ui.h6("How to use it"), ui.tags.ol(*[ui.tags.li(ui.markdown(fill(s))) for s in h.how]),
        ui.h6("How to read the results"), ui.p(fill(h.read)),
        ui.h6("Limits"), ui.p(fill(h.limits)),
        ui.p(ui.em("More, with every control and view of this page: "),
             ui.input_action_link(f"h_{tab}_guide", f"{where(PG, guide_page)}, "
                                                    f"\u201c{guide_topic}\u201d"),
             ui.em(". A guided example sets the inputs it uses, on this page and the others, "
                   "and clears the ▲▼ nudges; leaving it keeps the last step's settings.")),
        class_="small")
    return ui.accordion(
        ui.accordion_panel("Help: what this page does, how to use it, its limits", body,
                           value="help"),
        open=False, class_="mb-2")
