"""The Guide's reference tables: every control, every view and every download of the app, each
with what it does or shows (guide.py puts them into its topics).

- CONTROLS: one entry per input, by its id: what the control does. Its label, its range, its
  choices and its starting value are not written here: `controls` reads them from the app's own
  page (page_inputs), so the Guide cannot name a control, or give it a range, that the app does
  not have. Three kinds of entry carry their own `label` and `values`, in words: an input the
  server draws later (it depends on the run: a year to show, a run to observe), which is not on
  the page at the start; an input the app shows with no label; and the ▲▼ buttons, of which
  there are many.
- GROUPS: the controls of each part of the app outside its views, in the order the app shows them.
- VIEWS: every view (card tab) of every page, by the navset's id, in the app's order, with the
  controls inside it.
- DOWNLOADS: every download button, by section.

tests/test_guide.py checks that every input and view of the app is here once, and nothing that
the app does not have."""

from dataclasses import dataclass

from popsims import paths
import spehs_inputs
from common import PS, where


@dataclass(frozen=True)
class Control:
    """One control: `what` it does. `label` and `values` (in words) only where the app's page
    cannot give them (see above). `pair`: the id of the same control in scenario B, for a lever
    (the two are one row of the table)."""

    what: str
    label: str | None = None
    values: str | None = None
    pair: str | None = None


@dataclass(frozen=True)
class View:
    """One view of a page: its `name` (the tab's title), `what` it shows and how to read it, and
    the ids of the `controls` inside it."""

    name: str
    what: str
    controls: tuple = ()


_BUTTON = "A button"


def _view(page, view):
    return f"{where(PS, page)} › {view}"

_NUDGES = "A pair of buttons under each five-year age group"
_AFTER_RUN = "appears after a run"


def _surface(what_z):
    """The controls of a view of three surfaces (Population (3D), Age shares (3D))."""
    return {
        "a": Control(f"What the left surface (A) shows: {what_z} from the projection, from the "
                     "mean of the forecast runs, or from one run."),
        "b": Control("The same for the right surface (B). A and B share one vertical scale."),
        "run": Control("The run, shown while A or B is one forecast run. It goes up to the "
                       "number of runs made. Results' four views share it: choosing a run in one chooses it in all."),
        "sex": Control("Which people the surfaces count."),
        "diff": Control("Shows the third surface, B − A: red where B is higher, blue where it "
                        "is lower."),
        "coh": Control("Draws black lines along the surface for the people born every tenth "
                       "year: a birth cohort ages one year a year, so it runs diagonally."),
    }


CONTROLS = {
    # ------------------------------------------------- Projection & forecast: the sidebar
    "width": Control("The width n of the age groups and of a step, for the projection and the "
                     "forecast alike. With 1 year the schedules, pyramids and surfaces are in "
                     "single years, and a run takes five times the steps. SPEHS does not use "
                     "it."),
    "years": Control("How far the projection and the forecast go. The number of steps is the "
                     "years divided by n, rounded."),
    "n0": Control("The people at the start, both sexes together: whole people, shared out "
                  "over age and sex by the initial age structure. Small populations show "
                  "chance best; large ones follow the projection closely."),
    "init": Control("How the starting population is spread over age. **Stable** is the age "
                    "structure the three schedules lead to in the long run, so the population "
                    "grows at its long-run rate from the first step. **Rectangular** and "
                    "**Young** start far from it, to show how a population converges and what "
                    "momentum does."),
    "reps": Control("How many times the forecast is run. With 2 or more, Results draws their "
                    "mean; with 10 or more, the band of the middle 90% of runs."),
    "seed": Control("The start of the forecast's random numbers: a number or any text, such "
                    "as a phrase or an email address. The same seed and settings give the "
                    "same runs. A text's number is shown under the box.",
                    values="Any text; starts at 1"),
    "auto": Control("On: the forecast runs again after every change. Off: it runs only when "
                    "you press the button, and a yellow note says when its results are older "
                    "than the inputs (useful with large populations, where a run takes a "
                    "while). The projection always follows every change at once."),
    "run": Control("Runs the forecast now, with the settings as they are. Shown only while "
                   "“Re-run when inputs change” is off: while it is on, the forecast is "
                   "always that of the settings as they are."),
    "mystery": Control("Replaces the Fertility and Mortality pages' schedules by those of a "
                       "real country and year from the UN's estimates, and the sex ratio "
                       "at birth by a value between 1.03 and 1.07 that the code fixes, "
                       "hidden: their plots, the sliders and every measure that would give "
                       "them away are not shown. Work out the fertility and "
                       "mortality from the Results and Observation pages, then reveal them. "
                       "Migration stays yours to set."),
    "code": Control("Any word or number: the same code always picks the same country-year, so "
                    "a class can work on one population. Shown when Mystery population is on."),
    "reveal": Control("A tick box, shown when Mystery population is on: ticked, it shows the "
                      "mystery population's schedules and measures, and names its country and "
                      "year in the sidebar's readout. Typing another code, or turning Mystery "
                      "population off and on, unticks it: each population starts hidden."),
    # ------------------------------------------------- Fertility
    "fx_src": Control("Where the fertility schedule comes from: the model's sliders, or a CSV "
                      "file of your own."),
    "fx_file": Control("The file, when the schedule is from your own file. Columns: `age`, "
                       "`fx` (births per woman-year) and, if you wish, `srb`, which then "
                       "replaces the slider (the slider goes, and a line gives the file's "
                       "value). Ages are the lower bounds of 1- or 5-year groups; ages not "
                       "listed get zero. Until a file is chosen the sliders make the schedule, "
                       "and stay on the page; once a file does, they go."),
    "s_tfr": Control("The level: the children a woman would have if she lived through the "
                     "childbearing ages at these rates. The schedule's shape is scaled to it."),
    "s_zf2": Control("Earlier or later childbearing: positive values move births to older "
                     "ages. The weight on the second SVD component of the UN's schedules, in "
                     "standard deviations across its country-years."),
    "s_zf3": Control("Childbearing concentrated in a few ages or spread over many: positive "
                     "values spread it out around age 29. The weight on the third component."),
    "srb": Control("Boys born per girl. The share of births that are boys is srb/(1 + srb): "
                   "51.2% at 1.05."),
    "fx_nudge": Control("Raise or lower one five-year age group's rate by 0.01 births per "
                        "woman-year a click (ages 10–14 to 50–54; a rate cannot go below 0). "
                        "The grey line is the result, and what the projection and the "
                        "forecast use.", label="▲ and ▼ under the plot", values=_NUDGES),
    "fx_reset": Control("Undoes every nudge on this page."),
    # ------------------------------------------------- Mortality
    "mx_src": Control("Where the death rates come from: the model's sliders, or a CSV file of "
                      "your own."),
    "mx_file": Control("The file. Columns: `age`, `mx_female`, `mx_male` (deaths per "
                       "person-year, above zero). Ages start at 0 and are the lower bounds of "
                       "1- or 5-year groups; the last row is the open group."),
    "s_zm1": Control("Mortality at every age, both sexes: **higher values are lower death "
                     "rates and a longer life**. The weight on the first SVD component of the "
                     "UN's death rates, in standard deviations across its country-years; 0 is "
                     "their average."),
    "s_zm2": Control("Shifts deaths between childhood and adult ages at a given level: "
                     "positive values raise death rates at ages 1–4. The weight on the second "
                     "component."),
    "s_zm3": Control("Shifts deaths between young adults and the old: positive values widen "
                     "men's excess over women at ages 20–39 (a young-adult hump, as with "
                     "violence or accidents). The weight on the third component."),
    "mx_nudge": Control("Multiply or divide one five-year age group's death rate by 1.1 a "
                        "click, for the sex chosen beside them (at most 40 clicks either "
                        "way).", label="▲ and ▼ under the plot", values=_NUDGES),
    "mx_sex": Control("Which sex the ▲▼ buttons change.", label="Sex (beside the ▲▼ buttons)"),
    "mx_reset": Control("Undoes every nudge on this page."),
    # ------------------------------------------------- Migration
    "nu_src": Control("Where the rates come from: the model's sliders, or a CSV file of your "
                      "own."),
    "nu_file": Control("The file. Columns: `age`, `out_female`, `out_male`, `in_female`, "
                       "`in_male` (migrants per resident person-year), ages from 0. A file of "
                       "net rates (`age`, `nu_female`, `nu_male`) also works: positive values "
                       "become in-migration and negative ones out-migration."),
    "g_out": Control("The out-migration rate of men at the peak age; the rest of the schedule "
                     "is scaled to it. In 5-year groups the largest group's rate is a little "
                     "lower (13.8 per 1,000 at 15), because the group averages over its "
                     "ages."),
    "g_in": Control("The same for in-migration, per resident. Equal out and in rates (the "
                    "start) are a closed population for the projection and the forecast."),
    "g_peak": Control("The age at which the schedule's labour-force peak falls."),
    "g_child": Control("How much young children move: the height at birth of the schedule's "
                       "childhood part, as a share of its labour-force peak; that part "
                       "falls by about a tenth with each year of age."),
    "g_ratio": Control("Women's rates, at every age, as a multiple of men's."),
    "nu_nudge": Control("Raise or lower one five-year age group's rate by 1 per 1,000 a year a "
                        "click, for the rate and the sex chosen beside them (not below 0).",
                        label="▲ and ▼ under the plot", values=_NUDGES),
    "nu_dir": Control("Which rate the ▲▼ buttons change.", label="Rate (beside the ▲▼ buttons)"),
    "nu_sex": Control("Which sex the ▲▼ buttons change.", label="Sex (beside the ▲▼ buttons)"),
    "nu_reset": Control("Undoes every nudge on this page, out and in."),
    # ------------------------------------------------- Results
    "logy": Control("Draws the vertical axis on a log scale, on which steady growth is a "
                    "straight line."),
    "t_show": Control("The year the pyramid shows. The play button steps through the years.",
                      label="Year", values="From 0 to the last year, in steps of n; starts at "
                                           "the last year"),
    "rep_show": Control("Which forecast run's bars are drawn. It goes up to the number of "
                        "runs made. Results' four views share it: choosing a run in one chooses it in all."),
    "pyr_scale": Control("Bars as numbers of people, or as shares of the whole population "
                         "(which lets a small run be compared with the projection)."),
    "show_stable": Control("Adds the stable age structure the schedules lead to (a dotted "
                           "outline). Not offered while a mystery population is hidden."),
    **{f"sf_{k}": c for k, c in _surface("people by age and year").items()},
    **{f"sp_{k}": c for k, c in _surface("each age group's share of that year's population")
       .items()},
    "sr_src": Control("Whose sex ratios the map shows."),
    "sr_run": Control("The run, shown when the map is of one forecast run. It goes up to "
                      "the number of runs made. Results' four views share it: choosing a run in one chooses it in all."),
    # ------------------------------------------------- Observation
    "ob_rpy": Control("How often the team comes round. A round starts every 1/(rounds per "
                      "year) years; 1 is an annual round, 4 a quarterly one."),
    "ob_months": Control("How long the team takes to visit everyone in a round. Each person's "
                         "visit day is at a fixed place within it, the same every round."),
    "ob_found": Control("Each round draws its own chance of being found evenly between the "
                        "two ends of the range; at each visit a person living here is then "
                        "found with that chance. Lower it to see what a poorer fieldwork loses."),
    "ob_start": Control("Turns years since the start into calendar dates, in the views, the "
                        "one-run downloads and the databases. It changes no result."),
    "ob_run": Control("Which forecast run is observed. Each run has its own event dates and "
                      "its own fieldwork. It is the run the Export page's one-run tables and "
                      "database hold: choosing a run on either page chooses it on both.",
                      label="Forecast run",
                      values="Run 1 to the last run whose person records were kept (at most "
                             "20); starts at Run 1"),
    "ob_npeople": Control("How many people's lives are drawn: a random sample of those who "
                          "lived in the area in the years shown."),
    "ob_window": Control("The years the diagram covers.", label="Years shown",
                         values="A range within the run's years; starts at 0 to 20 (or the "
                                "run's last year, if earlier)"),
    "ob_draw": Control("Draws another random sample of people: each number gives a different "
                       "one, and the same number the same one again."),
    "ob_pid": Control("The person whose life and record are listed. Ids start at 0; the "
                      "Lexis diagram and the downloads give them."),
    # ------------------------------------------------- Projection & forecast: Export
    "ex_data": Control("Which table to download, in two groups: the projection and the "
                       "forecast (every table at once, or one), and the tables of one forecast "
                       "run, the run chosen in the **One forecast run** card beside it.",
                       label="What to export",
                       values="15 choices in two groups; starts at “Every table of the "
                              "projection and the forecast, at once”"),
    "ex_fmt": Control("The file's form. CSV and text come in a zip with a README.txt.",
                      label="Format", values="CSV; Excel (.xlsx); Fixed-width text; JSON. "
                                             "Starts at: CSV"),
    "ex_run": Control("The run of a one-run table, and of the SPEHR database: the run the "
                      "Observation page observes. Choosing a run on either page chooses it on "
                      "both.",
                      label="Forecast run",
                      values="Run 1 to the last run whose person records were kept (at most "
                             "20)"),
    "ex_spehr_db": Control("Which database of the run to download: the record of the "
                           "Observation page's HDSS, the complete history of what happened, "
                           "or both.", label="Database",
                           values="HDSS record; Complete history; Both. Starts at: HDSS record"),
    "ex_spehr_fmt": Control("The database's form.", label="Format (of the database)",
                            values="DuckDB database; CSV (a zip of tables); JSON. Starts at: "
                                   "DuckDB database"),
    # ------------------------------------------------- SPEHS: One run, the sidebar
    "ps_run": Control("Runs the simulation with the settings of the group This run. Nothing is "
                      "simulated until you press it, and the views keep the last run until you "
                      "press it again (a yellow note says when the settings have changed since)."),
    "ps_scale": Control("The size of the population at the start: whole copies of the base "
                        "population. Copies are separate people, who can marry across copies. "
                        "More copies give steadier rates and a longer run. They also change "
                        "migration: in a larger population more of those who arrive are "
                        "returners, and fewer people are away (see the Guide, Households and "
                        "migration)."),
    "ps_years": Control("How long the simulation runs, and so how long the HDSS's record is: "
                        "up to 200 years in the desktop program (more than 60 only after two "
                        "warnings, and only if the computer appears able to hold the run), up "
                        "to 30 in the browser."),
    "ps_seed": Control("The start of the simulation's random numbers: a number or any text, "
                       "such as a phrase or an email address. The fieldwork has random "
                       "numbers of its own, made from this seed.",
                       values="Any text; starts at 1"),
    "ps_seedprev": Control("The percentage of residents aged 15–49 who are HIV-positive when "
                           "the record starts. Each is infected by chance with this "
                           "probability on average, so the share that results is close to it, "
                           "not equal. Who they are, by sex and age, and how long they have been "
                           "infected are like the infected people of the model's own epidemic "
                           "once it has settled: few teenagers, most people in their late 20s "
                           "and 30s, infected for about 4 years on average. 0 starts with no HIV. "
                           "The same setting as a scenario's lever on Scenarios."),
    "ps_outside": Control("The monthly probability of infection from outside the population, "
                          "per 10,000 people aged 15–48 who are not infected (the model's is "
                          "1.5, about 1.8 per 1,000 a year). 0 leaves only the infections "
                          "present at the start and those that spread from them; with 0 here "
                          "and no HIV at the start, there is no HIV at all. The same setting, "
                          "in the same unit, as a scenario's lever on Scenarios."),
    # ------------------------------------------------- SPEHS: the HDSS's fieldwork
    "ps_rpy": Control("How often the team visits every household."),
    "ps_months": Control("How long the team takes to visit every household in a round. Each "
                         "household's visit day is at a fixed place within it."),
    "ps_found": Control("Each round draws its own chance of being found evenly between the "
                        "two ends of the range. A household is found with that chance: everyone in a "
                        "household that is found is seen, and nobody in one that is missed."),
    "ps_start": Control("Turns months since the start into calendar dates, in both databases "
                        "and in the names of the periods. With a date other than 1 January "
                        "the first and last calendar years are part-years, and Overview and the "
                        "year-by-year table count the population on that day of each year; "
                        "Structure and Partnerships count on 1 January (in the first year, on "
                        "the day the record starts)."),
    "ps_sero": Control("A serosurvey in every k-th round: residents aged 15–49 who are found "
                       "are offered an HIV test. With 2 rounds a year and k = 2, once a year. "
                       "0 means no serosurvey, and so no HIV data at all in the record."),
    "ps_consent": Control("The probability that a person offered a test accepts it, each "
                          "time it is offered. Shown while there is a serosurvey."),
    "ps_va": Control("The probability that a recorded death gets a verbal autopsy (an "
                     "interview with the household about the death, to judge its cause). 0 "
                     "means none are done."),
    "ps_va_sens": Control("The probability that a verbal autopsy of an AIDS death calls it "
                          "AIDS. Shown while verbal autopsies are done."),
    "ps_va_spec": Control("The probability that a verbal autopsy of another death calls it "
                          "“other”. Below 100%, some other deaths are called AIDS. Shown while "
                          "verbal autopsies are done."),
    # ------------------------------------------------- SPEHS: analysis periods and ages
    "ps_period": Control("The calendar periods of the rates (SPEHR's AD_Time_Intervals): the "
                         "whole record as one period, or 5-year or 1-year periods. It changes the HIV view's first figure, "
                         "the Rates view's first figure and its event-rate plot, and the "
                         "tables in the Export view's downloads. The by-year figures always "
                         "use 1-year periods."),
    "ps_ages": Control("The age groups of the same figures and tables (SPEHR's "
                       "AD_Age_Groups): 0, 1–4 and then 5-year "
                       "groups to 100+ (22 groups); 5-year groups (21); or single years "
                       "(101)."),
    "ps_tsel": Control("Which of the periods the figures show. Shown after a run, when there "
                       "is more than one.",
                       label="Period shown",
                       values=f"The record's periods, such as 2025-2029; {_AFTER_RUN}; "
                              "starts at the first"),
    # ------------------------------------------------- SPEHS: One run, the views
    "ps_ytab": Control("Whether the year-by-year table gives the complete history or the "
                       "HDSS record.", label="The choice above the year-by-year table"),
    "ps_syear": Control("The year whose population the pyramids and the household sizes "
                        "show. It is also the year of Partnerships' proportions married: "
                        "choosing a year in either view chooses it in both.",
                        label="Year (the counts are on 1 January)",
                        values=f"The record's calendar years; {_AFTER_RUN}; starts at the "
                               "middle one"),
    "ps_nyear": Control("The year of the proportions married by age: the year chosen on "
                        "Structure, and choosing one here chooses it there.",
                        label="Marital status on 1 January of",
                        values=f"The record's calendar years; {_AFTER_RUN}; starts at the "
                               "middle one"),
    "ps_npeople": Control("How many people's lives are drawn."),
    "ps_window": Control("The calendar years the diagram covers.", label="Years shown",
                         values=f"A range of calendar years within the record; {_AFTER_RUN}; "
                                "starts at the whole record"),
    "ps_draw": Control("Draws another random sample of people."),
    "ps_movers": Control("Off (the default): the sample is drawn from everyone, the "
                         "representative picture. On: only from people who left the area at "
                         "some time, so that every line shows how the record handles a move; "
                         "the title then says so."),
    "ps_kind": Control("The kind of event whose rates by age the last figure shows: every "
                       "kind in either database (marriage, separation, affair, birth, "
                       "conception, pregnancy loss, death by cause, HIV infection, in- and "
                       "out-migration).", label="Rate of (A_Time_Sex_Age_Event_Rates)",
                       values=f"The kinds of event; {_AFTER_RUN}; starts at Marriage"),
    "ps_pid": Control("The person whose intervals and events are listed: the person "
                      "Networks draws, and a key typed in either view goes to both. After "
                      "each run it is set to a person whose drawings on Networks are readable "
                      "(a few partners, an infection if there is one)."),
    "ps_gpid": Control("The person whose family, partners and chain of infection are drawn: "
                       "the person One person lists, and a key typed in either view goes to "
                       "both. After each run it is set to a person whose drawings are readable "
                       "(a few partners, an infection if there is one)."),
    "ps_db": Control("Which database every download of the view takes: the HDSS record, "
                     "the complete history, or both (a zip of the two)."),
    "ps_fmt": Control("The whole database's form."),
    "ps_tab": Control("One table to download on its own, from the database chosen above: an "
                      "analysis, with the periods and age groups of the sidebar, or "
                      "Overview's year-by-year table.",
                      values="The year-by-year table, and each analysis the views draw. "
                             "Starts at: each life cut at every event"),
    "ps_tfmt": Control("The table's form (in a zip with a README.txt)."),
    # ------------------------------------------------- SPEHS: Scenarios
    "sc_run": Control("Runs scenario A, then scenario B, each the number of times set below; a "
                      "bar shows the progress."),
    "sc_years": Control("The years simulated, the same for A and B."),
    "sc_scale": Control("The size of the population at the start, in copies of the base "
                        "population."),
    "sc_reps": Control("How many times each scenario is run. More runs make each mean "
                       "steadier and show more of the range that chance allows; they take "
                       "longer."),
    "sc_seed": Control("A number or any text. Run 1 of A and of B uses this seed, run 2 the "
                       "next number, and so on. So run "
                       "k of A and run k of B start with the same people and households "
                       "(and, where HIV at the start is the same, the same infections). "
                       "Once a lever changes one event the two part, and their difference "
                       "carries chance too.",
                       values="Any text; starts at 1"),
    # ------------------------------------------------- SPEHS: Mortality & migration inputs
    "sm_src": Control("Where the background death rates of every SPEHS run (One run's and both "
                      "scenarios') come from: the **Gwembe table**, the model's own, in its age "
                      "groups 0, 1–4, 5–9, … (the default); the **model**, the sliders below, "
                      "by single years of age; or a CSV file of your own. HIV adds its deaths "
                      "to these."),
    "sm_file": Control("The file. Columns: `age`, `mx_female`, `mx_male` (deaths per "
                       "person-year, above zero). Ages start at 0 and are the lower bounds of "
                       "1- or 5-year groups (a 5-year group's rate goes to each of its single "
                       "years); the last row is the open group. Until a file is chosen the "
                       "sliders make the schedule."),
    "sm_zm1": Control("Mortality at every age, both sexes, as on Projection & forecast › "
                      "Mortality: **higher values are lower death rates**. HIV's deaths come "
                      "on top."),
    "sm_zm2": Control("Shifts deaths between childhood and adult ages: positive values raise "
                      "death rates at ages 1–4."),
    "sm_zm3": Control("Shifts deaths between young adults and the old: positive values widen "
                      "men's excess over women at ages 20–39."),
    "sn_src": Control("Where the migration rates of every SPEHS run come from: **none**, a "
                      "closed population in which nobody leaves or arrives; the **model**, the "
                      "sliders below, by single years of age (the default); or a CSV file of "
                      "your own."),
    "sn_file": Control("The file. Columns: `age`, `out_female`, `out_male`, `in_female`, "
                       "`in_male` (migrants per resident person-year), ages from 0; or net "
                       "rates (`age`, `nu_female`, `nu_male`): positive values become "
                       "in-migration and negative ones out-migration."),
    "sn_out": Control("The out-migration rate of men at the peak age, by single years of age, "
                      "so the peak is the slider's. Each person leaves on their own, children "
                      "too, and keeps their unions."),
    "sn_in": Control("The same for in-migration, per resident: arrivals are former residents "
                     "of the same sex and age first, then newcomers. Equal rates do not close "
                     "the population: people still leave and others arrive."),
    "sn_peak": Control("The age at which the schedule's labour-force peak falls."),
    "sn_child": Control("How much young children move: the height at birth of the schedule's "
                        "childhood part, as a share of its peak."),
    "sn_ratio": Control("Women's rates, at every age, as a multiple of men's."),
    "sc_a_affairs": Control("Multiplies how often people are open to an affair (the model's "
                            "levels for women and men). 0 means no affairs; 2 doubles them, "
                            "up to the limit of everyone being open every month.",
                            pair="sc_b_affairs"),
    "sc_a_casual": Control("The share of affairs that are casual and last one month; the rest "
                           "last 18 months on average.", pair="sc_b_casual"),
    "sc_a_start": Control("The percentage of residents aged 15–49 infected when the record "
                          "starts (as on One run); each is infected by chance, so the share "
                          "is about this. With 0 here and no infection from outside, the "
                          "scenario has no HIV at all.", pair="sc_b_start"),
    "sc_a_transmission": Control("Multiplies the probability of transmission in one sex act, "
                                 "in both directions (the model's is 0.09 from a man and 0.06 "
                                 "from a woman, times the viral load).",
                                 pair="sc_b_transmission"),
    "sc_a_outside": Control("The monthly probability of infection from outside the "
                            "population, per 10,000 people aged 15–48 (the model's is 1.5). "
                            "0 leaves only the infections present at the start and those that "
                            "spread from them.",
                            pair="sc_b_outside"),
    "settings_fmt": Control("The form of the file **Save settings** writes: JSON, an Excel "
                            "workbook, or CSV. All three hold the same settings, and **Load "
                            "settings** reads each of them."),
    "settings_file": Control("Loads a settings file, JSON, Excel or CSV, whatever its name: "
                             "every setting in it that this copy of the app can take is put "
                             "back, with the ▲▼ changes, and a note says what was left as it "
                             "was. Nothing runs but what always follows the inputs."),
    "sc_a_marriage": Control("Multiplies the odds of marriage in every cell of ages (odds, "
                             "not probabilities: 1.5 raises a probability of 0.10 to 0.14).",
                             pair="sc_b_marriage"),
    "sc_measure": Control("What the surfaces show, by 5-year age group and year."),
    "sc_coh": Control("Draws lines for the people born every tenth year on surfaces A and B."),
}

# ------------------------------------------------- inputs that change over the projection
# (paths.py): the same controls on Fertility, Mortality and Migration
_CHANGES = {"fx": "TFR, timing and spread", "mx": "level and the two age-pattern weights",
            "nu": "two peak rates"}
for _p, _what in _CHANGES.items():
    _cols = ", ".join(f"`{c}`" for c in paths.columns(_p))
    CONTROLS |= {
        f"{_p}_time": Control(
            f"Whether the model's {_what} stay the same through the projection and the "
            "forecast, or change. Shown while the model's sliders make the schedule: a "
            "schedule from a file, and a mystery population's, stay the same. With "
            "**Changes**, the sliders under it give the values at the start."),
        f"{_p}_form": Control(
            "How the values go from the start's to the end's: in a straight line; along a "
            "curve you draw, one for each value (it starts as the straight line, and bends "
            "through up to three knots you place on it and drag); or as values for each step "
            "that you give in a file."),
        f"{_p}_span": Control(
            "The two years between which the values change. Before the first they are the "
            "start's, after the second the end's. A step takes the line or curve at its middle "
            "year. The slider goes up to the years projected."),
        f"{_p}_values": Control(
            f"The file of values, for **Values for each step, from a file**. Columns: {_cols}. "
            "`year` is the year a step starts, from 0. Download the values by step, change "
            "them, and upload the file. A row's values hold from its year until the next "
            "row's; a column left out keeps its slider's value; a value outside its slider's "
            "range is refused, with the row and column. Until a file is chosen the values "
            "stay the start's."),
    }
    for _i, _ in paths.SERIES[_p]:
        CONTROLS[paths.end_id(_i)] = Control("The values at the end of the change, one for "
                                             "each slider of the same name above.")
        CONTROLS[paths.knots_id(_i)] = Control(
            "The curve each value follows, for **A curve you draw**: a small plot of the "
            "years of change against the value's whole range (the model's, as its slider's). "
            "It starts as the straight line from the start's value to the end's. Click on the "
            "line to add a knot (three at most) and drag it anywhere in the plot; double-click "
            "a knot to remove it, or **Straight line** to remove them all. From the keyboard: "
            "Enter adds a knot, Tab moves between knots, the arrow keys move one (Shift: ten "
            "times as far), Delete removes it. The curve is the natural cubic spline through "
            "the two ends and the knots, kept within the range; the dots are the values the "
            "steps take, each at its middle year. Over its whole range, one value held at an "
            "end for 10 years moves the population by a third at most; all of them at their "
            "ends together double it every 11 years, or halve it every 9.",
            # the app keeps the knots in a hidden text box, whose "[]" means nothing to a reader
            values="A small plot to draw on; starts as the straight line (no knots)")

#: the controls outside the views, in the app's order (guide.py: `{controls:<key>}`)
GROUPS = {
    "pf_sidebar": ("width", "years", "n0", "init", "reps", "seed", "auto", "run", "mystery",
                   "code", "reveal"),
    "fx": ("fx_src", "fx_file", "srb", "fx_time", "s_tfr", "s_zf2", "s_zf3", "fx_form",
           "fx_span", "e_tfr", "e_zf2", "e_zf3", "k_tfr", "k_zf2", "k_zf3", "fx_values",
           "fx_nudge", "fx_reset"),
    "mx": ("mx_src", "mx_file", "mx_time", "s_zm1", "s_zm2", "s_zm3", "mx_form", "mx_span",
           "e_zm1", "e_zm2", "e_zm3", "k_zm1", "k_zm2", "k_zm3", "mx_values", "mx_nudge",
           "mx_sex", "mx_reset"),
    "nu": ("nu_src", "nu_file", "nu_time", "g_out", "g_in", "nu_form", "nu_span", "e_out",
           "e_in", "k_out", "k_in", "nu_values", "g_peak", "g_child", "g_ratio", "nu_nudge",
           "nu_dir", "nu_sex", "nu_reset"),
    "ob": ("ob_rpy", "ob_months", "ob_found", "ob_start", "ob_run"),
    "ex": ("ex_data", "ex_fmt", "ex_run", "ex_spehr_db", "ex_spehr_fmt"),
    "ps": ("ps_run", "ps_scale", "ps_years", "ps_seed", "ps_seedprev", "ps_outside"),
    "ps_hdss": ("ps_rpy", "ps_months", "ps_found", "ps_start", "ps_sero", "ps_consent", "ps_va",
                "ps_va_sens", "ps_va_spec"),
    "ps_analysis": ("ps_period", "ps_ages", "ps_tsel"),
    "sc": ("sc_run", "sc_years", "sc_scale", "sc_reps", "sc_seed"),
    "sc_levers": ("sc_a_affairs", "sc_a_casual", "sc_a_marriage", "sc_a_start",
                  "sc_a_transmission", "sc_a_outside"),
    "sm": ("sm_src", "sm_file", *spehs_inputs.MORT),
    "sn": ("sn_src", "sn_file", *spehs_inputs.MIG),
    "settings": ("settings_fmt", "settings_file"),
}

_SURFACES = ("Three surfaces that you can turn by dragging (they turn together) and zoom by "
             "scrolling: A and B side by side on one scale, with year and age along the floor, "
             "and B − A below them.")
_TS = ("the projection is the thick black line, each forecast run a thin blue line, the runs' "
       "mean a dashed blue line (with 2 or more runs) and the blue band their middle 90% (with "
       "10 or more)")

#: every view of every page: navset id -> the views, in the app's order
VIEWS = {
    "res_tabs": (
        View("Population size",
             f"The total population by year: {_TS}. The note under it gives the projection's "
             "size at the end and, for the runs that reached the end, their mean, standard "
             "deviation and range, and says how many runs died out, if any did.", ("logy",)),
        View("Growth rate",
             "The growth rate in each step, 100·ln(P(t+n)/P(t))/n, in % per year, drawn the "
             "same way. Two grey lines give the rates the schedules lead to in the long run: "
             "dotted with migration, dash-dot without it (the intrinsic rate; drawn only when "
             "there is net migration). A start that is not stable makes waves that fade "
             "towards the dotted line."),
        View("Sex ratio", "Males per 100 females in the whole population, with a thin line at "
                          "100."),
        View("Dependency",
             "People aged 0–14 and 65+ per 100 aged 15–64. For the projection two more lines "
             "split it: dotted for children (0–14), dash-dot for old age (65+)."),
        View("Rates",
             "Four panels, each for the steps (drawn at their midpoints): the crude birth "
             "rate, the crude death rate and the net migration rate per 1,000 person-years, "
             "and the total fertility rate, with a dotted grey line at the input TFR. Small "
             "populations give noisy rates: compare the spread of the runs at 100 and at "
             "100,000 people."),
        View("Age pyramid",
             "The age structure in one year: bars for one forecast run (men blue on the left, "
             "women orange on the right) and a black outline for the projection. The title "
             "gives both totals.", ("t_show", "rep_show", "pyr_scale", "show_stable")),
        View("Population (3D)",
             f"People by age and year. {_SURFACES} Follow a ridge along the diagonal to see a "
             "large birth cohort age.", ("sf_a", "sf_b", "sf_run", "sf_sex", "sf_diff",
                                         "sf_coh")),
        View("Age shares (3D)",
             "The same for age structure: each age group's percent of that year's "
             f"population, which takes growth out of the picture. {_SURFACES}",
             ("sp_a", "sp_b", "sp_run", "sp_sex", "sp_diff", "sp_coh")),
        View("Sex ratio by age",
             "A map of males per 100 females by age group and year: blue where there are more "
             "men, red where more women, white at 100 (the colours stop at 50 and 150). It "
             "starts above 100 at birth and falls with age, as men die younger. Cells with no "
             "women are blank.", ("sr_src", "sr_run")),
    ),
    "ob_tabs": (
        View("Lexis diagram",
             "Lives as lines: each person moves up and to the right, a year older each year. "
             "Time and age are drawn to the same scale, so every life is a line at 45 degrees. "
             "A thin grey line is the life in the area (complete history); the thick blue line on it is "
             "the time the HDSS observed. Blue dots are visits that found the person, grey "
             "open circles visits that did not. A black × is a death that was recorded, a "
             "grey × one that was not; a green ▶ a move in; a black ▶ a move out that was "
             "recorded, a grey ▶ one that was not. The shaded bands are each round's "
             "fieldwork. Look for the grey line with no blue on it: a life the HDSS never "
             "saw.", ("ob_npeople", "ob_window", "ob_draw")),
        View("Coverage",
             "Above: the people living in the area (thick grey, complete history) and the people under "
             "observation (blue), over time. The blue line climbs during the first rounds, as "
             "people are enrolled, and stays below the grey one. Below: for each round, the "
             "chance of being found that was drawn (dotted) and the share actually found. The table "
             "counts, for this run: people who ever lived here and the share registered; "
             "person-years lived and the share observed; deaths, departures and the shares "
             "recorded; births; and the rounds."),
        View("Death rates",
             "Death rates by age, women and men, on a log scale, three ways: the input "
             "schedule (thick black), the rates from the run's complete history (grey "
             "dashed) and the rates from the HDSS's record (orange for women, blue for men). "
             "The gap from black to grey is chance; from grey to colour, observation. The "
             "note gives the deaths, person-years and crude death rate of the complete "
             "history and of the record. An age group with no deaths has no line."),
        View("Fertility rates",
             "Births per woman-year by the mother's age, the same three ways; the title gives "
             "the three total fertility rates."),
        View("One person",
             "One person's story twice. **Complete history:** the birth, the presence at the "
             "start, moves, the death or the presence at the end, each with its date and age, "
             "and the children born here. **HDSS record:** whether and how the "
             "person was registered, from when to when they were observed, how many visits "
             "missed them, and every observation date with its result (enrolled, birth "
             "registered, seen, death recorded, departure recorded). Some people are never "
             "registered.", ("ob_pid",)),
        View("Rounds",
             "One row per round: when it started and ended, the chance of being found drawn "
             "for it, the people to visit (those living here on their visit day), how many "
             "were found and their share, "
             "and the deaths and the departures recorded in it."),
    ),
    "ps_tabs": (
        View("Overview",
             "Six panels by calendar year, each from zero: people in the area and away; "
             "households; births, deaths and HIV infections a year; births and deaths per "
             "1,000 person-years; women 15–49 married and adults 15–49 in an affair; and HIV "
             "prevalence at 15–49, the complete history (grey dashed) beside the serosurvey's "
             "share positive among those tested (blue dots). Under them: the population at the start and "
             "the end, the events of the whole record (births, pregnancy losses, deaths and "
             "those from AIDS, marriages, separations, affairs, infections, moves out and "
             "in), and the **year-by-year table** with its download.", ("ps_ytab",)),
        View("Structure",
             "Complete history beside record. Two age pyramids on 1 January of the year chosen; people "
             "by the size of their household then; and four lines by year: the dependency "
             "ratio, the mean household size, the share of children under 15 living with "
             "their mother, and the share whose mother has died (in the record, only those "
             "whose mother the HDSS saw). On 1 January of the first "
             "year the HDSS has seen nobody, so its first pyramid is empty.", ("ps_syear",)),
        View("Partnerships",
             "From the complete history: the share of women and men in an affair by age, and "
             "married men by number of wives, at the end of the run; and how long the marriages "
             "and affairs that ended by separation had lasted (60 months or more in the last "
             "step). Then, "
             "complete history beside record: the proportion married by age on 1 January of the year "
             "chosen, against the Gwembe sample of 1957–95 (black bars); and by year the "
             "share of women 15–49 married, polygyny, the singulate mean age at marriage "
             "(thick for women, thin for men) and the share of women formerly married.",
             ("ps_nyear",)),
        View("HIV",
             "For the period shown: prevalence by age (dashed: the complete history, from HIV-positive "
             "person-time; solid with dots: the serosurvey, positive among those tested), "
             "incidence by age (dashed: all infections per 1,000 person-years at risk; "
             "solid: seroconversions between tests) and deaths by cause (grey: the cause in "
             "the complete history; blue: the verbal autopsy's). Here orange is women and blue men. Under "
             "them, from the complete history only: new infections a year by source (spouse, "
             "affair partner, mother at birth, outside), and by age and sex. The HDSS never "
             "sees an infection, only who tests positive."),
        View("Lexis diagram",
             "Lives as lines, as on the Observation page: grey for each stay in the area "
             "(complete history), thick blue for the observed intervals, blue dots for visits that found "
             "the person. It adds HIV: a red star at the infection, and open circles at the "
             "tests (green negative, red positive). As there, a black × or ▶ is a death or a "
             "move out that was recorded, a grey one not, and a green ▶ a move in or a return.",
             ("ps_npeople", "ps_window", "ps_draw", "ps_movers")),
        View("Rates",
             "For the period shown: death rates by age for women and men on a log scale, and "
             "fertility rates by age. Thick black on the death rates is the background "
             "mortality the run used, for comparison (it has no HIV in it); fertility has no "
             "input to compare with, since SPEHS makes it. Grey dashed is the complete "
             "history; colour the record. A thin blue line gives men's fertility, from the fathers of "
             "the births. Then fertility by year, complete history (dashed) and record "
             "(solid): the total fertility rate "
             "and the mean age at childbearing against the Gwembe sample (grey bands), and "
             "conceptions, births and pregnancy losses per 1,000 women 15–49. Last, the rates "
             "by age of any kind of event, complete history (dashed) and record (solid).", ("ps_kind",)),
        View("One person",
             "One person's record in full, twice: from the complete history and from the "
             "HDSS record. Each gives the intervals in the area (or observed), with how "
             "each began and ended, and every event within them with its date, the other "
             "person in it and, in the record, when it was recorded.", ("ps_pid",)),
        View("Networks",
             "Above: people with a partner by the size of their partner network (partners, "
             "partners' partners and so on, over the whole record), complete history beside record. "
             "In the complete history one network holds most people; the HDSS records marriages but not "
             "affairs, so it sees small pieces. Below, for one person, complete history beside "
             "record: "
             "the family tree (ancestors to great-grandparents, children and grandchildren), "
             "the partners and their partners (marriages solid, affairs dashed), and the "
             "chain of infection (who infected the person, and whom the person infected, "
             "with the year). The record's chain is always empty.", ("ps_gpid",)),
        View("Rounds",
             "One row per round of the fieldwork: its dates, the chance of being found drawn for "
             "it, the households visited and found (and their share; one that has emptied is still "
             "visited, and counted, for 24 rounds), the people observed, and the HIV tests offered "
             "and done."),
        View("Export",
             "Three things to know first (how to link the two databases, births counted for "
             "both parents, the empty first period); then one choice of database for three "
             "downloads: the whole SPEHR database, one table (any analysis the views draw, or "
             "Overview's year-by-year table) and the network. Under them, the rows of each database and what the files hold; "
             "what else the databases hold is folded.", ("ps_db", "ps_fmt", "ps_tab", "ps_tfmt")),
    ),
    "sc_tabs": (
        View("By year",
             "Six panels by calendar year, A in teal and B in violet: people in the "
             "area, HIV prevalence at 15–49, new HIV infections a year, births and deaths per "
             "1,000, and women 15–49 married. A line is the mean of the scenario's runs and "
             "its band runs from the smallest run to the largest. Where the bands do not "
             "overlap, the levers made more difference than chance. The table under them "
             "gives A, B and B − A at the end of the record, and totals over it; the download "
             "gives every year."),
        View("Surfaces",
             "One measure by 5-year age group (to 75–79) and calendar year, for A, for B and "
             "for B − A (red where B is higher), pooled over the runs. The surfaces turn "
             "together. A rate is left blank where the runs together have fewer than 10 "
             "person-years.", ("sc_measure", "sc_coh")),
    ),
}

#: every download button: section key -> ((where, the button, what the file holds), ...)
DOWNLOADS = {
    "settings": (
        ("Save & load", "Save settings",
         "Every setting of Projection & forecast and SPEHS as it is now, and the ▲▼ changes, "
         "with the app's version and the date, in the **Format** chosen: "
         "`popsims_settings.json`, `popsims_settings.xlsx` (a sheet “settings” and a README) "
         "or `popsims_settings.csv`, the files **Load settings** reads. No results, and no "
         "uploaded schedule file (its name only)."),
    ),
    "pf": (
        ("Fertility, Mortality, Migration", "Download this schedule (CSV)",
         "The page's schedule after your nudges, as a plain CSV in the form the page's upload "
         "reads, so a schedule can be saved, edited and loaded again. These three files carry "
         "no record of settings."),
        ("Fertility, Mortality, Migration", "Download the values by step (CSV)",
         "Shown while the page changes over the projection: the model's values at each step "
         "(`year`, the year the step starts, and a column for each value), as the page uses "
         "them now. It is the template for **Values for each step, from a file**: change the "
         "values and upload it."),
        ("Export", "Download",
         "The table chosen in **What to export**, in the format chosen: summaries by year, "
         "populations by year, sex and age, the input schedules, the life tables, or a table "
         "of one run."),
        ("Export", "Download SPEHR database",
         "One forecast run as a SPEHR database: the HDSS record, the complete history, "
         "or both, with every analysis table (whole record as one period; ages 0, 1–4, 5–9, "
         "…). It holds persons only, so its tables on households, unions and HIV are empty."),
    ),
    "ps": (
        (_view("One run", "Overview"), "Download (CSV, in a zip)",
         "The year-by-year table on screen, for the complete history or for the record."),
        (_view("One run", "Export"), "Download database",
         "The run's SPEHR database (the HDSS record, the complete history, or both) as a "
         "DuckDB file, JSON or a zip of CSV tables: the schema's own tables and every analysis "
         "table for the sidebar's periods and age groups."),
        (_view("One run", "Export"), "Download table",
         "One table on its own, as CSV or JSON: any analysis the views draw, or Overview's "
         "year-by-year table (for both databases: two files)."),
        (_view("One run", "Export"), "Download the network (GraphML, in a zip)",
         "The graph of persons, relations and partnerships, for Gephi or Cytoscape."),
        (_view("Scenarios", "By year"), "Download by year (CSV, in a zip)",
         "One row per scenario and year: the levers, and the mean, smallest and largest value "
         "over the runs of each series (people, prevalence, share married, person-years, "
         "births, deaths, birth and death rates, infections, affairs begun)."),
        (where(PS, spehs_inputs.PAGE), "Download this schedule (CSV)",
         "SPEHS's death rates, or its out- and in-migration rates, by single years of age, as "
         "a plain CSV in the form the page's upload reads. No record of settings."),
    ),
}


def _number(v):
    return f"{v:,}" if isinstance(v, int) else f"{v:,g}"


def _values(c, inp):
    """A control's values in words, from the app's own input."""
    if c.values:
        return c.values
    if inp is None:
        raise KeyError(f"a control ({c.label!r}) is not on the app's page and has no `values`")
    u = inp.post
    if inp.kind in ("slider", "numeric"):
        return f"{_number(inp.lo)} to {_number(inp.hi)}{u}; starts at {_number(inp.value)}{u}"
    if inp.kind == "range":
        lo, hi = inp.value
        return (f"A range within {_number(inp.lo)} to {_number(inp.hi)}{u}; starts at "
                f"{_number(lo)} to {_number(hi)}{u}")
    if inp.kind == "checkbox":
        return "A tick box; starts " + ("ticked" if inp.value else "not ticked")
    if inp.kind in ("radio", "select"):
        return ("; ".join(inp.labels)
                + f". Starts at: {inp.labels[inp.choices.index(str(inp.value))]}")
    if inp.kind == "date":
        return f"A date; starts at {inp.value}"
    if inp.kind == "text":
        return f"Text; starts as “{inp.value}”"
    if inp.kind == "file":
        # the kind the page accepts (until 2026-12-09 every upload was "A CSV file", the
        # settings file too: the UI audit, X-11)
        kinds = [k.strip().lstrip(".").upper() for k in inp.accept.split(",") if k.strip()]
        if len(kinds) > 1:                  # "A JSON, XLSX or CSV file" (the settings file)
            kinds = [", ".join(kinds[:-1]) + " or " + kinds[-1]]
        return f"A {kinds[0]} file" if kinds else "A file"
    if inp.kind == "action":
        return _BUTTON
    raise ValueError(f"no words for an input of kind {inp.kind}")


def label(i, page):
    """The name of control `i`: the app's own label, or the Guide's where the app has none."""
    c, inp = CONTROLS[i], page.inputs.get(i)
    if c.label:
        return c.label
    if inp is None or not inp.label:
        raise KeyError(f"the control {i!r} has no label on the app's page, and none here")
    return inp.label


def _row(i, page):
    c, inp = CONTROLS[i], page.inputs.get(i)
    if c.pair:
        b = page.inputs[c.pair]
        values = (f"{_number(inp.lo)} to {_number(inp.hi)}; A starts at {_number(inp.value)}, "
                  f"B at {_number(b.value)}")
    else:
        values = _values(c, inp)
    return f"| **{label(i, page)}** | {values} | {c.what} |"


def _runs(ids):
    """The controls in runs: consecutive ones that do the same thing (the end values, and the
    knots, of each changing schedule) make one run, and every other control its own (the UI
    audit, X-2, 2026-12-09: the Guide repeated a long paragraph for each knot)."""
    runs = []
    for i in ids:
        c = CONTROLS[i]
        if runs and not c.pair and CONTROLS[runs[-1][-1]].what == c.what:
            runs[-1].append(i)
        else:
            runs.append([i])
    return runs


def _run_row(run, page):
    """One row for a run of controls that do the same thing: the names after their common
    head ("At the end: TFR; Timing; Spread"), their values once if the same, else each."""
    labels = [label(i, page) for i in run]
    heads = {lab.split(": ", 1)[0] for lab in labels}
    if len(heads) == 1 and all(": " in lab for lab in labels):
        name = f"**{heads.pop()}:** " + "; ".join(lab.split(": ", 1)[1] for lab in labels)
    else:
        name = "; ".join(f"**{lab}**" for lab in labels)
    values = [_values(CONTROLS[i], page.inputs.get(i)) for i in run]
    return (f"| {name} | {values[0] if len(set(values)) == 1 else ' · '.join(values)} | "
            f"{CONTROLS[run[0]].what} |")


def _table(ids, page):
    return "\n".join(["| Control | Values | What it does |", "|---|---|---|"]
                     + [_row(r[0], page) if len(r) == 1 else _run_row(r, page)
                        for r in _runs(ids)]) + "\n"


def controls(group, page):
    """The Markdown table of a group's controls (`page`: the app's inputs, page_inputs.Page)."""
    return _table(GROUPS[group], page)


def views(navset, page):
    """A page's views as Markdown: each view's name, what it shows, and its controls."""
    out = []
    for v in VIEWS[navset]:
        out.append(f"#### {v.name}\n\n{v.what}\n")
        if v.controls:
            out.append(_table(v.controls, page))
    return "\n".join(out)


def downloads(section):
    """The Markdown table of a section's download buttons."""
    rows = ["| Where | Button | What the file holds |", "|---|---|---|"]
    rows += [f"| {a} | **{b}** | {c} |" for a, b, c in DOWNLOADS[section]]
    return "\n".join(rows) + "\n"
