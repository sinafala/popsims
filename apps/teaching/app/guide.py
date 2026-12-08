"""The Guide section: how to use the app, and how its simulators and their observation work.

A page for each part of the app (common.PAGES), each a list of topics with a list of them at
its top. What is here, and where each fact comes from:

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

import dictionary
import guide_parts
import guides
import help
import svd_components
from common import (DB_LIMIT_GB, IN_BROWSER, MAX_ALIVE, MAX_KEEP_MICRO, PAGES, PAPER_FILE, PF, PG,
                    PS, WWW, goto, where)

_I = svd_components.INFO
PAPER = WWW / PAPER_FILE
PAPER_TITLE = ("The popsims simulators: the cohort-component projection, the stochastic "
               "forecast, and SPEHS")
REPOSITORY = "https://github.com/sinafala/popsims"


@dataclass(frozen=True)
class Topic:
    """One topic of a Guide page: its `key` (the anchor, unique in the Guide), `title`, Markdown
    `text`, and `page`: the key (guides.TABS) of the app's page it describes, if it is one."""

    key: str
    title: str
    text: str
    page: str | None = None


# ----------------------------------------------------------------------------- Start here

_START = (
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
happened: "truth") and the **record** (what the HDSS wrote down), so you can compare a rate
three ways: the input, the truth and the record.
"""),
    Topic("layout", "How the app is laid out", """
The bar at the top has a **section** for each simulator, then Guide, Settings and About. A
section has a
row of **pages**, and a page can have **views** (the tabs inside it). This Guide writes a page
as "Projection & forecast › Mortality".

- **Projection & forecast:** the projection and the forecast. Its pages are **Fertility**,
  **Mortality** and **Migration** (the schedules), **Results**, **Observation** (a simulated
  HDSS watching one forecast run) and **Export**. One sidebar holds the settings all six pages
  share, and the forecast's Run button.
- **SPEHS:** **One run** runs the simulation and observes it with a simulated HDSS, with views
  of the results and an export; **Scenarios** runs two settings of it, A and B, side by side.
  Each page has its own sidebar and Run button.
- **Guide:** this text, a page for each part of the app.
- **Settings:** save every setting of the two sections to one file, and load a saved file
  (below, "Saving and loading settings").
- **About:** who made the app, how to cite it, its licences, and what this copy runs on.

**A sidebar belongs to the Run button at its top** and sits inside its own section: nothing in
Projection & forecast's sidebar changes a SPEHS run, with two exceptions that SPEHS's sidebars
name. SPEHS can use two of Projection & forecast's pages: **Migration** (on by default) and
**Mortality** (if chosen as its background mortality). Its sidebars say which, with a link to
each page. It takes their rates by single years of age, after the ▲▼ changes, whatever
"Age groups and time step" is. It never uses Fertility: SPEHS makes its own births, and
nothing on that page can change or stop a SPEHS run.
"""),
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

The guided examples, in a good order for a first visit:

{guides}
"""),
    Topic("pagetools", "On every page: the summary, the guided example and Help", """
Each working page opens with a line on what it does, a green **▶ Guided example** button and a
folded **Help** (how to use the page, how to read it, and its limits).

- A guided example sets the page's inputs step by step and explains what the page then shows.
  **Back** and **Next** move between the steps; **Leave the guide** keeps the last step's
  settings, to go on from there.
- A guide sets every input it uses, on its page and the others, and clears the ▲▼ nudges. So
  starting a guide replaces what you had set.
- Where a guide needs a run (SPEHS, Scenarios), it presses Run for you and waits.
"""),
    Topic("reading", "Reading the figures: colours, lines and names", """
Every figure has a legend. These rules hold throughout.

| Where | What you see | Meaning |
|---|---|---|
| Everywhere | Orange and blue | Women and men, wherever a figure separates the sexes |
| The schedule pages | Thick line | The schedule from the sliders or the file |
| | Thinner, paler line | The schedule after your ▲▼ nudges: what the projection and the forecast use |
| Results | Black | The projection |
| | Blue | Forecast runs (thin lines), their mean (dashed) and the band of their middle 90% (with 10 runs or more) |
| Observation, SPEHS | Thick black | An input, drawn for comparison |
| | Grey or black; **dashed** where colour shows sex | The complete history: what happened |
| | Blue; **solid** where colour shows sex | What the HDSS recorded |
| Scenarios | Blue and orange | Scenario A and scenario B: the line is the mean of the runs, the band their range |
| | Red and blue surface | B − A: red where B is higher, blue where it is lower |

**Two names for each side.** The app calls what happened the *complete history* or the
*truth*, and what the HDSS wrote down the *record*, *recorded* or *observed*; on the HIV
figures the record is the *serosurvey*.

**Time.** Results, Observation and the Overview of SPEHS count years since the start. The
by-year figures and tables of SPEHS use calendar years, from the "Calendar date of year 0";
counts "on a date" there are on 1 January. Rates are per person-year unless a figure says per
1,000. The 3D surfaces can be dragged to rotate.
"""),
    Topic("seeds", "Seeds: the same run again", """
Every source of chance starts from a **seed**, a whole number you can set. The same seed and
the same settings always give the same runs, on any computer and in the browser, so a class can
share results: give everyone the settings and the seed.

- The forecast's runs use the seed in Projection & forecast's sidebar; run *k* always gets the
  same random numbers, whatever the number of runs.
- The exact dates of a forecast run's events, and the HDSS's fieldwork, use random numbers of
  their own: they never change the runs.
- A SPEHS simulation has its seed. Its HDSS draws random numbers of its own, set by the same
  seed, so changing the fieldwork observes the same population again and never changes it.
- Scenarios A and B use the same seeds, run for run, so their difference comes from the levers
  and not from chance.

Every download records its seeds and settings.
"""),
    Topic("settings", "Saving and loading settings", """
**Settings** (in the bar at the top) saves every setting of the two sections to one small
file, `popsims_settings.json`, and loads a saved file: the sidebars, the three schedule pages
with their ▲▼ changes, Results, Observation, One run and Scenarios. With the same settings and
seeds the runs are the same, so a file is a way to carry on later, or to hand a class the same
starting point.

- **Loading runs nothing by itself,** except what always follows the inputs: the projection,
  and the forecast while "Re-run when inputs change" is on. SPEHS and Scenarios wait for their
  Run buttons.
- **A schedule file of your own is not in a settings file.** Loading names the page that needs
  its file chosen again; until then that page's sliders make the schedule.
- **A mystery population loads hidden.**
- **The choices offered only after a run** (the run observed, a year, a period) are not
  settings: they start as they do after any run.
- A value a copy of the app cannot take (the browser version's limits are lower) is left as it
  was, and the page says which.

{downloads:settings}

{controls:settings}

A settings file is not the record of a result: every download carries the settings that made
it (SPEHR & downloads, "What every download carries").
"""),
    Topic("versions", "The desktop program and the browser version", """
The app runs as a desktop program and in a browser (Shinylive: the same code, compiled to
WebAssembly). The browser has less memory and is slower, so some limits are lower there. You
are using **{this_copy}**.

| Limit | Desktop program | Browser |
|---|---|---|
| Starting population of the projection and the forecast | up to 200,000 | up to 20,000 |
| SPEHS › One run: copies of the base population at the start | up to 8 | up to 4 |
| SPEHS › One run: years recorded | up to 60 | up to 30 |
| SPEHS › Scenarios: copies; years | up to 4; up to 40 | the same |
| A database download is refused when building it would take more memory than | 4 GB (about 750,000 person-years in the run) | 1.75 GB (about 300,000) |
| The Observation page observes a forecast run of | any size | at most 10 million person-years |

In both, a forecast run stops early if more than {max_alive} people are alive at once, and the
microdata (each person's life) are kept for the first {keep} runs.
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
  SPEHS uses both rates.

Each schedule comes from a model with sliders, or from your own CSV file. The ▲▼ buttons
under each five-year age group nudge the schedule by hand. Each click changes the rate by 10%
for mortality, by 0.01 births per woman-year for fertility, and by 1 per 1,000 per year for
migration.

- The **thick line** is the schedule from the sliders or file.
- The **thin line** (grey for fertility, paler for mortality and migration) is the nudged
  schedule, and it is what the projection and the forecast use.

Age groups and time steps are both *n* years wide (1 or 5), with an open group at 100+. The
rates stay fixed over the whole projection.
"""),
    Topic("pf-sidebar", "The sidebar: settings for all six pages", """
The sidebar sets the projection and the forecast themselves. The projection follows every
change at once; the forecast runs again when you press its button, or by itself if
**Re-run when inputs change** is on.

{controls:pf_sidebar}

**Under the controls.**

- A yellow note says when the inputs have changed since the forecast last ran, or how many
  runs stopped early because more than {max_alive} people were alive.
- **Implied by the inputs** gives what the three schedules, after nudges, mean together: the
  total fertility rate (TFR); the net reproduction rate (NRR: the daughters a newborn girl
  would have, allowing for mortality); the mean age of childbearing; life expectancy at birth
  (e0) for women and men; and the growth rate the population settles to in the long run,
  without migration (the intrinsic rate r) and with it.
"""),
    Topic("pf-fertility", "Fertility", """
{controls:fx}

**What the page shows.** The plot draws births per woman a year by the mother's age: the
thick orange line is the schedule from the sliders or the file, the thinner grey line the
schedule after nudges; its title gives the TFR of each. The line under it gives, for both, the
TFR, the mean age of childbearing and the NRR (which also depends on mortality).
**Download this schedule (CSV)** saves the schedule after nudges, in the form the upload reads.
""", page="fx"),
    Topic("pf-mortality", "Mortality", """
{controls:mx}

**What the page shows.** The plot draws death rates by age on a log scale, women in orange
and men in blue: thick lines for the model or the file, thinner and paler ones after nudges.
Its title gives life expectancy at birth for each. Under it are the probability of dying before
age 5, and the **life tables** the projection and the forecast use, by age group and sex: mx
(the death rate), qx (the probability of dying in the group), lx (the share alive at its start,
of 1 at birth) and ex (the years still to live). **Download this schedule (CSV)** saves the
rates after nudges.
""", page="mx"),
    Topic("pf-migration", "Migration", """
{controls:nu}

**What the page shows.** In-migration is drawn above zero and out-migration below it (as
negative numbers), women in orange and men in blue: thick lines for the model or the file,
paler ones after nudges. The thin black lines are the net rates, in minus out (solid for
women, dashed for men). The line under the plot gives the long-run growth rate without
migration and with the net rate. **Download this schedule (CSV)** saves the four rates after
nudges.

At the start out and in are equal at every age, so the net rate is zero: the projection and
the forecast then have no migrants at all, and the Observation page has no moves to record.
Make the two differ to see moves there.
""", page="nu"),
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
  help gives the columns. Until a file is chosen the sliders make the schedule and stay on the
  page; once a file makes it, they go.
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
The same arithmetic, done person by person, with chance. One pass through the steps is a
**forecast run**; the runs differ only in their random draws.

- *Survival* is a coin flip with the same survival ratio.
- *Migration:*
  - If the migration factor is below 1, a survivor stays with that probability and otherwise
    emigrates.
  - If it is above 1, the survivor stays and brings a Poisson number of immigrants of the same
    sex and age.
- *Births:* each woman has Poisson numbers of births with means (n/2)·nFx at her current age
  and, if she is still there at the end of the step, (n/2)·nFx+n at the next age.

**The projection is exactly the expected value of the forecast.** The mean of many forecast
runs converges to it, and single runs wander around it. Small populations wander more and can
die out.

**A limit of the forecast: birth spacing.** A woman's births are independent Poisson
draws, step by step, and nothing happens to her after a birth: no pregnancy, no time to
recover. So the totals and the rates are right, but her births can fall weeks apart: at the
default settings about 14% of the gaps between one woman's births are under nine months, and
about 2% under a month. Do not use the forecast for birth intervals or the timing of parity.
**SPEHS** does not let this happen: there a woman is pregnant for nine months and recovers
after each birth before she can conceive again, and has no twins, so its births to one woman
are never less than nine months apart.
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
migrants. A rate is a ratio of such numbers, so the mean of the runs' rates is close to the
projection's rate, not equal to it; in a very small population it can be visibly lower.

**The views.**

{views:res_tabs}
""", page="res"),
    Topic("pf-dates", "Exact dates of the forecast's events", """
The steps are n years long, so the projection and the forecast say only in which step a
birth, death or move happens. For the forecast runs the app also draws an exact date for every
event, consistent with what happened in the step. These dates are what the Observation page's
HDSS observes, and what the microdata downloads hold.

The dates are the ones that the same rates would give if time ran smoothly, **given what the
run says happened to each person**. A baby who died in the step it was born in was more likely
born early in that step, with more time to die in it. A woman who had a birth in the step she
moved in was more likely to have arrived early in it. So each date is first drawn without
regard to what happened, and then kept or drawn again, in proportion to the chance of what
happened given that date.

- People alive at the start have exact ages spread within their age group as in a life
  table: a little denser at the young end, noticeably so only where the death rate is high. In
  the open group (100+) the years above 100 are drawn from its death rate, at most 30.
- A birth date is kept in proportion to the chance, given that date, of what happened to the
  person: of dying or moving out in the step of birth, of surviving to a later step, of dying
  in that step.
- A death falls at a time drawn from the death rates by exact age, given that the person
  died in that step.
- Moves fall evenly within the step. A baby who moves out in the step of its birth, or
  arrives in it, moves after it is born.
- A birth falls in the part of the step when the mother was there, before or after her
  birthday into the next age group, in proportion to her time in each group times its
  fertility rate. Her own dates (her birth, and her arrival and departure if she moved or
  died) are kept in proportion to the chance of her births in each step: with fertility
  rising with age, a woman with a birth is more likely to have been older within her group.
  Each birth's date is drawn on its own, so two births of one woman can be close together
  (see [The forecast](#gd-pf-forecast)).

Within a step, events fall as they would if time ran smoothly: deaths and births do not pile
up at the start or the end of a step. Counting people by exact age at each step boundary gives back the run's numbers exactly, and
rates computed from the exact dates recover the input rates (up to chance). The dates use
their own random numbers, so they never change the runs.
"""),
    Topic("pf-export", "Export", """
The **Export** page downloads the projection's and the forecast's results, the forecast runs'
microdata, and what the Observation page's HDSS recorded. Every file carries the settings that
made it and a dictionary of its columns
([What every download carries](#gd-sr-downloads)). The page appears once the forecast has run.

{controls:ex}

**What to export** offers:

- **Everything below except the one-run tables:** the six tables that follow, as one workbook
  (Excel), one JSON file, or a zip of files (CSV, text).
- **Summary by year**, for the projection and for the forecast runs: one row per step and one
  for the end, with the population by sex, the sex ratio and the dependency ratios in that
  year, and the births, deaths, migrants, growth rate, crude rates and TFR of the step that
  starts then.
- **Population by year, sex and age**, for the projection and for the forecast runs.
- **Input schedules:** the fertility, mortality and migration rates by age, from the model or
  file and after nudges, and the sex ratio at birth.
- **Life tables** used in the projection and the forecast.
- For one run (one of the first {keep}): **person records** (one row per person: sex, how and
  when they entered, their mother, how and when they left, with exact dates); the **event
  history** (every birth, death and move with its date and age); what the HDSS recorded
  (**registered people and observed time**, **observation dates**, **fieldwork rounds**); and
  three SPEHR tables (the observed event history, the observed intervals, and the complete
  event history).

The tables made from the inputs (the projection's, the schedules, the life tables) follow the
inputs as they are now; the forecast's tables are those of its last run. With a mystery
population hidden, the input schedules and the life tables are not offered. The columns of
every table are in [Data dictionaries](#gd-dd-projection).

**The download buttons of this section.**

{downloads:pf}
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
| **Truth** | The rate in the complete history of this run | Chance: this run is one draw |
| **Record** | The rate from what the HDSS recorded, counting only observed time and events | Observation: who was missed, and what was learned late or never |

There are two HDSSs in the app. They follow the same rules, with one difference: the
Observation page's visits **people**; SPEHS's visits **households**.
"""),
    Topic("ob-page", "The Observation page: an HDSS that visits people", """
**The rules of the fieldwork.**

- **Rounds.** Round 0 starts on day 0 and is the initial census. A new round starts every
  1/(rounds per year) years, and its fieldwork lasts the set number of months.
- **Visits.** The team follows the same route every round, so each person is visited on the
  same day of each round's fieldwork. A baby born here shares its mother's household and
  visit day.
- **Found or not.** Each round gets a found rate, drawn evenly between the two limits you
  set. At each visit, a person living here is found with that probability, independently of
  other visits. People not found may be found next round.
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
    Topic("ob-spehs", "The HDSS of SPEHS: visits to households", """
SPEHS's HDSS visits households on a route, as the Observation page's visits people. Its
settings are in the sidebar of SPEHS › One run.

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
(everyone, all the time they were in the area), which is what makes truth and record comparable.
"""),
    Topic("ob-effects", "How observation changes the results", """
The record differs from the truth in four ways. Knowing which is which says what an HDSS
can be trusted for. Every statement here can be seen in the app: the views that set the
complete history beside the record are named with each.

**1. What survives: rates of birth and death.**

Time before a person is enrolled is not observed, and nor are the events in it; people who
die or leave before the team finds them never appear at all. So the record has fewer people,
fewer person-years and fewer events than the truth. But time and events are lost *together*,
so birth and death rates from the record are unbiased: they differ from the truth only by
chance, with a little more of it because there is less data. (Observation › Coverage, Death
rates and Fertility rates; SPEHS › One run › Rates.)

- **A missed visit in the middle of a record costs nothing.** Observed time runs from the
  first observation to the last, and what happened in between is reported at the next visit
  that finds the household, with its true date. So a lower found rate costs much less than it
  seems it should. Fewer rounds cost more: they lengthen the wait before enrollment and the
  unobserved time at the end.
- **A baby who is born and dies between two visits is recorded,** because the mother reports
  both. So infant mortality is not too low here. In a real HDSS such babies are easily left
  out, and it often is; in this respect the simulated HDSS is better than a real one.
- **Dates are exact.** Whatever is recorded has its true date, so nothing is put in the wrong
  age group or year. A real HDSS has reporting errors as well; this one has only omissions.
- **HIV prevalence from the serosurvey is unbiased** too: consent does not depend on HIV
  status, so the people tested are a fair sample of those found. (One run › Overview and HIV.)

**2. What falls short: counts.**

| What | Why the record has fewer |
|---|---|
| People and person-years | Time before enrollment, and people never found |
| The population on a date | A person counts only between their first and last observation. At the start the HDSS has seen nobody (its first round takes months), so its first 1 January is empty and the next can be low; near the end, people not found in the last rounds have already dropped out. In between the two agree closely. (One run › Structure) |
| Moves (SPEHS) | An arrival is seen at the next visit that finds the household, and counts from then. Someone who leaves and comes back between two visits was never seen to be away: the two stays are recorded as one, and neither move is. Migration rates from the record are too low, more so with fewer rounds. (One run › Rates, "Rate of") |
| Marriages and separations (SPEHS) | A marriage that begins and ends between two observations is never recorded, and a separation is recorded only for a recorded marriage. Both rates are too low, separation more than marriage. (One run › Rates, "Rate of") |
| The formerly married (SPEHS) | The HDSS learns of a marriage only by seeing a spouse while it lasts. People widowed or separated before it first saw them count as never married, and a marriage ended by a death that was not recorded still counts as current. The share married is close to the truth; the share formerly married starts far too low and catches up slowly. (One run › Partnerships) |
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
  to the truth; overall it is a little high, more so with rarer serosurveys or lower consent.
- **Causes of death by verbal autopsy.** If the true share of deaths from AIDS is π, the
  share the VAs call AIDS is sensitivity × π + (1 − specificity) × (1 − π). With the starting
  values (80% and 90%) that is 0.8π + 0.1(1 − π): too high when π is below one third, too
  low above it, and 10% even when there is no HIV at all. Deaths with no VA have no cause.
  (One run › HIV; try "HIV at the start" 0 with "Infection from outside" 0.)

**The two ends of the record.** A record starts empty and ends ragged. A death or a move
after the household's last found visit is never reported, because there is no later visit to
report it at; the 24-round limit on late reports almost never matters, but the end of the
record always does. Few rounds and a low found rate widen both ends; a short record
loses the same time, which is a larger share of it.
(Observation › Coverage shows the two lines parting at each end.)

**How much.** Twenty SPEHS simulations of 15 years at the starting settings, each observed
three ways, give the record as a share of the complete history (the paper's section "What
observation does to the results" has the full table and the reasons):

| | Sparse: 1 round a year, 50 to 60% found | The starting fieldwork | Dense: 4 rounds a year, all found |
|---|---|---|---|
| Person-years | 82% | 96% | 98% |
| Births; deaths | 81%; 81% | 96%; 96% | 98%; 98% |
| Birth rate; death rate | 100%; 99% | 100%; 100% | 100%; 100% |
| Moves in; moves out | 75%; 71% | 92%; 91% | 96%; 96% |
| Marriages; separations | 64%; 52% | 88%; 82% | 95%; 91% |
| HIV prevalence from the tests | 101.5% | 99.5% | 100% |
| HIV incidence from the serosurvey | 104% | 102% | 101% |

- **The time lost is at the two ends, and is about (time between rounds) × (2 ÷ found rate − 1)**
  for a person who lives in the area throughout: 0.56 years with the starting fieldwork (two
  rounds a year, 94% found on average), 2.6 years with the sparse one. It is an amount of time,
  not a share: a record twice as long loses half the share.
- **The formerly married are short whatever the fieldwork:** after one year the record has 5%
  of people aged 15 and over formerly married where the truth has 18.5%, after five years 10%
  against 20%, and dense fieldwork changes this very little. What is missing is the history
  before the record.
- **The verbal autopsy** called 29.3% of deaths AIDS where the true share was 27.7% (the
  formula gives 29.4%).

**To see all this at once,** set a poor fieldwork (one round a year, 50 to 60% found) beside a
good one (four rounds, everyone found) on the same run: neither setting changes the
population, only what is recorded.
"""),
)


# ----------------------------------------------------------------------------- SPEHS

_PS = (
    Topic("ps-what", "What SPEHS is", """
The SPEHS model of the Gwembe Tonga of southern Zambia (Clark 2001), with households, migration
and a simulated HDSS, in monthly steps. It was built to study how HIV changes a population.
Marriage uses hazards estimated from the Gwembe data, adjusted to Gwembe's proportions married;
affairs follow the survey literature.

Unlike the projection and the forecast, SPEHS does not take fertility, marriage or HIV as
inputs. It simulates the behaviour that produces them (unions, coital acts, conception,
infection), person by person, and their rates come out of that behaviour. Its only input
schedules are background mortality and migration.
"""),
    Topic("ps-run", "One run", """
**The run** (the top of the sidebar). These settings take effect when you press **Run SPEHS**.

{controls:ps}

Under them the sidebar says what the run would take from Projection & forecast (its
mortality's life expectancy, its migration's rates), and after a run how long it took, the
people at the start and the end, and the numbers of births, deaths, marriages, affairs and HIV
infections.

**Fieldwork** (the middle of the sidebar) sets the simulated HDSS: see
[The HDSS of SPEHS](#gd-ob-spehs). **Analysis periods and ages** (its foot) sets how the
rates are grouped. Both take effect at once, without a new run.

{controls:ps_analysis}
""", page="ps"),
    Topic("ps-month", "What happens each month", """
**Each month:** migration, deaths, marriages, affairs, separations, coital acts and
conceptions, births, HIV transmission, infection from outside. Every event gets an exact time
within its month. Fertility comes from the model, not from Projection & forecast › Fertility. A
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
- **Background mortality:** the Gwembe table, or the rates of Projection & forecast ›
  Mortality by single years of age.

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

**Migration,** if on, uses the out- and in-rates of Projection & forecast › Migration, by
single years of age (so the peak is the slider's, not a 5-year group's mean). A
migrant leaves alone and keeps their unions. Arrivals are former residents of the same sex and
year of age first (someone who is away), then newcomers: about two arrivals in three are
returners at the default rates. People away age, can die and be infected at random, and their
unions can end, but they form no unions and have no coital acts.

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
- With the default migration a little does settle, since nobody is away at the start: over 20
  to 30 years about 4% of people come to be away and household size falls by about 0.3.
- With HIV the first years do change, because HIV arrives all at once: in the first year many
  marriages with an infected partner break up, and the share married, fertility and household
  size fall. That is the model's result.
"""),
    Topic("ps-views", "The views of One run", """
All ten views are empty until the first run. Most set the complete history beside what the
HDSS recorded, so that each shows what observation kept and lost
([How observation changes the results](#gd-ob-effects)).

{views:ps_tabs}

#### The year-by-year table

**Year by year** (in Overview): one row per calendar year, for the complete history or for what
the HDSS recorded, with a download (the CSV in a zip with a README).

- The complete history gives the population on 1 January (people in the area and away,
  households, the shares married, in an affair, polygynous and HIV-positive) from the run's
  yearly snapshots.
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

Each scenario runs several times with the seeds 1, 2, 3, ... (the first seed can be changed),
and A and B use the same seeds, so their differences come from the levers rather than chance.
The numbers come from each run's complete history, through the same SPEHR analyses as
SPEHS › One run (1-year periods).

No HDSS is run here: Scenarios compares what happened, not what was observed. Background
mortality is always SPEHS's Gwembe table, and the calendar starts on 1 January 2025.

**The sidebar.**

{controls:sc}

**The levers,** one card for each scenario. A scenario with no HIV at the start and no
infection from outside has no HIV: its prevalence and incidence are 0.

{controls:sc_levers}

**The views.**

{views:sc_tabs}
""", page="sc"),
)


# ----------------------------------------------------------------------------- SPEHR & downloads

_SR = (
    Topic("sr-two", "Two databases for every run", """
SPEHS writes two databases in the SPEHR schema of the SPEHR 2.0 example databases (Clark 2006,
*Demographic Research* 15(7)): the **complete history** (a perfect register: affairs,
pregnancies, infections, true causes of death) and **what the HDSS recorded** (households,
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
area, so a table from the truth and the same table from the record differ only by what the HDSS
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
  Age_Start. From the complete history (truth) it is each person's whole life in the area. From the forecast,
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
fourth, on marital status, follows). In what the HDSS recorded, the first period starts
before the first visit, so its count is empty: nobody is observed yet.

- **A_Time_Sex_Age_Population:** everyone alive and observed then (in the complete history,
  in the area), by sex and age.
- **A_Time_Household_Sizes:** households by size, a person's household being the one where
  their residence is current then (in the record, between the visits that saw it).
- **A_Time_Age_Mothers:** everyone counted, by age and where their mother is: in their
  household, alive elsewhere, dead, or not known.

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

The **Networks** view draws them, the complete history beside what the HDSS recorded: the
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
    Topic("sr-downloads", "What every download carries", """
**Every download says what made it and what its columns mean.** It records the app's version,
the date, the seed and every setting that decides its content, and carries its own copy of the
data dictionaries, for the tables in it. (The one exception: the three schedule files of the
Fertility, Mortality and Migration pages are plain CSV, made to be uploaded again.)

- An Excel workbook, a JSON file and a DuckDB database hold them as two tables:
  **Run_Settings** (Group, Setting, Value) and **Data_Dictionary** (Table, Column, Meaning).
- Every other download (a CSV or text table, the SPEHS year-by-year table, a SPEHS table on its
  own, the network, the Scenarios table) is a zip: the data file, unchanged, and a
  **README.txt** with the same settings and dictionary. A CSV file gets no comment lines,
  because Excel and R would read them as data.
- The forecast's tables record the settings the forecast last ran with, which can differ
  from those on screen. A mystery population's record gives its code; its fertility and
  mortality are written only once they are revealed.
- A database is refused when building it would take more than {db_limit} GB of memory
  (0.25 GB plus 5 GB for each million person-years of the run: about 750,000 person-years in
  the desktop program, 300,000 in the browser), with a note saying how to make the run smaller.

**The download buttons of SPEHS.**

{downloads:ps}

Those of Projection & forecast are listed with its [Export](#gd-pf-export) page. File names
start with `popsim_` (the projection and the forecast) or `spehs_`. The same seed always gives
the same runs, so a class can share results.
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

**SPEHR: observed event history**, **observed intervals** and **complete event history
(truth)**: one forecast run as a SPEHR database, the same tables SPEHS gives (see
[SPEHR & downloads](#gd-sr-tables)): A_Observed_Episodes from what the HDSS recorded and from
the complete history, and A_Observed_Intervals. The button below the list on the Export page
gives the whole SPEHR database of the run (truth, observed or both) as DuckDB, CSV or JSON,
with every analysis table.
"""),
    Topic("dd-spehr", "SPEHS and the SPEHR databases", "{dict_spehr}"),
    Topic("dd-other", "SPEHS year by year, and Scenarios", "{dict_other}"),
)

GUIDE = dict(zip(PAGES[PG][1], (_START, _PF, _OB, _PS, _SR, _DD)))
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
        ui.tags.a(REPOSITORY, href=REPOSITORY, target="_blank", rel="noopener"),
        class_="small text-muted"), class_="paper-link")


def values(page_inputs):
    """What the texts' `{name}` stand for: the app's constants (as help.py's), the tables drawn
    from the app's inputs and views, and the dictionaries."""
    import about

    out = dict(help.values())
    out |= {
        "guides": "\n".join(f"- **{where(*guides.TABS[k][0])}:** {g.title} ({len(g.steps)} "
                            "steps)" for k, g in guides.GUIDES.items()),
        "this_copy": "the browser version" if IN_BROWSER else "the desktop program, or a copy "
                     "run from the source (the desktop program's limits)",
        "max_alive": f"{MAX_ALIVE:,}", "keep": str(MAX_KEEP_MICRO),
        "db_limit": f"{DB_LIMIT_GB:g}",
        "n_schedules": f"{_I['n_schedules']:,}", "n_countries": str(_I["n_countries"]),
        "mort_rmse": f"{_I['mort_rmse_log']:.2f}",
        "metadata": about.metadata_version(),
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
        parts += [
            ui.div(ui.input_action_link(f"gd_open_{t.page}",
                                        f"Open {where(*guides.TABS[t.page][0])}"),
                   f" · guided example: {g.title} ({len(g.steps)} steps)", class_="guide-open"),
            ui.markdown(page_help(t.page))]
    if t.key == "paper":
        before, after = t.text.split("{paper}")
        parts += [ui.markdown(fill(before, vals)), paper_link(), ui.markdown(fill(after, vals))]
    else:
        parts.append(ui.markdown(fill(t.text, vals)))
    return ui.tags.section(*parts, id=f"gd-{t.key}")


def markdown(name, page_inputs):
    """A page of the Guide as Markdown (the tests read it; the link to the paper is left out)."""
    vals = values(page_inputs) | {"paper": ""}
    return "\n\n".join(f"### {t.title}\n\n" + (page_help(t.page) if t.page else "")
                       + fill(t.text, vals) for t in GUIDE[name])


def page(name, page_inputs):
    """One page of the Guide: the list of its topics, then the topics."""
    vals = values(page_inputs)
    topics = GUIDE[name]
    toc = ui.tags.nav(*[ui.tags.a(t.title, href=f"#gd-{t.key}") for t in topics],
                      class_="guide-toc", **{"aria-label": "On this page"})
    return ui.div(toc, *[_topic(t, vals) for t in topics], class_="guide-text")


def panels(page_inputs):
    """The Guide's pages, for common.section_pages."""
    return [ui.nav_panel(name, page(name, page_inputs)) for name in GUIDE]


def server(input):
    """The Guide's links to the app's pages, and each page's link from its Help to the Guide."""
    def _open(k):
        @reactive.effect
        @reactive.event(input[f"gd_open_{k}"])
        def _():
            goto(*guides.TABS[k][0])

        @reactive.effect
        @reactive.event(input[f"h_{k}_guide"])
        def _():
            goto(PG, WHERE[k][0])

    for k in WHERE:
        _open(k)


__all__ = ["GUIDE", "WHERE", "PF", "PS", "page", "panels", "server"]
