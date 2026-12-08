"""The About tab's text."""

import provenance
import dictionary
import guides
import svd_components

_I = svd_components.INFO
# the data dictionaries: dictionary.py is the one copy (the downloads carry the same text)
_PROJECTION = dictionary.markdown(dictionary.PROJECTION, dictionary.SHARED_NOTES)
_SPEHR = dictionary.markdown(dictionary.SPEHR, dictionary.SHARED_NOTES)
_OTHER = dictionary.markdown(dictionary.OTHER, dictionary.SHARED_NOTES)
_GUIDES = "\n".join(f"- **{guides.TABS[k][0]}:** {g.title} ({len(g.steps)} steps)"
                     for k, g in guides.GUIDES.items())
ABOUT = f"""
*popsims {provenance.VERSION}*

### Where to start

Each tab opens with a line on what it does, a green **▶ Guided example** button and a folded
**Help** (how to use the tab, how to read it, and its limits). A guided example sets the tab's
inputs step by step and explains what the tab then shows, with the numbers it shows. **Back** and
**Next** move between the steps; **Leave the guide** keeps the last step's settings, to go on
from there. A guide sets every input it uses, on its tab and the others, and clears the ▲▼
nudges. The guides, in a good order for a first visit:

{_GUIDES}

### What the app does

You set three input schedules, each on its own tab, and the app moves the population forward
two ways from the same inputs and the same starting population (whole people): **the
projection** (the cohort-component method, with no chance) and **the forecast** (the same model
run person by person, with chance).

- **Fertility:** `nFx`, births per woman-year in each age group, plus the sex ratio at birth.
- **Mortality:** `nMx`, death rates by age and sex. Within an age group the rate is constant;
  the life table follows from it, with nqx = 1 − exp(−n·nMx).
- **Migration:** out-migration and in-migration rates by age and sex, per resident
  person-year, with the same Rogers–Castro age shape. The projection and the forecast use
  the net rate `nNx` = in − out; equal rates (the default) make a closed population for them.
  SPEHS (the SPEHS tab) uses both rates.

Each schedule comes from a model with sliders, or from your own CSV file. The ▲▼ buttons
under each five-year age group nudge the schedule by hand. Each click changes the rate by 10%
for mortality, by 0.01 births per woman-year for fertility, and by 1 per 1,000 per year for
migration.

- The **solid line** is the schedule from the sliders or file.
- The **grey line** is the nudged schedule, and it is what the projection and the forecast
  use.

Age groups and time steps are both *n* years wide (1 or 5), with an open group at 100+.

### The projection and the forecast

**The projection.** This is the female-dominant cohort-component method (Preston,
Heuveline & Guillot 2001, ch. 6), extended to net migration. It has no chance in it: the same
inputs always give the same numbers.

- Each step, people move up one age group, multiplied by two factors:
  - the survival ratio nLx+n / nLx;
  - the migration factor exp(n·(nNx + nNx+n)/2).
- Births over the step are (n/2)·Σ nFx·[women at the start + women at the end].
  - They split by the sex ratio at birth.
  - A share L0/(n·l0) survive to the end of the step.
  - Those survivors migrate with factor exp(n·nN0/2).

**The forecast.** The same arithmetic, done person by person, with chance. One pass through
the steps is a **forecast run**; the runs differ only in their random draws.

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
default settings about 15% of the gaps between one woman's births are under nine months, and
about 2% under a month. Do not use the forecast for birth intervals or the timing of parity. **SPEHS** (the
SPEHS tab) does not let this happen: there a woman is pregnant for nine months and recovers
after each birth before she can conceive again, and has no twins, so its births to one woman are
never less than nine months apart.

### Where the schedules come from

- **SVD component models** for fertility and mortality, after Clark's SVD component models
  (e.g. Clark 2019, *Demography* 56(3), doi:10.1007/s13524-019-00785-3).
  - The components come from an uncentred SVD of UN World Population Prospects 2024
    estimates: {_I['n_schedules']:,} country-years (1950–2023) from {_I['n_countries']}
    countries with at least a million people.
  - *Mortality:* log nMx for single ages 0–100+, female and male stacked, so one set of
    weights moves both sexes. Component 1 is the level; components 2 and 3 are child vs.
    adult and young adult vs. old age. The RMS error is {_I['mort_rmse_log']:.2f} in log mx.
  - *Fertility:* the level is the TFR. The SVD describes the shape ASFR/TFR (ages 15–49),
    and components 2 and 3 are timing and spread.
  - Components 2 and 3 are gently smoothed and all three re-orthonormalised. Sliders are
    standardised weights spanning the 1st to 99th percentile of the WPP country-years.
- **A Rogers–Castro model migration schedule** for migration (Rogers & Castro 1981).
  - It has a childhood component, a labour-force peak and a small constant.
  - The labour-force peak is at the age you set. The childhood component starts at birth at
    the share of that peak you set, and falls by about a tenth with each year of age. The constant is 8% of
    the peak.
  - It is scaled so its largest value equals the chosen level.
  - It has a female-to-male ratio.
- **Mystery population** (sidebar). A code picks a real WPP country-year and hides its
  fertility and mortality until you reveal them. Migration stays under your control.

### Results

| Measure | Definition |
|---|---|
| Growth rate | ln(P(t+n)/P(t))/n per step, in % per year |
| Sex ratio | Males per 100 females |
| Dependency ratio | 100·(ages 0–14 + 65+)/(ages 15–64), split into child and old-age parts |
| CBR, CDR, net migration rate | Events in the step per 1,000 person-years, with person-years = n·(P(t)+P(t+n))/2 |
| TFR | n·Σ births by mother's age group / woman-years in that group. For the projection this is the input TFR exactly once every childbearing age group has women (an age group with no women counts as zero, so with the Young start it rises to the input over the first steps); it wanders around it in forecast runs |

The surfaces show population counts and age proportions by age and year. Drag them to rotate.

### Exact dates

The steps are n years long, so the projection and the forecast say only in which step a
birth, death or move happens. For the forecast runs the app also draws an exact date for every
event, consistent with what happened in the step:

- People alive at the start have exact ages spread within their age group as in a life
  table: a little denser at the young end, noticeably so only where the death rate is high. In the open group
  (100+) the years above 100 are drawn from its death rate, at most 30.
- A death falls at a time drawn from the death rates by exact age, given that the person
  died in that step.
- Moves fall evenly within the step.
- A birth falls in the part of the step when the mother was there. The forecast gives each
  woman births at her current age group and, if she is still there at the end, at the next
  one, but the run does not keep which kind each birth was. So each birth falls before or
  after her birthday into the next group at random, in proportion to her time in each group
  times its fertility rate. Weights make the births by exact age match the input rates on
  average. Each birth's date is drawn on its own, so two births of one woman can be close
  together (see the limit above).

Counting people by exact age at each step boundary gives back the run's numbers exactly, and
rates computed from the exact dates recover the input rates (up to chance). The dates use
their own random numbers, so they never change the runs.

### Observation: a simulated HDSS or census

The **Observation** tab watches one forecast run the way a health and demographic
surveillance system (HDSS) or a repeated census would.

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

**Observed time** runs from enrollment to the last date the person was found alive. If the
death or departure was recorded, it runs to the date of death or of the move instead. Babies registered from birth are
observed from birth. Time before enrollment does not count, even though the person was alive
then, because people who died before the team found them never appear in the data.
Analyses should count only this observed, alive time and the events inside it.

The app compares three versions of each rate: the input, the rate from the complete history
of the run (truth), and the rate from observed data only.

### SPEHS (SPEHS tab)

The SPEHS model of the Gwembe Tonga (Clark 2001), with households, migration and a simulated
HDSS, in monthly steps. Marriage uses hazards estimated from the Gwembe data, adjusted to
Gwembe's proportions married; affairs follow the survey literature.

**Each month:** migration, deaths, marriages, affairs, separations, coital acts and
conceptions, births, HIV transmission, infection from outside. Every event gets an exact time within
its month. Fertility comes from the model; the Fertility tab is shown only for comparison. A
woman is pregnant for nine months and recovers after a birth before she can conceive again,
so her births are realistically spaced (unlike the forecast of the Results tab).

**The model.** VL is viral load (0 to 1), SD sex drive (1 to 5, drawn at birth).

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
  1 − (1 − background)(1 − VL³); infection from outside the population 0.00015 a month at ages 15–48.
- **Background mortality:** the Gwembe table, or the Mortality tab's rates.


**Households at the start** are those the household rules above would have made over the base
population's recorded history (its weddings, separations, deaths and births, replayed in
order): 546 households, 4.6 people on average. With no HIV that size holds (about 4.5 with
the default migration). At the default settings it falls, to about 3.5 after 15 years. That
is a result of HIV, not of the start: HIV breaks up marriages (each separation forms a
household), lowers births and raises deaths.

**Households and migration.** Migration, if on, uses the Migration tab's
out- and in-rates. A migrant leaves alone and keeps their unions. Arrivals are former residents
of the same age and sex first, then newcomers. People away age, can die and be infected at
random, and their unions can end, but they form no unions and have no coital acts. Each death
is AIDS or other, by the share of its risk that came from HIV (a death that either cause could
have brought counts as AIDS half the time).

**Start:** whole copies of the SPEHS base population (2,524 people, 437 marriages, 98
affairs); then HIV in the chosen share of residents 15–49, when the record starts. The
base population was grown by this model from 30 founders, with no HIV and no migration, and
is the most typical of those of about this size among a thousand grown this way. So a run with no
HIV and no migration starts in the model's steady state, and nothing in it settles first: 9%
of women and 12% of men aged 15–49 are in an affair at the start, as in the long run. With
the default migration a little does settle, since nobody is away at the start: over 10 to 15
years about 2% of people come to be away and household size falls by about 0.15. With HIV the first years
do change, because HIV arrives all at once: in the first year many marriages with an infected
partner break up, and the share married, fertility and household size fall. That is the
model's result.

**The HDSS** visits households on a route, as the Observation tab visits people:

- **Households,** not people, are found or missed in a round. A new household takes the route
  place of the one it split from. An emptied household is still visited for up to 24 rounds,
  so a death there can be reported.
- **A serosurvey:** in every k-th round, residents 15–49 who are found are offered an HIV test
  and accept with the consent probability.
- **Verbal autopsy:** each recorded death gets a VA with the completion probability; it calls
  an AIDS death AIDS with the sensitivity, and another death "other" with the specificity.

**Observed intervals** begin at birth (a baby born inside one of its mother's observed
intervals, its end included) or at the first observation (enrollment, or the first observation after moving
in), and end at a recorded death, a recorded out-migration (its reported date) or the last
observation.

**Year by year** (Overview): one row per calendar year, for the complete history or for what the
HDSS recorded, with a download (the CSV in a zip with a README). The complete history gives the population on 1 January
(people in the area and away, households, the shares married, in an affair, polygynous and
HIV-positive) from the run's yearly snapshots. Both give the year's person-years, births,
deaths, birth and death rates, migrations, marriages and separations, from the SPEHR analyses
with 1-year periods, so the two count alike: events to people while they are observed (in the
complete history, while in the area), per 1,000 person-years observed. The complete history adds
AIDS deaths, affairs and HIV infections; the record adds AIDS deaths by verbal autopsy and the
serosurvey's tests.

### Scenarios (Scenarios tab)

Two settings of the SPEHS model, A and B, run side by side. Each has five levers, all
values in the model's parameter tables: affair activity (× the model's levels), the casual share
of affairs, transmission per sex act (× the model's), infection from outside the population (a
month, ages 15–48) and marriage (× the model's odds at every age). B starts with half A's
affair activity. The results by year can be downloaded, with both sets of
levers and the seeds.

Each scenario runs several times with the seeds 1, 2, 3, ... (the first seed can be changed),
and A and B use the same seeds, so their differences come from the levers rather than chance.

- **By year:** people in the area, HIV prevalence 15–49, new infections, birth and death rates
  and the share of women married, each the mean over the runs and its range (the band); and a
  table of the last year, A, B and B − A.
- **Surfaces:** population, HIV prevalence, HIV incidence or the death rate, by year and 5-year
  age group, A beside B and B − A below; rotating one turns the others.

The numbers come from each run's complete history, through the same SPEHR analyses as the
SPEHS tab (1-year periods).

### SPEHR databases

SPEHS writes two databases in the SPEHR schema of the SPEHR 2.0 example databases (Clark 2006,
*Demographic Research* 15(7)): the **complete history** (a perfect register: affairs,
pregnancies, infections, true causes of death) and **what the HDSS recorded** (households,
marriages and separations, births, deaths with the VA cause, moves, HIV tests).

Their meaning is in the metadata tables each one carries (version SPEHS-4): one influence type
per role (mother or father at a birth), each with its counterpart (who is on the other side);
analysis concepts naming the influence types each analysis counts; "Refers to", for an
influence after its state ended (a father who died before the birth); and an event type of its
own for the end of the record. Rust builds each database and checks it against its metadata.
The analyses run in Rust; the same analyses are kept in SQL, and a test checks that both
agree. The DuckDB download holds them as SQL tables and views, with the checks
Check_Influences, Check_State_Lives and Check_During (empty if all is well).

The analyses count only what was observed. An event, a test or a birth counts if it falls
within one of the person's observed intervals, its ends included; an in-migration counts at
the first observation after it. A person seen only once has an interval of length zero: no
person-time, but the events seen then count. Person-time is counted to the second, and ends at
death. The analyses give:

- **A_Observed_Episodes**, the observed event history (the table to start with): each observed
  interval cut at every event in it (a birth, a death, a move, a marriage, ...), one row per
  piece, with Start, Start_Event, Stop and Stop_Event, the other person of the stop event (the
  child of a birth, the spouse of a marriage) and the ages at Start and Stop. Every event is a
  Stop_Event exactly once (an in-migration or the person's own birth, "Born", is the
  Start_Event of an interval's first piece; in the HDSS's record an in-migration there is
  labelled "first observation after in-migration"), and the pieces add up to the observed
  person-time. Exposure by age and time is the pieces' time split by age and calendar period;
  events by age and time are the pieces counted by Stop_Event, at Stop and Age_Stop. From the
  complete history (truth) it is each person's whole life in the area. From the Results
tab's forecast, a woman's births can be unrealistically close together (see The projection and
the forecast); from SPEHS they cannot.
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
  observed.
- **A_Dropped_Influences:** any influence row the analyses could not read (empty if all is
  well).

Three tables count the population on 1 January of each year (each period's first instant; a
fourth, on marital status, follows). In what the HDSS recorded, the first period starts
before the first visit, so its count is empty: nobody is observed yet.

- **A_Time_Sex_Age_Population:** everyone alive and observed then (in the complete history,
  in the area), by sex and age.
- **A_Time_Household_Sizes:** households by size, a person's household being the one where
  their residence is current then (in the record, between the visits that saw it).
- **A_Time_Age_Mothers:** everyone counted, by age and where their mother is: in their
  household, alive elsewhere, dead, or not known.

The **Structure** sub-tab draws them, the complete history beside the record: pyramids,
households by size, and by year the dependency ratio, the mean household size and children
living with their mother or whose mother has died.

**A_Time_Sex_Age_Marital_Status** counts the same people by marital status: married to one
spouse or to two or more, formerly married (widowed or separated), never married. The
Partnerships sub-tab draws the proportions married by age against the Gwembe sample (1957–95),
and by year the share of women married, polygyny, the singulate mean age at marriage and the
share of women formerly married. The complete history holds every marriage, those that ended
before the record too. The HDSS's record does not: it learns of a marriage only by seeing a
spouse while it lasts, so people widowed or separated before it first saw them count as
never married there, a real left truncation.

**A_Time_Sex_Age_Infection_Sources** gives every HIV infection by its source: a spouse or an
affair partner (by the union the transmission happened in), the mother at birth, or no one
(infection from outside the population). The HIV sub-tab draws them by year and by age and sex.
The HDSS records no infections, so only the complete history has them.

The **Rates** sub-tab also draws fertility by year, from A_Time_Sex_Age_Rates and
A_Time_Sex_Age_Event_Rates with 1-year periods: the total fertility rate and the mean age at
childbearing against the Gwembe sample (Table 39), and conceptions, births and pregnancy losses
per 1,000 women 15–49. The HDSS records births, but not conceptions or losses.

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

The **Networks** sub-tab draws them, the complete history beside what the HDSS recorded: the
partner networks by size (one network holds most people in the complete history; the HDSS,
which sees marriages but not affairs, records small pieces of it), and one person's family
tree, partners and transmission chain. The Export sub-tab downloads the whole network as
GraphML, for Gephi or Cytoscape.

AD_Time_Intervals and AD_Age_Groups set the periods and age groups: calendar periods from the
start of the record to its end. Five-year periods start in years divisible by 5 (2025-2029,
2030-2034, …). A record of 15 years of 365.25 days ends at 18:00 on 1 January; those hours
belong to the last year. Each table can be downloaded on its own as CSV or JSON, in a zip with a README that gives
the run's settings and the table's columns.

The columns of every table are in **Data dictionaries**, below.

### Data dictionaries

**Every download says what made it and what its columns mean.** It records the app's version,
the date, the seed and every setting that decides its content, and carries its own copy of the
dictionaries below, for the tables in it.

- An Excel workbook, a JSON file and a DuckDB database hold them as two tables:
  **Run_Settings** (Group, Setting, Value) and **Data_Dictionary** (Table, Column, Meaning).
- Every other download (a CSV or text table, the SPEHS year-by-year table, a SPEHS table on its
  own, the network, the Scenarios table) is a zip: the data file, unchanged, and a
  **README.txt** with the same settings and dictionary. A CSV file gets no comment lines,
  because Excel and R would read them as data.
- The forecast's tables record the settings the forecast last ran with, which can differ
  from those on screen. A mystery population's record gives its code; its fertility and
  mortality are written only once they are revealed.

**Three things to know before using the SPEHR tables:**

- {dictionary.PERSON_ID} {dictionary.KEY_LOOKUP}
- {dictionary.BIRTHS_TWICE}
- {dictionary.FIRST_INSTANT}

{dictionary.UNITS}

#### The projection and the forecast (Results, Export)

{_PROJECTION}

**SPEHR: observed event history**, **observed intervals** and **complete event history
(truth)**: one forecast run as a SPEHR database, the same tables the SPEHS tab gives (see
SPEHS, above): A_Observed_Episodes from what the HDSS recorded and from the complete history,
and A_Observed_Intervals. The button below the list gives the whole SPEHR database of the run
(truth, observed or both) as DuckDB, CSV or JSON, with every analysis table.

#### SPEHS and the SPEHR databases

{_SPEHR}

#### SPEHS year by year, and Scenarios

{_OTHER}

The same seed always gives the same runs, so a class can share results.
"""
