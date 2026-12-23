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
             "Or choose **My own file** and upload a CSV (columns: age, fx, optional srb).",
             "To change fertility over the projection, set **Over the projection** to "
             "**Changes**: the sliders then give the start, and a line, a curve or a file of "
             "values gives the rest."),
        read=("The thick line is the schedule from the sliders or the file; the thin grey one "
              "is after your nudges, and it is what the projection and the forecast use (the "
              "legend names each line). The line under the plot gives both schedules' TFR, mean "
              "age at childbearing and net reproduction rate (NRR, which also depends on the "
              "Mortality page); the table under it, the rates by age group, ages 10 to 54 "
              "(the model's or the file's, and as used), each group's share of the TFR and the "
              "TFR at its foot (while the page changes, of the step chosen beside its title)."),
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
             "pattern (the three are components 1 to 3 of an SVD of the UN's death rates).",
             "Use ▲▼ under the plot to change one age group by hand (each click multiplies or "
             "divides its rate by 1.1), for both sexes or one.",
             "Or choose **My own file** (columns: age, mx_female, mx_male).",
             "To change mortality over the projection, set **Over the projection** to "
             "**Changes**: the sliders then give the start, and a line, a curve or a file of "
             "values gives the rest."),
        read=("The plot is on a log scale: each grid line is ten times the one below. The "
              "thick lines are the schedule from the sliders or the file, the thinner, paler "
              "ones after your nudges: what the projection and the forecast use. The title gives "
              "life expectancy at birth (e₀) for each sex, from the model and as used; the "
              "probability of dying before age 5 is under the plot. The life table under that "
              "has, by age group, mx (the death rate), qx (the probability of dying in the "
              "group), lx (the share alive at its start, radix 1) and ex (the years still to "
              "live); while the page changes, of the step chosen beside its title."),
        limits=("One set of weights moves both sexes together; to change one sex, use the "
                "nudges or a file. SPEHS does not use this page: it has its own, SPEHS › "
                "Mortality & migration inputs.")),
    "nu": TabHelp(
        what=("Set out- and in-migration rates by age and sex, from a Rogers–Castro model "
              "schedule or your own file. The projection and the forecast use the net rate (in "
              "minus out)."),
        how=("Move the **peak** out- and in-migration rates (per 1,000 a year) and the **age** "
             "of the peak.",
             "Move **Child migration** (how much children move, relative to the peak) and "
             "**Female rate** (women's rate as a share of men's).",
             "Use ▲▼ under the plot to change one age group by hand (±1 per 1,000 a year a "
             "click); **Rate** chooses out or in.",
             "Or upload a CSV of out and in rates, or of net rates.",
             "To change migration over the projection, set **Over the projection** to "
             "**Changes**: the sliders then give the start, and a line, a curve or a file of "
             "values gives the rest."),
        read=("The thick black lines are the net rates, in − out (solid for women, dashed for "
              "men): the only migration the projection and the forecast use (zero at every age "
              "by default, a closed population, as the title then says). In-migration is drawn "
              "above zero and out-migration below it, women in orange and men in blue, with the "
              "rates before your nudges pale behind them once you nudge. The "
              "line under the plot gives the long-run growth rate with and without migration; "
              "the table under it, the rates used by age group and sex, per 1,000 a year, the "
              "net first."),
        limits=("Equal out and in rates (the default) are a closed population for the "
                "projection and the forecast, and the Observation page then has no moves to "
                "record: make the two differ to see some. SPEHS does not use this page: it has "
                "its own, "
                "SPEHS › Mortality & migration inputs.")),
    "res": TabHelp(
        what=("Move the population forward from the three schedules, two ways: the projection "
              "(the cohort-component method, with no chance) and the forecast (the same model "
              "run person by person, with chance, many times). The views show population "
              "size, growth, sex ratio, dependency, rates, age pyramids and rotatable surfaces."),
        how=("In the section's sidebar, set the age groups and step (5 "
             "or 1 years), the years to project (default {years}), the starting size (default "
             "{n0}) and age structure.",
             "Set the number of forecast runs (default {reps}, at most {reps_max}) and the "
             "seed (a number or any text); the runs follow the inputs unless **Re-run when inputs change** is off. A "
             "line above the views says whether they are up to date.",
             "Choose a view. On **Age pyramid**, move the year and show the stable shape; on "
             "the 3D views, drag to rotate.",
             "The **Export** page downloads the results and the runs' microdata; every download "
             "carries the settings that made it and a dictionary of its columns."),
        read=("Black is the projection; blue lines are the forecast runs, the dashed blue "
              "their mean and the band their middle 90% (with 10 runs or more). The projection "
              "is the forecast's expected value, up to its own small approximation (the "
              "Guide's *The forecast*), so the mean of many forecast runs comes close to it."),
        limits=("The rates stay the same over time unless a schedule page is set to "
                "**Changes**. A forecast run stops early if more than "
                "{max_alive} people are alive at once. The microdata (each person's life) are "
                "kept for the first {keep} runs. The forecast's births come at random, with no "
                "pregnancy or recovery after a birth: totals and rates are right, but one "
                "woman's births can be weeks apart. For birth intervals, use SPEHS, which models "
                "pregnancy and recovery.")),
    "ob": TabHelp(
        what=("Watch one forecast run the way a health and demographic surveillance system "
              "(HDSS) or a repeated census would: rounds of visits that find most people, but "
              "not all, and record births, deaths and moves only when they find them. Compare "
              "the record with the complete history."),
        how=("Set the rounds per year (default {ob_rpy}), the months of fieldwork in a round "
             "and the range of the chance of being found in a round.",
             "Choose the forecast run to observe (the forecast must have run). It is the "
             "run of Export's one-run tables too: the two pages share the choice.",
             "Choose a view: the Lexis diagram, coverage, death and fertility rates, one "
             "person's record, or the rounds."),
        read=("Rates are shown three ways: the input, the rate from the complete history "
              "and the rate from the HDSS record alone. On the Lexis diagram, grey is a life "
              "in the area and blue the time observed."),
        limits=("The HDSS here visits people, not households (SPEHS's HDSS visits households). "
                "What people report about their past is taken as fact. The forecast run it "
                "observes can give one woman births weeks apart (the forecast has no "
                "pregnancy); SPEHS's cannot.")),
    "ps": TabHelp(
        what=("Run SPEHS, a simulation of the Gwembe Tonga of Zambia (Clark 2001): every "
              "person, household, marriage, affair, birth, death, move and HIV infection, month "
              "by month, then a simulated HDSS that visits the households. The views compare "
              "the HDSS record with the complete history of what happened."),
        how=("Set the run in the sidebar: the starting population, the years recorded "
             "(default {ps_years}), the seed, HIV at the start and infection from outside "
             "(the same two settings as a scenario's on Scenarios), "
             "and the run's background mortality and migration, which come from SPEHS › "
             "Mortality & migration inputs (the sidebar says what, with a link).",
             "Set the fieldwork, in the sidebar's second group: rounds a year, the chance a "
             "household is found, the serosurvey and verbal autopsies. It re-observes the run "
             "at once, without a new run.",
             "Press **Run SPEHS**. A run of the default size takes a few seconds (longer in the "
             "browser). A run of more than 60 years (up to 200, desktop program only) asks "
             "twice first, and is refused if this computer appears unable to hold it.",
             "Choose a view; the period and age groups of the rates are in the sidebar's third "
             "group. The **Export** view downloads both databases (SPEHR schema), each with the "
             "run's "
             "settings and a dictionary of its tables."),
        read=("Black or grey is the complete history and blue the HDSS record; where the "
              "two are drawn together the complete history is dashed and the record solid. "
              "Orange is women and blue men wherever a figure separates the sexes. "
              "Counts on a date are on 1 January. The HDSS records births, deaths and moves "
              "when it finds them, but not conceptions, affairs or infections."),
        limits=("Fertility comes from the model's coital acts and fecundability (Gwembe "
                "parameters), not from an input schedule. The base population "
                "is in the model's steady state with no HIV, so with HIV the first years change: marriages "
                "break up, and the share married, fertility and household size fall. The "
                "burst of divorces and infections in the first years comes from the "
                "start; the levels after it are the model's result. The rates "
                "are fixed over time (no treatment or prevention yet). The population grows "
                "(it more than doubles in 50 years at the defaults), so a long run grows "
                "large: 200 years of one copy needs about 9 GB of memory.")),
    "sc": TabHelp(
        what=("Compare two SPEHS scenarios, A and B, each run several times with the same "
              "seeds. Set what differs (affairs and marriage; HIV at the start, "
              "transmission and infection from outside) and see the difference by year and "
              "as surfaces by age and year."),
        how=("Set A and B with their sliders (B starts with half A's affairs).",
             "Set what A and B share in the sidebar: the years (default {sc_years}), the "
             "starting population and the runs of each scenario. Both take their background "
             "mortality and migration from SPEHS › Mortality & migration inputs.",
             "Press **Run scenarios**.",
             "Read **By year**, then **Surfaces** (drag to rotate; the panels turn together). "
             "The by-year results can be downloaded."),
        read=("Teal is A and violet B: each line is the mean of the runs and its band their "
              "range. The table gives the end of the record and totals. On the surfaces, B − A "
              "is red where B is higher and blue where it is lower."),
        limits=("More runs make each mean steadier and show more of the range that chance "
                "allows; they take longer. The levers scale the model's parameters; they are "
                "not fitted to data. The model's own transmission per sex act is about ten "
                "times that measured in couples in Rakai, Uganda, and it assumes that couples "
                "with an infected partner separate more from the first month of infection.")),
    "sm": TabHelp(
        what=("Set the background mortality (deaths apart from HIV) and the out- and "
              "in-migration of every SPEHS run: One run and both scenarios take them from "
              "here, and from nowhere else. Nothing on Projection & forecast changes a SPEHS "
              "run."),
        how=("Choose where the mortality comes from: the model's own **Gwembe table** (the "
             "default), the **model**, with sliders of this page's own (**Level**, **Child "
             "vs. adult** and **Young adult vs. old age**, the model of Projection & forecast "
             "› Mortality), or **My own file**.",
             "Choose where the migration comes from: **None**, a closed population; the "
             "**model** (the default), with sliders of this page's own (the model of "
             "Projection & forecast › Migration); or **My own file**.",
             "Run **One run** or **Scenarios**: their sidebars say what they take from here."),
        read=("The death rates are on a log scale, women in orange and men in blue, with life "
              "expectancy at birth in the title; the life tables under the plot give mx, qx, "
              "lx and ex (radix 1), by the Gwembe table's own age groups or by single years. "
              "Migration is drawn in above zero and out below it, and its table gives the "
              "rates per 1,000 a year. In SPEHS each person leaves on their own at the "
              "out-rate, children too; arrivals come at the in-rate times the residents, "
              "former residents of the same sex and age first, then newcomers. So equal rates "
              "do not close the population: people still leave and others arrive."),
        limits=("No nudges, and no change over a run: SPEHS steps by months through one set "
                "of rates. HIV's deaths come on top of these rates.")),
    # a page with Help but no guided example: what it does is downloads (the UI audit, X-12:
    # it had a line and no Help)
    "ex": TabHelp(
        what=("Download the projection's and the forecast's results, the forecast runs' "
              "microdata, and what the Observation page's HDSS recorded. Every file carries the "
              "settings that made it and a dictionary of its columns."),
        how=("Run the forecast: the page's choices appear once it has run.",
             "In **Tables**, choose **What to export**: every table of the projection and the "
             "forecast at once, one of them, or a table of one forecast run; and the "
             "**Format** (CSV, Excel, fixed-width text or JSON).",
             "In **One forecast run**, choose the run of the one-run tables and of the SPEHR "
             "database (one of the first {keep}; the run Observation watches: the two pages "
             "share it).",
             "Press the download button."),
        read=("The tables made from the inputs (the projection's, the schedules, the life "
              "tables) follow the inputs as they are now; the forecast's are those of its last "
              "run. The life tables have a block of rows for each change of mortality over "
              "the projection."),
        limits=("With a mystery population hidden, the input schedules and the life tables "
                "are not offered. Only the first {keep} forecast runs keep their microdata.")),
}

#: pages with Help and no guided example
HELP_ONLY = ("ex",)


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


def panel(tab, guide_page, guide_topic, topic_key):
    """The page's whole help, folded, with a link to the Guide's topic on the page (`guide_topic`
    on the Guide's page `guide_page`, its section's id `gd-{topic_key}`: common.NAV_JS opens the
    Guide there)."""
    h = HELP[tab]
    # what the page does, after the first sentence: the page's summary line, just above the
    # Help, already says it (the UI audit, X-8: it was there twice)
    more = fill(h.what)[len(summary(tab)):].strip()
    body = ui.div(
        # all four as Markdown: until 2026-12-09 only `how` was, so the **bold** in other
        # texts showed its asterisks
        *([ui.h6("What this page does"), ui.markdown(more)] if more else []),
        ui.h6("How to use it"), ui.tags.ol(*[ui.tags.li(ui.markdown(fill(s))) for s in h.how]),
        ui.h6("How to read the results"), ui.markdown(fill(h.read)),
        ui.h6("Limits"), ui.markdown(fill(h.limits)),
        ui.p(ui.em("More, with every control and view of this page: "),
             ui.tags.a(f"{where(PG, guide_page)}, \u201c{guide_topic}\u201d",
                       href=f"#gd-{topic_key}", id=f"h_{tab}_guide"),
             ui.em("." if tab in HELP_ONLY else
                   ". A guided example replaces the settings it uses (its first step says "
                   "which); leaving it keeps the last step's settings.")),
        class_="small")
    return ui.accordion(
        ui.accordion_panel("Help: what this page does, how to use it, its limits", body,
                           value="help"),
        open=False, class_="mb-2")
