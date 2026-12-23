"""The Guide section: how to use the app, and how its simulators and their observation work.

A page for each part of the app (common.PAGES), each a list of topics, with a list of them beside
it that stays in view. A section's page takes the section's pages in the app's order, then "How it
works" (HOW: what is behind the pages); Observation & HDSS holds what the two HDSSs share, and
SPEHR & downloads lists every download (Sam's decision 7, 2026-12-09). What is here, and where
each fact comes from:

- **A topic on one of the app's pages** (`Topic.page`, a key of guides.TABS) opens with a link
  that shows the page, the page's help (help.py holds the one copy) and its guided example.
- **Controls** (`{controls:...}` in a topic's text) are tables drawn from the app's own inputs
  (page_inputs): the labels, ranges, choices and starting values the Guide gives are the app's.
  guide_parts.CONTROLS holds what each control does.
- **Views** (`{views:...}`) list every view of a page, with the controls inside it, from
  guide_parts.VIEWS; **downloads** (`{downloads:...}`) every download button.
- **Numbers** in the texts come from the app's constants (`{name}`, as in help.py).

tests/test_guide.py checks that every input and every view of the app is described, under the
label the app shows, and that the links between the Guide's topics lead somewhere. The paper
(docs/simulators) says the same things with the equations; the Guide links to it."""

import re
from dataclasses import dataclass

from shiny import reactive, ui

from popsims import dictionary
import guide_parts
import guides
import help
from popsims import svd_components
from common import (DB_LIMIT_GB, IN_BROWSER, MAX_ALIVE, MAX_KEEP_MICRO, PAGES, PAPER_FILE,
                    PAPER_TITLE, PAPER_URL, PF, PG, PS, WWW, goto, where)

_I = svd_components.INFO
PAPER = WWW / PAPER_FILE


@dataclass(frozen=True)
class Topic:
    """One topic of a Guide page: its `key` (the anchor, unique in the Guide), `title`, Markdown
    `text`, and `page`: the key (guides.TABS) of the app's page it describes, if it is one; or
    `help`: the key of a page with Help and no guided example (help.HELP_ONLY). Either way the
    topic prints the page's Help, and its text adds only what the Help does not say (the UI
    audit, X-8: the topics restated it)."""

    key: str
    title: str
    text: str
    page: str | None = None
    help: str | None = None

    @property
    def help_key(self):
        return self.page or self.help


# ----------------------------------------------------------------------------- Start here

_START = (
    Topic("first", "A first session", """
1. Open **Projection & forecast › Fertility** and press the green **▶ Guided example**. It sets
   the page's inputs step by step and explains what you see, with the numbers on your screen.
2. Do the same on **Mortality** and **Migration**: the three schedules are all the projection
   and the forecast need.
3. Open **Results**. Black is the projection; blue lines are forecast runs. Try a starting
   population of 100 people, then 100,000, and see how far the runs wander.
4. Open **Observation**: an HDSS watches one forecast run. Lower the share of people found in
   a round and see which rates suffer.
5. Open **SPEHS › One run** and press **Run SPEHS**; then **Scenarios**, to change behaviour
   and see what HIV does.

The guided examples, in a good order for a first visit (each link opens the page and starts
its example):

{guides}
"""),
    Topic("what", "What popsims is", """
popsims has three simulators of a population, and one way of observing them.

| | The projection | The forecast | SPEHS |
|---|---|---|---|
| What it is | The cohort-component method: counts of people by age and sex, moved forward in steps of 1 or 5 years | The same model run person by person, with chance | A simulation of every person, union and household of a Gwembe Tonga population (Zambia), month by month |
| What you set | Fertility, mortality and migration schedules by age | The same schedules | A few settings of behaviour and HIV; background mortality; migration |
| Chance | None: the same inputs always give the same numbers | Survival, births and migration | Every process |
| Fertility | An input | An input | A result, of unions, coital acts and fecundability |
| Where | Projection & forecast | Projection & forecast | SPEHS |

**Observation.** A simulated health and demographic surveillance system (HDSS) watches a
forecast run (Projection & forecast › Observation) or a SPEHS simulation (SPEHS › One run) as a
field team would: in rounds of visits that find most people but not all, learning of births,
deaths and moves only after they happen. The app keeps both the **complete history** (what
happened, sometimes called the "truth") and the **HDSS record** (what the HDSS wrote down), so
you can compare a rate three ways: the input, the complete history and the record.

**SPEHS and SPEHR differ by one letter.** SPEHS, the Structured Population Event History
Simulator, is the simulator of Clark's dissertation (2001). SPEHR, the Structured Population
Event History Register (Clark 2006), is the form of the databases a run writes: the complete history and the record each make one (SPEHR &
downloads).
"""),
    Topic("layout", "How the app is laid out", """
The bar at the top has a **section** for each simulator, then Guide, Save & load and About. A
section has a
row of **pages**, and a page can have **views** (the tabs inside it). This Guide writes a page
as "Projection & forecast › Mortality".

- **Projection & forecast:** the projection and the forecast. Its pages are **Fertility**,
  **Mortality** and **Migration** (the schedules), **Results**, **Observation** (a simulated
  HDSS watching one forecast run) and **Export**. One sidebar holds the settings all six pages
  share, and the forecast's Run button.
- **SPEHS:** **One run** runs the simulation and observes it with a simulated HDSS, with views
  of the results and an export; **Scenarios** runs two settings of it, A and B, side by side,
  each page with its own sidebar and Run button; **Mortality & migration inputs** sets the
  background mortality and migration that both use.
- **Guide:** this text, a page for each part of the app. A section's page takes its pages in
  the app's order, then how they work; its list of topics stays in view beside it.
- **Save & load:** save every setting of the two sections to one file (JSON, Excel or CSV), and
  load a saved file in any of the three (below, "Saving and loading settings").
- **About:** who made the app, how to cite it, its licences, and what this copy runs on.

**Each sidebar holds the settings of its section (Projection & forecast) or its page (One run,
Scenarios), with its Run button.** The two sections are separate: nothing in Projection & forecast changes or stops a SPEHS run. SPEHS's
background mortality and migration are on its own page, **SPEHS › Mortality & migration
inputs**, which decides them for One run and Scenarios alike, with the same models as
Projection & forecast's Mortality and Migration but sliders of their own. One run's and
Scenarios' sidebars say what they take from it, with a link to the page.
"""),
    Topic("pagetools", "On every page: the summary, the guided example and Help", """
Each working page opens with a line on what it does, a green **▶ Guided example** button and a
folded **Help** (how to use the page, how to read it, and its limits).

- A guided example sets the page's inputs step by step and explains what the page then shows.
  **Back** and **Next** move between the steps; **Leave the guide** keeps the last step's
  settings, to go on from there.
- A guide sets every input it uses, on its page and the others; Projection & forecast's guides
  also clear the ▲▼ nudges (SPEHS has none). So starting a guide replaces what you had set, as
  its first step says.
- Where a guide needs a run (SPEHS, Scenarios), it presses Run for you and waits.
"""),
    Topic("reading", "Reading the figures: colours, lines and names", """
Every figure has a legend. These rules hold throughout.

| Where | What you see | Meaning |
|---|---|---|
| Everywhere | Orange and blue | Women and men, wherever a figure separates the sexes |
| The schedule pages | Thick line | The schedule from the sliders or the file |
| | Thinner, paler line | The schedule after your ▲▼ nudges: what the projection and the forecast use |
| | Thick black (Migration) | The net rate, in − out: the only migration the projection and the forecast use |
| | Broken lines; thin lines (a page set to Changes) | The last step; the steps between |
| Results | Black | The projection |
| | Blue | Forecast runs (thin lines), their mean (dashed) and the band of their middle 90% (with 10 runs or more) |
| Observation, SPEHS | Thick black | An input, drawn for comparison |
| | Grey or black, **dashed** where the record is beside it | The complete history: what happened |
| | Blue, **solid** | The HDSS record |
| | Grey symbols (Lexis diagrams) | What the HDSS missed: a visit that did not find the person, a death or a move out not recorded |
| Scenarios | Teal and violet | Scenario A and scenario B: the line is the mean of the runs, the band their range |
| | Red and blue surface | B − A: red where B is higher, blue where it is lower |

**One name for each side.** The app calls what happened the *complete history* and what the
HDSS wrote down the *HDSS record* (*Recorded* in a short legend; on the HIV figures, the
*serosurvey*). Time inside the record is *observed* time. SPEHR's tables keep their names in
both databases (A_Observed_Episodes holds the complete history too), and the downloads' file
names say *truth* and *observed*.

**Time.** Projection & forecast (Results, Observation) counts years since the start. SPEHS
uses calendar years on every figure and table, from One run's "Calendar date of year 0"
(Scenarios: 1 January 2025); counts "on a date" there are on 1 January. With another date,
Overview and the year-by-year table count on that day of each year. Rates are per
person-year unless a figure says per 1,000. The 3D surfaces can be dragged to rotate.
"""),
    Topic("seeds", "Seeds: the same run again", """
Every source of chance starts from a **seed** that you choose. The same seed and the same
settings always give the same runs, on any computer and in the browser, so a class can share
results: give everyone the settings and the seed.

**A seed can be any text:** a number, a word, a phrase, an email address, or a mix. Each student
can use their own, and have a population of their own that a teacher can make again.

- A whole number of up to 15 digits is used as it is.
- Any other text is turned into such a number, which is shown under the box. The number and the
  text give the same runs. Capital letters and extra spaces make no difference: "Lusaka 2026"
  and "lusaka  2026" are one seed.
- A blank box is seed 1. Only the first 200 characters count.
- The app reads the box when you press Enter or leave it.
- **The seed is written in every download and in saved settings,** as you typed it. If you use
  an email address and share the files, you share the address.

Where each seed is used:

- The forecast's runs use the seed in Projection & forecast's sidebar; run *k* always gets the
  same random numbers, whatever the number of runs.
- A forecast run draws the exact times of its events itself, as it goes. The HDSS's fieldwork
  uses random numbers of its own, so observing a run never changes it.
- A SPEHS simulation has its seed. Its HDSS draws random numbers of its own, set by the same
  seed, so changing the fieldwork observes the same population again and never changes it.
- Scenarios A and B use the same seeds, run for run, so each pair of runs starts alike. Once a
  lever changes one event the two part, and their difference then carries chance too.

Every download records its seeds and settings, and the number a text stands for.
"""),
    Topic("settings", "Saving and loading settings", """
**Save & load**, in the bar at the top, is the page for this. It says:

{settings_what}

{controls:settings}

A settings file is not the record of a result: every download carries the settings that made
it ([Every download](#gd-sr-downloads)).
"""),
    Topic("programs", "Running popsims from your own programs", """
popsims is also a Python package and a command, so that another program can run it: a script that
makes a data set for each student, or a study of many settings. They run the same code as this
app, so the same settings and seed give the same numbers and the same files.

```python
import popsims

f = popsims.forecast(tfr=4.2, years=50, runs=20, seed="my phrase")
f.table("summary_runs")["population"]     # a table's column
f.save("results/")                        # the file that Export gives

s = popsims.spehs(years=20, hiv_start=5, seed="lab 3, group B")
s.table("rates", db="observed").to_csv("rates.csv")
```

```
popsims forecast --set tfr=4.2 years=50 runs=20 --seed "my phrase" --out results/
```

- **Start from this app if you like.** Set a run up here, save its settings on Save & load, and
  give the file to `popsims.forecast("popsims_settings.json")`, `popsims.spehs(…)` or the
  command.
- **Inputs go by name.** `popsims.names("forecast")`, `("spehs")` and `("scenarios")` list them,
  with the values each takes. A wrong name or value is an error that says what is allowed.
- **Large runs are checked** against the computer's memory, as they are here.

The package is a file for each kind of computer (its name ends in `.whl`), beside the desktop
program's on [the download page]({releases}). It needs Python 3.11 or later:
`python -m pip install` and the file's name. [Its own guide]({api_doc}) says the rest.
"""),
    Topic("versions", "The desktop program and the browser version", """
The app runs as a desktop program and in a browser (Shinylive: the same code, compiled to
WebAssembly). The browser has less memory and is slower, so some limits are lower there. You
are using **{this_copy}**.

| Limit | Desktop program | Browser |
|---|---|---|
| Starting population of the projection and the forecast | up to 200,000 | up to 20,000 |
| SPEHS › One run: copies of the base population at the start | up to 8 | up to 4 |
| SPEHS › One run: years recorded | up to 200; more than 60 only after two warnings | up to 30 |
| SPEHS › Scenarios: copies; years | up to 4; up to 40 | the same |
| A database download is refused when building it would take more memory than | 4 GB (about 750,000 person-years in the run); past it, only after two warnings | 1.75 GB (about 300,000), with no way past it |
| The Observation page observes a forecast run of | any size | at most 10 million person-years |

In both, a forecast run stops early if more than {max_alive} people are alive at the end of a
step (or four times as many pass through one step), and the
microdata (each person's life) are kept for the first {keep} runs.

**Large operations (the desktop program).** A SPEHS run of more than 60 years, and a database
or network download past its usual limit, can take most of a computer's memory. Before one
starts, the app estimates the memory, disk and time it needs (from measurements: a 200-year
run of one copy of the base population, with its views, needs about 9 GB, and with 8 copies
far more than most computers have) and compares them with what this computer has free.

- If it appears the computer cannot do it, it is refused, and the dialog says why.
- If it can, two warnings come first, each with a Cancel button: the second says to save
  work in other programs.
- While it runs, a progress window shows how far it has got (a run counts its years), and the
  app stops it if free memory runs low, if a run grows faster than expected, or if it would
  take more than three times its estimated time. A stopped run leaves the last one in place,
  and says why it stopped.

The browser version never goes past its limits. Large results also show a progress window
while the app computes them (the HDSS, the databases and the analyses of a long run).
"""),
    Topic("paper", "The paper: the equations and algorithms", """
{paper}

The Guide says in words what each simulator does. The paper gives the same in full: every
equation, an algorithm for each key process in the order the simulator takes it, the parameter
values and their sources, worked examples with their settings and results, and the references.
"""),
)


# ----------------------------------------------------------------------------- Projection & forecast

_PF = (
    Topic("pf-what", "What this section does", """
You set three input schedules, each on its own page, and the app moves the population forward
two ways from the same inputs and the same starting population (whole people): **the
projection** (the cohort-component method, with no chance) and **the forecast** (the same model
run person by person, with chance).

- **Fertility:** `nFx`, births per woman-year in each age group, plus the sex ratio at birth.
- **Mortality:** `nMx`, death rates by age and sex. Within an age group the rate is constant;
  the life table follows from it, with nqx = 1 − exp(−n·nMx).
- **Migration:** out-migration and in-migration rates by age and sex, per resident
  person-year, with the same Rogers–Castro age shape. The projection and the forecast use
  the net rate `nNx` = in − out; equal rates (the default) make a closed population for them.
  (SPEHS has its own rates, and uses both: SPEHS › Mortality & migration inputs.)

Each schedule comes from a model with sliders, or from your own CSV file, and the ▲▼ buttons
under its plot nudge one age group by hand. How much a click changes, and what each line of a
plot is, are under [Fertility](#gd-pf-fertility), [Mortality](#gd-pf-mortality) and
[Migration](#gd-pf-migration), as in each page's Help.

Age groups and time steps are both *n* years wide (1 or 5), with an open group at 100+. The
rates stay fixed over the whole projection, unless a page is set to change
([Inputs that change over the projection](#gd-pf-over-time)).
"""),
    Topic("pf-sidebar", "The sidebar: settings for all six pages", """
The sidebar sets the projection and the forecast themselves. The projection follows every
change at once; the forecast runs again when you press its button, or by itself if
**Re-run when inputs change** is on. A line at the top of Results and of Observation says
whether the forecast runs are up to date with the inputs.

{controls:pf_sidebar}

**Beside the controls.**

- A yellow note under the forecast's settings says when the inputs have changed since the
  forecast last ran, or how many runs stopped early because more than {max_alive} people were
  alive.
- **Implied by the inputs**, under the projection's settings, gives what the three schedules,
  after nudges, mean together: the total fertility rate (TFR); the net reproduction rate (NRR:
  the daughters a newborn girl would have, allowing for mortality); the mean age of
  childbearing; life expectancy at birth (e0) for women and men; and the growth rate the
  population settles to in the long run, without migration (the intrinsic rate r) and with it.
"""),
    Topic("pf-fertility", "Fertility", """
{controls:fx}
""", page="fx"),
    Topic("pf-mortality", "Mortality", """
{controls:mx}
""", page="mx"),
    Topic("pf-migration", "Migration", """
{controls:nu}
""", page="nu"),
    Topic("pf-over-time", "Inputs that change over the projection", """
Each schedule page has **Over the projection**: *Stays the same* (as the app starts) or
*Changes*. With *Changes*, the model's few numbers become series, one value for each step, and
each step's schedule is the model at that step's values. Whole schedules are never
interpolated: only the numbers that make them (fertility's TFR, timing and spread; mortality's
three weights; migration's two peak rates).

- **Three forms.** A straight line from the sliders' values (the start) to the values *At the
  end*, between two years; **a curve you draw** between the same values and years, which
  starts as the line and bends through up to three knots you place on it and drag (the natural
  cubic spline through the two ends and the knots); or **values for each step, from a file**.
  For a file, press **Download the values by step (CSV)**, change the values, and upload it.
- **How far a value can go.** A curve can go anywhere in its slider's range, the model's own,
  which a file's values must also keep to. Over that range one value held at an end for 10
  years moves the population by a third at most; all of them at their ends together can double
  it every 11 years or halve it every 9, so a population can boom or collapse.
- **When a value applies.** Rates are constant within a step. A step takes a line or a curve
  at its middle year, and a file's row from the year the step starts. Before the first of the
  two years the values are the start's; after the second, the end's.
- **Nudges** (▲▼) apply at every step, the same clicks.
- **Not for a file's schedule or a mystery population:** those have no sliders to change, and
  stay the same.
- **What follows the change.** The plot draws the first step's schedule, the last step's with
  broken lines and thin lines between, and stays in view while you draw the curves beside it.
  The table under it shows the step chosen beside its title (the first until another is
  chosen); Export's life tables have a block for each change. *Implied by the inputs* in the
  sidebar gives the first and the last step. The stable starting population is that of the first step's rates. On
  Results, the Growth rate view draws the long-run growth of each step's own rates: its
  distance from the growth in that step is the population's momentum. The Rates view draws
  the input TFR by step, and the pyramid's stable shape is that of the rates at the time shown.
  A forecast run's exact times follow each step's rates, and on Observation the two rate views
  draw the input of the first and the last step.
- **SPEHS is not changed by any of this.** It has its own mortality and migration, on
  SPEHS › Mortality & migration inputs, and its rates do not change over a run.
"""),
    Topic("pf-results", "Results", """
The page has nine views. The first five draw one measure over time, all the same way: the
projection, the forecast's runs, their mean and their band. A run that stopped early (more
than {max_alive} people alive) ends there, and the mean and the band then describe the
remaining runs.

**The measures.**

| Measure | Definition |
|---|---|
| Growth rate | ln(P(t+n)/P(t))/n per step, in % per year |
| Sex ratio | Males per 100 females |
| Dependency ratio | 100·(ages 0–14 + 65+)/(ages 15–64), split into child and old-age parts |
| CBR, CDR, net migration rate | Events in the step per 1,000 person-years, with person-years = n·(P(t)+P(t+n))/2 |
| TFR | n·Σ births by mother's age group / woman-years in that group. For the projection this is the input TFR exactly once every childbearing age group has women (an age group with no women counts as zero, so with the Young start it rises to the input over the first steps); it wanders around it in forecast runs |

The projection is the forecast's expected value for the numbers of people, births, deaths and
migrants, up to the projection's own small approximation ([The forecast](#gd-pf-forecast)). A
rate is a ratio of such numbers, so the mean of the runs' rates is close to the projection's
rate, not equal to it; in a very small population it can be visibly lower.

**The views.**

{views:res_tabs}
""", page="res"),
    Topic("ob-page", "Observation: an HDSS that visits people", """
Why observe, observed time and what observation does to the results hold for this HDSS and for
SPEHS's alike: they are on Guide › Observation & HDSS
([Why observe a simulated population](#gd-ob-why)).

**The rules of the fieldwork.**

- **Rounds.** Round 0 starts on day 0 and is the initial census. A new round starts every
  1/(rounds per year) years, and its fieldwork lasts the set number of months.
- **Visits.** The team follows the same route every round, so each person is visited on the
  same day of each round's fieldwork. A baby born here shares its mother's household and
  visit day.
- **Found or not.** Each round gets a chance of being found, drawn evenly between the two
  limits you set. At each visit, a person living here is found with that chance, independently
  of other visits. People not found may be found next round.
- **Enrollment.** A person is enrolled the first time they are found alive, whether at the
  census, after being born here, or after moving in. What they report about their past,
  including their date of birth and when they moved in, is taken as fact.
- **Births.** A baby born while its mother is under observation is registered from birth,
  because the mother reports the birth at her next visit. If the baby has died by then, the
  death is reported too.
- **Deaths.** The death of a registered person is recorded, with its date, at the first
  later visit that finds the household, up to 24 rounds later.
- **Moving out.** A registered person's departure is recorded the same way: the household
  reports it, with its date, at the first later visit that finds it, up to 24 rounds later.

- **A census.** Round 0 is the initial census. A repeated census is this fieldwork with
  one round a year, the fewest the page offers.

{controls:ob}

**The views.**

{views:ob_tabs}

In the browser version only, a run of more than 10 million person-years is too large to
observe, and the page says so.
""", page="ob"),
    Topic("pf-export", "Export", """
{controls:ex}

**What to export** offers:

- **Every table of the projection and the forecast, at once:** the six tables that follow, as
  one workbook (Excel), one JSON file, or a zip of files (CSV, text).
- **Summary by year**, for the projection and for the forecast runs: one row per step and one
  for the end, with the population by sex, the sex ratio and the dependency ratios in that
  year, and the births, deaths, migrants, growth rate, crude rates and TFR of the step that
  starts then.
- **Population by year, sex and age**, for the projection and for the forecast runs.
- **Input schedules:** the fertility, mortality and migration rates by age, from the model or
  file and after nudges, and the sex ratio at birth.
- **Life tables** used in the projection and the forecast.
- For one forecast run (one of the first {keep}, chosen in the card **One forecast run**, with
  the run's SPEHR database): **person records** (one row per person: sex, how and
  when they entered, their mother, how and when they left, with exact dates); the **event
  history** (every birth, death and move with its date and age); the HDSS record
  (**registered people and observed time**, **observation dates**, **fieldwork rounds**); and
  three SPEHR tables (the record's event history and observed intervals, and the complete
  history's event history).

The columns of every table are in [Data dictionaries](#gd-dd-projection); the download
buttons, of this page and every other, are listed in [Every download](#gd-sr-downloads).
""", help="ex"),
    Topic("pf-sources", "Where the schedules come from", """
- **SVD component models** for fertility and mortality, after Clark's SVD component models
  (e.g. Clark 2019, *Demography* 56(3), doi:10.1007/s13524-019-00785-3).
  - The components come from an uncentred SVD of UN World Population Prospects 2024
    estimates: {n_schedules} country-years (1950–2023) from {n_countries}
    countries with at least a million people.
  - *Mortality:* log nMx for single ages 0–100+, female and male stacked, so one set of
    weights moves both sexes. Component 1 is the level; components 2 and 3 are child vs.
    adult and young adult vs. old age. The RMS error is {mort_rmse} in log mx.
  - *Fertility:* the level is the TFR. The SVD describes the shape ASFR/TFR (ages 15–49),
    and components 2 and 3 are timing and spread.
  - Components 2 and 3 are gently smoothed and all three re-orthonormalised. Sliders are
    standardised weights spanning the 1st to 99th percentile of the WPP country-years.
- **A Rogers–Castro model migration schedule** for migration (Rogers & Castro 1981).
  - It has a childhood component, a labour-force peak and a small constant.
  - The labour-force peak is at the age you set. The childhood component starts at birth at
    the share of that peak you set, and falls by about a tenth with each year of age. The
    constant is 8% of the peak.
  - It is scaled so its largest value equals the chosen level.
  - It has a female-to-male ratio.
- **Mystery population** (sidebar). A code picks a real WPP country-year and hides its
  fertility and mortality until you reveal them. Migration stays under your control.
- **Your own file.** A CSV with one row per age (single years or five-year groups); the page's
  help gives the columns. Rates are per person per year: a file with rates far above any real
  population's (often rates per 1,000) is refused, with the row at fault. Until a file is
  chosen the sliders make the schedule and stay on the page; once a file makes it, they go.
"""),
    Topic("pf-projection", "The projection", """
This is the female-dominant cohort-component method (Preston, Heuveline & Guillot 2001,
ch. 6), extended to net migration. It has no chance in it: the same inputs always give the same
numbers.

- Each step, people move up one age group, multiplied by two factors:
  - the survival ratio nLx+n / nLx;
  - the migration factor exp(n·(nNx + nNx+n)/2).
- Births over the step are (n/2)·Σ nFx·[women at the start + women at the end].
  - They split by the sex ratio at birth.
  - A share L0/(n·l0) survive to the end of the step.
  - Those survivors migrate with factor exp(n·nN0/2).
"""),
    Topic("pf-forecast", "The forecast", """
The same rates, followed person by person, with chance, in continuous time. One pass through
the steps is a **forecast run**; the runs differ only in their random draws.

Over each step, everyone present takes part from the step's start, or from their birth or
arrival in it:

- *Death* comes at a time drawn from the death rates of their exact age.
- *Moving out:* where the net migration rate is negative, they move out at a time drawn from
  that rate, unless they die first.
- *Immigrants:* where it is positive, they bring immigrants at that rate while they are there,
  each a person of the same sex and exact age who arrives then.
- *Births:* a woman has births at the fertility rate of her exact age while she is there, each
  a girl or a boy by the sex ratio at birth.

A person meets the next age group's rates from their birthday into it, and those born or
arriving in a step take part from then on in the same way. People alive at the start have
exact ages spread within their age group as in a life table: a little denser at the young end,
noticeably so only where the death rate is high (in the open group, 100+, the years above 100
are drawn from its death rate, at most 30).

**The projection is the forecast's expected value, up to the projection's own approximation.**
The projection spreads a step's births over it from the women at its start and its end, and
treats the ages within each age group as a life table spreads them; a run follows each
person's exact age. After 100 years with 5-year steps, the mean of many runs is 0.2% below the
projection at the default fertility (total fertility rate 3.5) and 1.5% below at a total
fertility rate of 8; with 1-year steps it is within 0.1% at either. So the mean of many forecast
runs comes close to the projection, and single runs wander around it. Small populations wander
more and can die out.

**A limit of the forecast: birth spacing.** A woman's births come at random, at the rate of
her age, and nothing happens to her after a birth: no pregnancy, no time to recover. So the
totals and the rates are right, but her births can fall weeks apart: at the default settings
about 15% of the gaps between a woman's successive births are under nine months, and about 2%
under one month. Do not use the forecast for birth intervals or the timing of parity.
**SPEHS** does not let this happen: there a woman is pregnant for nine months and recovers
after each birth before she can conceive again, and has no twins, so its births to one woman
are never less than nine months apart.
"""),
    Topic("pf-dates", "Exact times of the forecast's events", """
A forecast run knows when everything in it happens: it draws an exact time for every birth,
death, arrival and departure as it goes ([The forecast](#gd-pf-forecast)). These times are what
the Observation page's HDSS observes, and what the microdata downloads hold.

- Counting people by exact age at each step boundary gives back the run's numbers exactly.
- Within a step, events fall as the rates spread them: deaths and births do not pile up at the
  start or the end of a step.
- Rates by exact age computed from a run recover the input rates, up to chance: births by the
  mother's age, deaths and moves at every age, with 1-year and 5-year steps alike.
- Each birth comes at its own time, so two births of one woman can be close together (see
  [The forecast](#gd-pf-forecast)).
"""),
)


# ----------------------------------------------------------------------------- Observation & HDSS

_OB = (
    Topic("ob-why", "Why observe a simulated population", """
Demographers rarely see a population whole. A census counts it on one day; a health and
demographic surveillance system (HDSS) visits every household a few times a year and writes
down who is there and what has happened since the last visit. Both miss people and learn of
events late, and what they miss is not a random sample of what happened.

A simulation knows everything, so it can show what observation does. The app runs a simulated
HDSS over a population whose **complete history** it also keeps, and writes both down in the
same form (a SPEHR database, see [SPEHR & downloads](#gd-sr-two)). Every rate can then be had
three ways:

| | What it is | Why it differs from the one above |
|---|---|---|
| **Input** | The rate you set (forecast), or the model's parameter (SPEHS) | |
| **Complete history** | The rate in this run's complete history | Chance: this run is one draw |
| **Record** | The rate from the HDSS record, counting only observed time and events | Observation: who was missed, and what was learned late or never |

There are two HDSSs in the app. They follow the same rules, with one difference: the
Observation page's visits **people**; SPEHS's visits **households**. Each is described with its
page, [Observation](#gd-ob-page) on Guide › Projection & forecast and
[One run's HDSS](#gd-ob-spehs) on Guide › SPEHS; this page holds what they share.
"""),
    Topic("ob-time", "Observed time", """
**Observed time** runs from enrollment to the last date the person was found alive (for a
baby, also the last date its mother reported it alive). If the
death or departure was recorded, it runs to the date of death or of the move instead. Babies
registered from birth are observed from birth. Time before enrollment does not count, even
though the person was alive then, because people who died before the team found them never
appear in the data. Analyses should count only this observed, alive time and the events inside
it.

In SPEHS a person can have several **observed intervals**: one begins at birth (a baby born
inside one of its mother's observed intervals, its end included) or at the first observation
(enrollment, or the first observation after moving in), and ends at a recorded death, a recorded
out-migration (its reported date) or the last observation.

A rate from the record is events inside the observed intervals, divided by the observed
person-years. Both the events and the time are counted the same way from the complete history
(everyone, all the time they were in the area), which is what makes the two comparable.
"""),
    Topic("ob-effects", "How observation changes the results", """
The record differs from the complete history in four ways. Knowing which is which says what an HDSS
can be trusted for. Every statement here can be seen in the app: the views that set the
complete history beside the record are named with each.

**1. What survives: rates of birth and death.**

Time before a person is enrolled is not observed, and nor are the events in it; people who
die or leave before the team finds them never appear at all. So the record has fewer people,
fewer person-years and fewer events than the complete history. But time and events are lost *together*,
so birth and death rates from the record are unbiased: they differ from the complete history's only by
chance, with a little more of it because there is less data. (Observation › Coverage, Death
rates and Fertility rates; SPEHS › One run › Rates.)

- **A missed visit in the middle of a record costs nothing.** Observed time runs from the
  first observation to the last, and what happened in between is reported at the next visit
  that finds the household, with its true date. So a lower chance of being found costs much
  less than it seems it should. Fewer rounds cost more: they lengthen the wait before
  enrollment and the unobserved time at the end.
- **A baby who is born and dies between two visits is recorded,** because the mother reports
  both. So infant mortality is not too low here. In a real HDSS such babies are easily left
  out, and it often is; in this respect the simulated HDSS is better than a real one.
- **Dates are exact.** Births, deaths, marriages and moves are recorded with their true dates. A
  real HDSS has reporting errors as well; this one has only omissions. Two dates in the analyses
  are not the event's own: an arrival counts from the first visit that sees the person, and an
  HIV infection seen by the serosurvey is placed midway between the last negative test and the
  first positive one.
- **HIV prevalence from the serosurvey is unbiased** too: consent does not depend on HIV
  status, so the people tested are a fair sample of those found. (One run › Overview and HIV.)

**2. What falls short: counts.**

| What | Why the record has fewer |
|---|---|
| People and person-years | Time before enrollment, and people never found |
| The population on a date | A person counts only between their first and last observation. At the start the HDSS has seen nobody (its first round takes months), so its first 1 January is empty and the next can be low; near the end, people not found in the last rounds have already dropped out. In between the two agree closely. (One run › Structure) |
| Moves (SPEHS) | An arrival is seen at the next visit that finds the household, and counts from then. Someone who leaves and comes back between two visits was never seen to be away: the two stays are recorded as one, and neither move is. Migration rates from the record are too low, more so with fewer rounds. (One run › Rates, "Rate of") |
| Marriages and separations (SPEHS) | A marriage that begins and ends between two observations is never recorded, and a separation is recorded only for a recorded marriage. Both rates are too low, separation more than marriage. (One run › Rates, "Rate of") |
| The formerly married (SPEHS) | The HDSS learns of a marriage only by seeing a spouse while it lasts. People widowed or separated before it first saw them count as never married, and a marriage ended by a death that was not recorded still counts as current. The share married is close to the complete history's; the share formerly married starts far too low and catches up slowly. (One run › Partnerships) |
| Household members (SPEHS) | The record knows where someone lives only between the visits that saw them there. A baby not yet seen, or someone who has moved house since the last visit, is counted in the population but in no household on that date, so recorded households are a little too small and a few children count as not living with their mother. (One run › Structure) |

**3. What is never seen.**

The HDSS asks about households, births, deaths, moves and marriages. It does not see affairs,
conceptions, pregnancy losses or HIV infections. So:

- its fertility is births only: the losses, a quarter of conceptions or more, are invisible
  (One run › Rates);
- its partner networks hold marriages only, small pieces of the one large network of marriages
  and affairs through which HIV spreads (One run › Networks);
- it knows HIV only through the tests of the serosurvey: who is positive, never who infected
  whom (One run › HIV).

**4. What is measured with error.**

- **HIV incidence from the serosurvey** counts seroconversions: a negative test followed by
  a positive one. The infection is known only to lie between the two, and is put at the
  midpoint; a person who refuses or is missed lengthens the gap; and time at risk runs only
  from the first negative test after age 15 to the last test before 50, so the youngest and
  oldest adults, who have the lowest incidence, are under-represented. Age by age it is close
  to the complete history's; overall it is a little high, more so with rarer serosurveys or lower consent.
- **Causes of death by verbal autopsy.** If the true share of deaths from AIDS is π, the
  share the VAs call AIDS is sensitivity × π + (1 − specificity) × (1 − π). With the starting
  values (80% and 90%) that is 0.8π + 0.1(1 − π): too high when π is below one third, too
  low above it, and 10% even when there is no HIV at all. Deaths with no VA have no cause.
  (One run › HIV; try "HIV at the start" 0 with "Infection from outside" 0.)

**The two ends of the record.** A record starts empty and ends ragged. A death or a move
after the household's last found visit is never reported, because there is no later visit to
report it at; the 24-round limit on late reports almost never matters, but the end of the
record always does. Few rounds and a low chance of being found widen both ends; a short record
loses the same time, which is a larger share of it.
(Observation › Coverage shows the two lines parting at each end.)

**How much.** Twenty SPEHS simulations of 15 years at the starting settings, each observed
three ways, give the record as a share of the complete history (the paper's section "What
observation does to the results" has the full table and the reasons):

| | Sparse: 1 round a year, 50 to 60% found | The starting fieldwork | Dense: 4 rounds a year, all found |
|---|---|---|---|
| Person-years | 82% | 96% | 98% |
| Births; deaths | 81%; 81% | 96%; 96% | 98%; 98% |
| Birth rate; death rate | 99%; 100% | 100%; 100% | 100%; 100% |
| Moves in; moves out | 75%; 71% | 92%; 92% | 97%; 96% |
| Marriages; separations | 65%; 52% | 89%; 83% | 95%; 91% |
| HIV prevalence from the tests | 100% | 100% | 100% |
| HIV incidence from the serosurvey | 106% | 102% | 100% |

- **The time lost is at the two ends, and is about (time between rounds) × (2 ÷ p − 1)**, p
  the mean chance of being found, for a person who lives in the area throughout: 0.56 years
  with the starting fieldwork (two rounds a year, 94% found on average), 2.6 years with the
  sparse one. It is an amount of time,
  not a share: a record twice as long loses half the share.
- **The formerly married are short whatever the fieldwork:** after one year the record has 6%
  of people aged 15 and over formerly married where the complete history has 19.5%, after five years 11%
  against 21%, and dense fieldwork changes this very little. What is missing is the history
  before the record.
- **The verbal autopsy** called 29.5% of deaths AIDS where the true share was 28.6% (the
  formula gives 30.0%).

**To see all this at once,** set a poor fieldwork (one round a year, 50 to 60% found) beside a
good one (four rounds, everyone found) on the same run: neither setting changes the
population, only what is recorded.
"""),
)


# ----------------------------------------------------------------------------- SPEHS

_PS = (
    Topic("ps-what", "What SPEHS is", """
SPEHS, the Structured Population Event History Simulator, is a model of the Gwembe Tonga of
southern Zambia (Clark 2001), with households, migration and a simulated HDSS, in monthly
steps. It was built to study how HIV changes a population.
Marriage uses hazards estimated from the Gwembe data, adjusted to Gwembe's proportions married;
affairs follow the survey literature.

Unlike the projection and the forecast, SPEHS does not take fertility, marriage or HIV as
inputs. It simulates the behaviour that produces them (unions, coital acts, conception,
infection), person by person, and their rates come out of that behaviour. Its only input
schedules are background mortality and migration, on its own page, SPEHS › Mortality &
migration inputs: SPEHS reads nothing of Projection & forecast.
"""),
    Topic("ps-run", "One run", """
The sidebar has three groups, titled by when their settings take effect.

**This run (press Run SPEHS)** (open at the start). These settings take effect when you press
**Run SPEHS**.

{controls:ps}

Under them the sidebar says what the run takes from SPEHS › Mortality & migration inputs
(where its background mortality comes from, with its life expectancy, and its migration, with
its rates), with a link there; after a run the top of the sidebar says how long it took and
the people at the start and the end, and that its events are on Overview.

**The HDSS's fieldwork (re-observes this run at once)** (folded) sets the simulated HDSS: see
[One run's HDSS](#gd-ob-spehs), the next topic. **Rates: periods and age groups (at once)**
(folded) sets how the rates are grouped. Both act on the run you have, without a new run: the same
population, observed or counted again.

{controls:ps_analysis}
""", page="ps"),
    Topic("ob-spehs", "One run's HDSS: visits to households", """
One run's HDSS visits households on a route, as Projection & forecast's Observation visits
people ([Observation](#gd-ob-page)). Its settings are the sidebar's second group, **The HDSS's
fieldwork (re-observes this run at once)**. What the two HDSSs share is on Guide › Observation
& HDSS ([Observed time](#gd-ob-time),
[How observation changes the results](#gd-ob-effects)).

- **Households,** not people, are found or missed in a round: everyone in a household that is
  found is seen, and nobody in one that is missed. A new household takes the route place of the
  one it split from. An emptied household is still visited for up to 24 rounds, so a death
  there can be reported.
- **A serosurvey:** in every k-th round, residents 15–49 who are found are offered an HIV test
  and accept with the consent probability.
- **Verbal autopsy (VA):** each recorded death gets a VA with the completion probability; it
  calls an AIDS death AIDS with the sensitivity, and another death "other" with the
  specificity.
- **Marriages** are recorded at the first observation of either spouse while the marriage
  lasts, with its date; a recorded marriage's separation at the first observation of either
  spouse after it. A marriage's end by a death is recorded only if that death was recorded.
- **Not recorded at all:** affairs, conceptions, pregnancy losses and HIV infections.

The fieldwork has its own random numbers, and changing a setting here observes the same
simulated population again at once, without a new run.

{controls:ps_hdss}
"""),
    Topic("ps-views", "The views of One run", """
All ten views are empty until the first run. Most set the complete history beside what the
HDSS recorded, so that each shows what observation kept and lost
([How observation changes the results](#gd-ob-effects)).

{views:ps_tabs}

#### The year-by-year table

**Year by year** (in Overview): one row per calendar year, for the complete history or for what
the HDSS recorded, with a download (the CSV in a zip with a README).

- The complete history gives the population at the start of each year, on the day the record
  began (1 January unless you change the calendar date of year 0): people in the area and away,
  households, the shares married, in an affair, polygynous and HIV-positive. These come from the
  run's yearly snapshots.
- Both give the year's person-years, births, deaths, birth and death rates, migrations,
  marriages and separations, from the SPEHR analyses with 1-year periods, so the two count
  alike: events to people while they are observed (in the complete history, while in the area),
  per 1,000 person-years observed.
- The complete history adds AIDS deaths, affairs and HIV infections; the record adds AIDS
  deaths by verbal autopsy and the serosurvey's tests.
"""),
    Topic("ps-scenarios", "Scenarios", """
Two settings of the SPEHS model, A and B, run side by side. Each has six levers in two
groups. **Partnerships:** affair activity (× the model's levels), the casual share of affairs
and marriage (× the model's odds at every age). **HIV:** HIV at the start (the percentage of
ages 15–49 infected), transmission per sex act (× the model's) and infection from outside the
population (a month, ages 15–48). Everything that sets a scenario's HIV is in its card, so A
and B can differ in any of it; the sidebar holds only what the two share. All but HIV at the
start are values in the model's parameter tables. B starts with affair activity at 0.5, half
of A's 1; every other lever starts at the model's value in both. The results by year can be
downloaded, with both sets of levers and the seeds.

Each scenario runs several times with the seeds 1, 2, 3, ... (the first seed can be changed, to
any number or text; the next runs' seeds are the numbers after it),
and A and B use the same seeds, so each pair of runs starts alike. Once a lever changes one
event the two runs part, and their difference then carries chance too: the bands show how much.
The numbers come from each run's complete history, through the same SPEHR analyses as
SPEHS › One run (1-year periods).

No HDSS is run here: Scenarios compares what happened, not what was observed. Background
mortality and migration are those of SPEHS › Mortality & migration inputs, the same as One
run's, and the calendar starts on 1 January 2025.

**The sidebar.**

{controls:sc}

**The levers,** one card for each scenario. A scenario with no HIV at the start and no
infection from outside has no HIV: its prevalence and incidence are 0.

{controls:sc_levers}

**The views.**

{views:sc_tabs}
""", page="sc"),
    Topic("ps-inputs", "Mortality & migration inputs", """
- **The same models as Projection & forecast's,** with the same labels, ranges and starting
  values ([Where the schedules come from](#gd-pf-sources)): an SVD model of the UN's death
  rates, and a Rogers–Castro migration schedule; a file of your own has the same columns. The
  sliders are this page's own: moving them changes nothing there, and nothing there changes
  them (a nudge or a mystery population included).
- **A settings file from an earlier version** sets this page too. Those versions took SPEHS's
  rates from Projection & forecast's Mortality and Migration pages, with One run and Scenarios
  each choosing whether to; loading such a file sets this page from those choices and sliders.

**Mortality.**

{controls:sm}

**Migration.**

{controls:sn}
""", page="sm"),
    Topic("ps-month", "What happens each month", """
**Each month:** migration, deaths, marriages, affairs, separations, coital acts and
conceptions, births, HIV transmission, infection from outside. Every event gets an exact time
within its month. Fertility comes from the model, not from an input schedule. A
woman is pregnant for nine months and recovers after a birth before she can conceive again,
so her births are realistically spaced (unlike the forecast's).
"""),
    Topic("ps-model", "The model, process by process", """
VL is viral load (0 to 1), SD sex drive (1 to 5, drawn at birth).

- **Marriage:** cells of woman's age × man's age × his wives (0, 1, 2+), 437 cells to age 79;
  the Gwembe probabilities × an odds multiplier by age group (no boy under 15 marries) ×
  (1 − VL^0.75) for each partner. No unions between close kin. A man's first wife and he form
  a household; later wives join it.
- **Affairs:** each month a person is eligible with probability 0.2·L·((SD − 1)/4)^k (women
  L 2.6, k 5.5; men L 5, k 2.5), rising from 0 at age 13 to full at 20, × 0.01 for a married
  woman and 0.55 for a married man, and falling after 25 (women) or 22 (men). Affair cells
  (ages 10–69) pair eligible people, most likely with the man 4 years older and similar sex
  drives. A couple's affair becomes their marriage if they marry.
- **Separation:** marriages by the Sx tables (children 0, 1–2, 3+, and duration); 60% of
  affairs are casual and last a month, the rest end at 0.055 a month (mean 18 months); more
  when a partner is infected. A wife who leaves takes her children under 15 and forms a
  household.
- **Coital acts:** 26 days a month at a daily probability by both ages (higher in affairs with
  high sex drives, lower with HIV).
- **Fertility:** conception from the month's acts in all her unions (0.3 at 26 acts), × a ramp
  from 0 at age 13 to 1 at 21, a Coale–Trussell age factor (m = 0.6) and (1 − VL^0.5); the
  father drawn by acts. A quarter of pregnancies miscarry (more with HIV). Births 9 months and
  miscarriages 2 months after conception; fecundity then returns with a monthly probability
  that reaches one half 12 months after a birth, 4 after a miscarriage.
- **HIV:** viral load by months since infection (about 0.05 in the first year, rising to 1 at
  12.5 years; a faster curve for children under 5). Per-act transmission VL × 0.09 (man to
  woman) or 0.06 (woman to man); mother-to-child at birth 0.2 + 0.8·VL^0.75; death probability
  1 − (1 − background)(1 − VL³); infection from outside the population 0.00015 a month at ages
  15–48 (the slider's 1.5 per 10,000).
- **Two of these are the simulator's assumptions, and strong ones.** Transmission per sex act,
  averaged over the first eight years of infection, is about ten times what was measured in
  couples in Rakai, Uganda (about 0.001 per act). And an infected partner makes a couple more
  likely to separate from the first month of infection, years before anyone is ill. Both shape
  every result with HIV.
- **Background mortality:** the Gwembe table (the default), or the rates of SPEHS ›
  Mortality & migration inputs by single years of age. A run tests each person once a month,
  from the month after birth, at the mean rate of an age group (0, 1–4, 5–9, …). The life
  expectancy shown on that page is worked out the same way, so it is what a run without HIV has.

The paper gives each of these as equations, with the parameter tables.
"""),
    Topic("ps-households", "Households and migration", """
**Households at the start** are those the household rules above would have made over the base
population's recorded history (its weddings, separations, deaths and births, replayed in
order): 546 households, 4.6 people on average. With no HIV and no migration that size holds;
with the default migration it settles near 4.3, because some people are then away and adult
newcomers start households of one. At the default settings it falls, to about 3.4 after 15
years. Most of that is a result of HIV, not of the start: HIV breaks up marriages (each separation forms a
household), lowers births and raises deaths.

**Migration,** unless SPEHS › Mortality & migration inputs has none, uses that page's out-
and in-rates, by single years of age (so the peak is the slider's, not a 5-year group's
mean). A
migrant leaves alone and keeps their unions. Arrivals are former residents of the same sex and
year of age first (someone who is away), then newcomers. People away age, can die and be infected at random, and their
unions can end, but they form no unions and have no coital acts.

**Migration depends on the size of the population.** Someone returns only if a person of the
right sex and year of age is away. In a larger population there more often is one. So more
arrivals are returners, and fewer people stay away. After 15 years at the default settings:

| Copies of the base population | Away, of the living | Returners, of all arrivals |
|---:|---:|---:|
| 1 | 3.4% | 45% |
| 2 | 2.6% | 57% |
| 4 | 1.9% | 69% |
| 8 | 1.4% | 78% |

The share of returners also grows with the years, as more people are away to return: over 40 years with one copy it is
62%. This comes from the rule, and says nothing about real migration. Compare runs with the same
number of copies.

**Causes of death.** Each death is AIDS or other, by the share of its risk that came from HIV
(a death that either cause could have brought counts as AIDS half the time).
"""),
    Topic("ps-start", "The start", """
A simulation starts from whole copies of the SPEHS base population (2,524 people, 437
marriages, 98 affairs); then HIV in the chosen share of residents 15–49, when the record
starts.

- The base population was grown by this model from 30 founders, with no HIV and no migration,
  and is the most typical of those of about this size among a thousand grown this way.
- So a simulation with no HIV and no migration starts in the model's steady state, and nothing
  in it settles first: 9% of women and 12% of men aged 15–49 are in an affair at the start, as
  in the long run.
- Every run, whatever its seed, starts from the same 2,524 people, so its first year has their
  peculiarities. Births by age show it: 44 per 1,000 women aged 45–49 in the first year and 18
  later, and 223 at ages 25–29 against 306 (runs with no HIV and no migration). The total
  fertility rate is the same, 6.2. For births by age, leave out the first year.
- With the default migration a little does settle, since nobody is away at the start: over 20
  to 30 years about 4% of people come to be away and household size falls by about 0.3.
- The people infected at the start are like the infected people of the model's settled epidemic,
  in sex, age and time since infection, so deaths from AIDS are at their usual level from the
  first year.
- With HIV the first years do change, because HIV is put into marriages and affairs that formed
  without it. Many marriages with an infected partner break up (about three times as many
  divorces in the first year as later), and there are more new infections in the first year than
  in the next few; the share married, fertility and household size fall. The levels that follow
  are the model's result; the first years' burst belongs to the way a run starts, so do not read
  it as the course of an epidemic.
"""),
)


# ----------------------------------------------------------------------------- SPEHR & downloads

_SR = (
    Topic("sr-downloads", "Every download", """
Every download button of the app, by section. File names start with `popsims_` (SPEHS's with
`popsims_spehs_`).

**Projection & forecast.**

{downloads:pf}

**SPEHS.**

{downloads:ps}

**Save & load.**

{downloads:settings}

**Every download says what made it and what its columns mean.** It records the app's version,
the date, the seed and every setting that decides its content, and carries its own copy of the
data dictionaries, for the tables in it. (The exceptions are files made to be loaded again: the
three schedule files of the Fertility, Mortality and Migration pages, which are plain CSV, and
a settings file, which is itself the settings, with the app's version and the date.)

- An Excel workbook, a JSON file and a DuckDB database hold them as two tables:
  **Run_Settings** (Group, Setting, Value) and **Data_Dictionary** (Table, Column, Meaning).
- Every other download (a CSV or text table, the SPEHS year-by-year table, a SPEHS table on its
  own, the network, the Scenarios table) is a zip: the data file, unchanged, and a
  **README.txt** with the same settings and dictionary. A CSV file gets no comment lines,
  because Excel and R would read them as data.
- An Excel sheet holds at most 1,048,575 rows below its header. A longer table (the HDSS's
  visits of a large forecast run, say) is not offered in Excel, with a note; CSV, JSON and
  text have no limit. Text gives six significant figures, and a number of a million or more
  whole.
- The forecast's tables record the settings the forecast last ran with, which can differ
  from those on screen. A mystery population's record gives its code; its fertility and
  mortality are written only once they are revealed.
- A database is refused when building it would take more than {db_limit} GB of memory
  (0.25 GB plus 5 GB for each million person-years of the run: about 750,000 person-years in
  the desktop program, 300,000 in the browser), with a note saying how to make the run smaller.
  So is SPEHS's network. In the desktop program a button under the note, **Download anyway…**,
  asks for it all the same: if this computer appears able to build it, two warnings come
  first, then the file is prepared (with a progress window) and offered with its own button,
  **Save …** ([The desktop program and the browser version](#gd-versions)).

The same seed always gives the same runs, so a class can share results.
"""),
    Topic("sr-two", "Two databases for every run", """
SPEHS writes two databases in the schema of SPEHR, the Structured Population Event History
Register, as in the SPEHR 2.0 example databases (Clark 2006, *Demographic Research* 15(7)): the **complete history** (a perfect register: affairs,
pregnancies, infections, true causes of death) and the **HDSS record** (households,
marriages and separations, births, deaths with the VA cause, moves, HIV tests). A forecast run
watched by the Observation page is written the same way.

Their meaning is in the metadata tables each one carries (version {metadata}): one influence
type per role (mother or father at a birth), each with its counterpart (who is on the other
side); analysis concepts naming the influence types each analysis counts; "Refers to", for an
influence after its state ended (a father who died before the birth); and an event type of its
own for the end of the record. Rust builds each database and checks it against its metadata.
The analyses run in Rust; the same analyses are kept in SQL, and a test checks that both
agree. The DuckDB download holds them as SQL tables and views, with the checks
Check_Influences, Check_State_Lives and Check_During (empty if all is well).
"""),
    Topic("sr-counting", "What the analyses count", """
The analyses count only what was observed. An event, a test or a birth counts if it falls
within one of the person's observed intervals, its ends included; an in-migration counts at
the first observation after it. A person seen only once has an interval of length zero: no
person-time, but the events seen then count. Person-time is counted to the second, and ends at
death.

From the complete history the same analyses count everyone for all the time they were in the
area, so a table from the complete history and the same table from the record differ only by what the HDSS
missed.
"""),
    Topic("sr-tables", "The event-history tables and the rates", """
- **A_Observed_Episodes**, the observed event history (the table to start with): each observed
  interval cut at every event in it (a birth, a death, a move, a marriage, ...), one row per
  piece, with Start, Start_Event, Stop and Stop_Event, the other person of the stop event (the
  child of a birth, the spouse of a marriage) and the ages at Start and Stop. Every event is a
  Stop_Event exactly once (an in-migration or the person's own birth, "Born", is the
  Start_Event of an interval's first piece; in the HDSS's record an in-migration there is
  labelled "first observation after in-migration"), and the pieces add up to the observed
  person-time. Exposure by age and time is the pieces' time split by age and calendar period;
  events by age and time are the pieces counted by Stop_Event, at Stop and Age_Stop, plus
  the in-migrations that begin an interval (the first piece's Start_Event), at Start and
  Age_Start. From the complete history it is each person's whole life in the area. From the forecast,
  a woman's births can be unrealistically close together (see
  [The forecast](#gd-pf-forecast)); from SPEHS they cannot.
- **A_Observed_Intervals:** one row per interval, with how it began and ended.
- **A_Observed_Event_Histories:** every event of each person within each observed interval,
  with the observation action, details (cause, VA cause, test result), the date it was
  recorded and the other person (the counterpart: the baby for a parent, the mother for a
  baby, the spouse at a wedding, the source of an infection).
- **A_Time_Sex_Age_Rates:** births by the parent's sex (mothers' in women's rows, fathers' in
  men's), deaths, person-years, and Fx and Mx per 1,000 (empty where there is no person-time).
- **A_Time_Sex_Age_Event_Rates:** rates of every kind of event (births by the parent's sex,
  deaths by cause, marriages, separations, affairs, migration, HIV infections other than
  mother-to-child) per 1,000 person-years observed; every kind is listed, with zeros.
- **A_HIV_Prevalence** (tests, or HIV-positive person-time) and **A_HIV_Incidence**, by source:
  infections among those not yet infected (complete history); mother-to-child infections
  (transmitted by the person's mother, at birth in SPEHS), counted apart, with no rate; and
  seroconversions between tests (serosurvey), at most one a person, at risk only while
  observed. In a run with no HIV the complete history gives prevalence 0 and incidence 0,
  with everyone at risk: its database says that it holds every infection. A database that
  does not say so and records no infection leaves both empty, since it cannot tell "no HIV"
  from "HIV not recorded".
- **A_Dropped_Influences:** any influence row the analyses could not read (empty if all is
  well).
"""),
    Topic("sr-counts", "Counts on 1 January: population, households, mothers, marital status", """
Three tables count the population on 1 January of each year (each period's first instant; a
fourth, on marital status, follows). In the HDSS record, the first period starts
before the first visit, so its count is empty: nobody is observed yet.

- **A_Time_Sex_Age_Population:** everyone alive and observed then (in the complete history,
  in the area), by sex and age.
- **A_Time_Household_Sizes:** households by size, a person's household being the one where
  their residence is current then (in the record, between the visits that saw it).
- **A_Time_Age_Mothers:** everyone counted, by age and where their mother is: in their
  household, alive elsewhere, dead, or not known. In the complete history a mother who died
  before the record began is dead from the first day; the HDSS does not know of her, so in its
  record she is not known.

The **Structure** view of SPEHS › One run draws them, the complete history beside the record:
pyramids, households by size, and by year the dependency ratio, the mean household size and
children living with their mother or whose mother has died.

**A_Time_Sex_Age_Marital_Status** counts the same people by marital status: married to one
spouse or to two or more, formerly married (widowed or separated), never married. The
Partnerships view draws the proportions married by age against the Gwembe sample (1957–95),
and by year the share of women married, polygyny, the singulate mean age at marriage and the
share of women formerly married. The complete history holds every marriage, those that ended
before the record too. The HDSS's record does not: it learns of a marriage only by seeing a
spouse while it lasts, so people widowed or separated before it first saw them count as
never married there, a real left truncation.
"""),
    Topic("sr-hiv", "Infection sources and fertility by year", """
**A_Time_Sex_Age_Infection_Sources** gives every HIV infection by its source: a spouse or an
affair partner (by the union the transmission happened in), the mother at birth, or no one
(infection from outside the population). The HIV view draws them by year and by age and sex.
The HDSS records no infections, so only the complete history has them.

The **Rates** view also draws fertility by year, from A_Time_Sex_Age_Rates and
A_Time_Sex_Age_Event_Rates with 1-year periods: the total fertility rate and the mean age at
childbearing against the Gwembe sample (Table 39), and conceptions, births and pregnancy losses
per 1,000 women 15–49. The HDSS records births, but not conceptions or losses.
"""),
    Topic("sr-graph", "Relations, kin and partner networks", """
SPEHR is a graph: events link the states they influence, and the metadata declares which
influences in one event relate two people (each influence type's counterpart). Four tables
read it as one:

- **A_Relations:** every pair of people an event relates: mother and child, father and child,
  wife and husband, two partners in an affair, the infected and the person who infected them.
- **A_Kin:** each person's ancestors to great-grandparents, one row per line of descent ("FM",
  the mother's father).
- **A_Partners:** the two members of each union of the record, marriage or affair (a
  marriage that ended before the record began is in the marital-status table, not here).
- **A_Partner_Networks:** the network each person with a partner belongs to (partners,
  partners' partners and so on, over the whole record) and its size.

The **Networks** view draws them, the complete history beside the HDSS record: the
partner networks by size (one network holds most people in the complete history; the HDSS,
which sees marriages but not affairs, records small pieces of it), and one person's family
tree, partners and transmission chain. The Export view downloads the whole network as
GraphML, for Gephi or Cytoscape.
"""),
    Topic("sr-periods", "Periods and age groups", """
AD_Time_Intervals and AD_Age_Groups set the periods and age groups: calendar periods from the
start of the record to its end. Five-year periods start in years divisible by 5 (2025-2029,
2030-2034, …). A record of 15 years of 365.25 days ends at 18:00 on 1 January; those hours
belong to the last year.
"""),
)


# ----------------------------------------------------------------------------- Data dictionaries

_DD = (
    Topic("dd-first", "Three things to know before using the SPEHR tables", """
- {person_id} {key_lookup}
- {births_twice}
- {first_instant}

{units}
"""),
    Topic("dd-projection", "The projection and the forecast (Results, Export)", """
{dict_projection}

**SPEHR, HDSS record: event history** and **observed intervals**, and **SPEHR, complete
history: event history**: one forecast run as a SPEHR database, the same tables SPEHS gives (see
[SPEHR & downloads](#gd-sr-tables)): A_Observed_Episodes from the HDSS record and from
the complete history, and A_Observed_Intervals. Export's **One forecast run** card gives the
whole SPEHR database of the run (the complete history, the HDSS record or both) as DuckDB, CSV
or JSON, with every analysis table.
"""),
    Topic("dd-spehr", "SPEHS and the SPEHR databases", "{dict_spehr}"),
    Topic("dd-other", "SPEHS year by year, and Scenarios", "{dict_other}"),
)

GUIDE = dict(zip(PAGES[PG][1], (_START, _PF, _OB, _PS, _SR, _DD)))
#: the topics that begin a section's second part, "How it works": what is behind the pages
#: that the first part takes in the app's order (Sam's decision 7, 2026-12-09)
HOW = ("pf-sources", "ps-month")
HOW_TITLE = "How it works"
#: where each of the app's pages is described: its guide key (guides.TABS) -> (Guide page, topic)
WHERE = {t.page: (name, t) for name, topics in GUIDE.items() for t in topics if t.page}


# ----------------------------------------------------------------------------- the texts' values

def paper_link():
    """The link to the paper, or where to find it when this copy does not carry it."""
    if PAPER.is_file():
        mb = PAPER.stat().st_size / 2**20
        return ui.div(
            ui.tags.a(f"{PAPER_TITLE} (PDF, {mb:.1f} MB)", href=f"www/{PAPER_FILE}",
                      target="_blank", rel="noopener", id="gd_paper"),
            ui.div("It opens in your browser; this copy of the app carries it, so it needs no "
                   "internet.", class_="small text-muted"),
            class_="paper-link")
    return ui.div(ui.strong(PAPER_TITLE), ui.div(
        "This copy of the app does not carry the paper. It is in the repository: ",
        ui.tags.a(PAPER_URL, href=PAPER_URL, target="_blank", rel="noopener"),
        class_="small text-muted"), class_="paper-link")


def values(page_inputs):
    """What the texts' `{name}` stand for: the app's constants (as help.py's), the tables drawn
    from the app's inputs and views, and the dictionaries."""
    import about
    import settings

    out = dict(help.values())
    out |= {
        "guides": "\n".join(f"- **{where(*guides.TABS[k][0])}:** {g.title} ({len(g.steps)} "
                            "steps)" for k, g in guides.GUIDES.items()),
        "settings_what": settings.WHAT.strip(),
        "this_copy": "the browser version" if IN_BROWSER else "the desktop program, or a copy "
                     "run from the source (the desktop program's limits)",
        "max_alive": f"{MAX_ALIVE:,}", "keep": str(MAX_KEEP_MICRO),
        "db_limit": f"{DB_LIMIT_GB:g}",
        "n_schedules": f"{_I['n_schedules']:,}", "n_countries": str(_I["n_countries"]),
        "mort_rmse": f"{_I['mort_rmse_log']:.2f}",
        "metadata": about.metadata_version(),
        "releases": f"{about.REPOSITORY}/releases/latest",
        "api_doc": f"{about.REPOSITORY}/blob/main/apps/teaching/API.md",
        "person_id": dictionary.PERSON_ID, "key_lookup": dictionary.KEY_LOOKUP,
        "births_twice": dictionary.BIRTHS_TWICE, "first_instant": dictionary.FIRST_INSTANT,
        "units": dictionary.UNITS,
        "dict_projection": dictionary.markdown(dictionary.PROJECTION, dictionary.SHARED_NOTES),
        "dict_spehr": dictionary.markdown(dictionary.SPEHR, dictionary.SHARED_NOTES),
        "dict_other": dictionary.markdown(dictionary.OTHER, dictionary.SHARED_NOTES),
    }
    out |= {f"controls:{k}": guide_parts.controls(k, page_inputs) for k in guide_parts.GROUPS}
    out |= {f"views:{k}": guide_parts.views(k, page_inputs) for k in guide_parts.VIEWS}
    out |= {f"downloads:{k}": guide_parts.downloads(k) for k in guide_parts.DOWNLOADS}
    return out


_NAME = re.compile(r"\{([a-z_0-9:]+)\}")


def fill(text, vals):
    """`text` with each `{name}` replaced (a name the Guide does not know is an error; braces
    in the dictionaries' own text are left alone)."""
    return _NAME.sub(lambda m: str(vals[m.group(1)]), text)


def page_help(k):
    """A page's help as Markdown (help.py's text: the same as the page's own Help)."""
    h = help.HELP[k]
    how = "\n".join(f"{i}. {help.fill(s)}" for i, s in enumerate(h.how, 1))
    return (f"{help.fill(h.what)}\n\n**How to use it**\n\n{how}\n\n"
            f"**How to read it**\n\n{help.fill(h.read)}\n\n**Limits**\n\n{help.fill(h.limits)}\n")


# ----------------------------------------------------------------------------- the pages

def _topic(t, vals):
    parts = [ui.h3(t.title)]
    if t.page:
        g = guides.GUIDES[t.page]
        parts.append(ui.div(ui.input_action_link(f"gd_open_{t.page}",
                                                 f"Open {where(*guides.TABS[t.page][0])}"),
                            f" · guided example: {g.title} ({len(g.steps)} steps)",
                            class_="guide-open"))
    if t.help_key:
        parts.append(ui.markdown(page_help(t.help_key)))
    if t.key == "paper":
        before, after = t.text.split("{paper}")
        parts += [ui.markdown(fill(before, vals)), paper_link(), ui.markdown(fill(after, vals))]
    elif t.key == "first":
        # the guided examples as links that open each page and start its example (the UI
        # audit, X-4: they were listed, not linked)
        before, after = t.text.split("{guides}")
        parts += [ui.markdown(fill(before, vals)), ui.tags.ul(*[
            ui.tags.li(ui.input_action_link(f"gd_try_{k}", where(*guides.TABS[k][0])),
                       f": {g.title} ({len(g.steps)} steps)")
            for k, g in guides.GUIDES.items()]), ui.markdown(fill(after, vals))]
    else:
        parts.append(ui.markdown(fill(t.text, vals)))
    return ui.tags.section(*parts, id=f"gd-{t.key}")


def markdown(name, page_inputs):
    """A page of the Guide as Markdown (the tests read it; the link to the paper is left out)."""
    vals = values(page_inputs) | {"paper": ""}
    return "\n\n".join((f"## {HOW_TITLE}\n\n" if t.key in HOW else "") + f"### {t.title}\n\n"
                       + (page_help(t.help_key) if t.help_key else "") + fill(t.text, vals)
                       for t in GUIDE[name])


def page(name, page_inputs):
    """One page of the Guide: the topics, with the list of them beside them, which stays in view
    (above them on a narrow screen: the UI audit, X-10)."""
    vals = values(page_inputs)
    text, links = [], [ui.div("On this page", class_="guide-toc-head")]
    for t in GUIDE[name]:
        if t.key in HOW:
            text.append(ui.h2(HOW_TITLE, class_="guide-part"))
            links.append(ui.div(HOW_TITLE, class_="guide-toc-part"))
        text.append(_topic(t, vals))
        links.append(ui.tags.a(t.title, href=f"#gd-{t.key}"))
    toc = ui.tags.nav(*links, class_="guide-toc", **{"aria-label": "On this page"})
    return ui.div(ui.div(*text, class_="guide-text"), toc, class_="guide-page")


def panels(page_inputs):
    """The Guide's pages, for common.section_pages."""
    return [ui.nav_panel(name, page(name, page_inputs)) for name in GUIDE]


def server(input, session):
    """The Guide's links to the app's pages, and Start here's links that also start a page's
    guided example. (Each page's link from its Help to the Guide is a plain link to the topic,
    `#gd-...`, which common.NAV_JS follows.)"""
    def _open(k):
        @reactive.effect
        @reactive.event(input[f"gd_open_{k}"])
        def _():
            goto(*guides.TABS[k][0])

        @reactive.effect
        @reactive.event(input[f"gd_try_{k}"])
        async def _():
            goto(*guides.TABS[k][0])
            # the browser presses the page's ▶ Guided example (guides.GUIDE_JS)
            await session.send_custom_message("guide-click",
                                              {"id": f"g_{k}_start", "delay": 300})

    for k in WHERE:
        _open(k)


__all__ = ["GUIDE", "HOW", "WHERE", "PF", "PS", "page", "panels", "server"]
