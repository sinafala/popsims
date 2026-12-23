"""The data dictionaries: what a row and each column of every downloaded table mean.

This is the one copy of that text. The Guide's "Data dictionaries" page (guide.py) and what
travels with every download (provenance.py: README.txt in a zip, the table Data_Dictionary in
a workbook, a JSON file or a database) are both made from it. tests/test_download_records.py
checks each entry against the columns the app writes, so an entry cannot fall behind the code.

The text is plain ASCII, so that it reads the same in Excel, R and any text editor."""

from typing import NamedTuple

from popsims import scenarios as SC
from popsims import yearly


_PLAIN = str.maketrans({"×": "x", "–": "-", "−": "-", "…": "...", "‰": "per 1,000", "≥": ">=",
                        "≤": "<=", "·": "x", "’": "'"})


def plain(text):
    """A label of the app with plain ASCII punctuation."""
    return str(text).translate(_PLAIN)


class Table(NamedTuple):
    title: str            # the table's name for a reader
    rows: str             # what one row is
    columns: tuple = ()   # ((columns, meaning), ...) in the table's order: see _names
    notes: tuple = ()     # things to know before using it


# ----------------------------------------------------------------------------- notes

# said wherever a student meets Person_ID (the reviews of 2026-12-06)
PERSON_ID = ("Person_ID is the person's State_ID in this database. The complete history "
             "and the HDSS record are two databases, and they number "
             "the same person differently. Person_Key is the simulation's key: the same person "
             "has the same Person_Key in both. So join the two databases on Person_Key, never "
             "on Person_ID. Mother_ID, Other_Person_ID, Ancestor_ID, Partner_ID and Network_ID "
             "are Person_IDs: use them within one database only.")
KEY_LOOKUP = ("Where a table has no Person_Key (A_Relations, A_Kin, A_Partners, "
              "A_Partner_Networks), A_Observed_Intervals and A_Observed_Episodes of the same "
              "database give the Person_Key of each Person_ID they hold. Every person's key "
              "is in State_Numbers: the rows with State_Type_ID 2 and Attribute_Type_ID 6 "
              "(State_ID is the Person_ID, State_Number the key); in the DuckDB file, the "
              "view V_Persons lists them.")
BIRTHS_TWICE = ("Births_Observed counts each birth once for the mother (in the Female rows, "
                "at her age) and once for the father (in the Male rows, at his age), if that "
                "parent was observed at the birth. So Fx_per_1000 in a Male row is men's "
                "fertility. For the number of births, and for a birth rate, use the Female "
                "rows only: adding the Female and Male rows counts each birth twice.")
EVENTS_TWICE = ("An event of two people is counted for each of them: a Birth for the mother "
                "(Female rows) and for the father (Male rows), a Marriage, a Separation and "
                "an Affair for the woman and for the man. To count such events once, use the "
                "Female rows.")
FIRST_INSTANT = ("The count is taken at each period's first instant (its Start_Date in "
                 "AD_Time_Intervals): 1 January when the periods are calendar years. In the "
                 "observed database the first period counts nobody, because at the record's "
                 "first instant the HDSS has not yet visited anyone. With the period 'Whole "
                 "HDSS' there is only that one period, so the observed table is all zeros "
                 "(or has no rows): choose 1-year or 5-year periods before downloading. The "
                 "complete history counts everyone in the area at every period's start.")
UNITS = ("Prevalences are proportions (0 to 1); the columns named _per_1000 are rates per "
         "1,000 person-years.")
CELL = ("Time_Interval, Sex, Age_Group",
        "the cell: the period (a label of AD_Time_Intervals), Female or Male, and the age "
        "group (a label of AD_Age_Groups)")


# ----------------------------------------------------------------------------- the projection

_SUMMARY = (
    ("run", "the forecast run: 1, 2, ..."),
    ("year", "years since the start (year 0); one row per step"),
    ("population, females, males",
     "people alive in that year: everyone, females, males (the projection's are expected "
     "numbers, so not whole)"),
    ("sex_ratio", "males per 100 females in that year"),
    ("dependency_ratio", "100 x (ages 0-14 + ages 65 and over) / (ages 15-64) in that year"),
    ("child_dependency, old_age_dependency",
     "its two parts: 100 x (ages 0-14) / (ages 15-64), and 100 x (ages 65 and over) / (ages "
     "15-64)"),
    ("step_to_year",
     "the year in which the step that starts in `year` ends. The columns after this one are "
     "about that step; they are empty on the last row, where no step starts"),
    ("births, deaths", "births and deaths in the step"),
    ("immigrants, emigrants", "people who moved in and out in the step (forecast runs only)"),
    ("net_migrants", "people who moved in less people who moved out in the step"),
    ("growth_rate_pct", "100 x ln(P(t+n) / P(t)) / n: growth over the step, in % a year"),
    ("cbr, cdr, net_migration_rate",
     "births, deaths and net migrants in the step per 1,000 person-years, with person-years "
     "= n x (P(t) + P(t+n)) / 2"),
    ("tfr", "total fertility rate in the step: n x the sum over mothers' age groups of "
            "births / woman-years"),
)
_COUNTS = (
    ("run", "the forecast run: 1, 2, ..."),
    ("year", "years since the start (year 0)"),
    ("sex", "F or M"),
    ("age", "the age group's lower bound (groups are n years wide; 100 is 100 and over)"),
    ("count", "people of that sex and age group in that year"),
)

TABLES = {
    "summary_projection": Table(
        "Summary by year: the projection",
        "one row per step of the projection (every n years), and a last row for the end",
        _SUMMARY[1:8] + _SUMMARY[9:]),
    "summary_runs": Table(
        "Summary by year: forecast runs",
        "one row per run and step, and a last row of each run for the end", _SUMMARY),
    "counts_projection": Table(
        "Population by year, sex and age: the projection",
        "one row per year (every n years), sex and age group", _COUNTS[1:]),
    "counts_runs": Table(
        "Population by year, sex and age: forecast runs",
        "one row per run, year (every n years), sex and age group", _COUNTS),
    "inputs": Table(
        "Input schedules (model and after nudges)",
        "one row per age group; with inputs that change over the projection, one block of "
        "rows for each change", (
            ("year", "the year from which the row's rates hold, until the next block's year "
                     "(0 alone when the inputs do not change over the projection)"),
            ("age", "the age group's lower bound (groups are n years wide; 100 is 100 and "
                    "over)"),
            ("mx_female_model, mx_male_model",
             "death rates per person-year from the sliders or the file, before nudges"),
            ("mx_female, mx_male", "death rates per person-year after nudges: the projection "
                                   "and the forecast use these"),
            ("fx_model", "births per woman-year from the sliders or the file, before nudges"),
            ("fx", "births per woman-year after nudges: the projection and the forecast use "
                   "these"),
            ("out_female, out_male", "out-migration rates per resident person-year, after "
                                     "nudges"),
            ("in_female, in_male", "in-migration rates per resident person-year, after nudges"),
            ("nu_female, nu_male", "net migration rates, in less out: the projection and the "
                                   "forecast use these"),
            ("srb", "sex ratio at birth, males per female (the same on every row)"),
        )),
    "lifetables": Table(
        "Life tables used in the projection and the forecast",
        "one row per sex and age group; with mortality that changes over the projection, one "
        "block of rows for each change", (
            ("year", "the year from which the block's life table holds, until the next block's "
                     "year (0 alone when mortality does not change over the projection)"),
            ("sex", "F or M"),
            ("age", "the age group's lower bound, x"),
            ("n", "the age group's width in years (empty for the open group, 100 and over)"),
            ("mx", "death rate per person-year in the age group (after nudges)"),
            ("qx", "probability of dying in the age group for someone alive at age x: "
                   "1 - exp(-n x mx); 1 in the open group"),
            ("ax", "mean years lived in the age group by those who die in it"),
            ("lx", "survivors to age x, of 1 at birth"),
            ("dx", "deaths in the age group, of 1 at birth"),
            ("Lx", "person-years lived in the age group, of 1 at birth"),
            ("Tx", "person-years lived at age x and over, of 1 at birth"),
            ("ex", "life expectancy at age x"),
        )),
    "micro": Table(
        "Person records (microdata)", "one row per person who ever lived here", (
            ("person_id", "unique id within the run"),
            ("sex", "F or M"),
            ("entry", "initial, born or immigrated"),
            ("entry_interval", "step in which the person was born or arrived (-1 for the "
                               "initial population)"),
            ("birth_interval", "step of birth (negative for people born before year 0)"),
            ("birth_from, birth_to", "years bounding the birth interval"),
            ("mother_id", "person_id of the mother (-1 if not in the run)"),
            ("exit", "alive, died or emigrated"),
            ("exit_interval, exit_from, exit_to",
             "step and years bounding the death or emigration (-1 and empty for someone "
             "alive at the end)"),
            ("birth_date, entry_date, exit_date",
             "exact dates (year 0 = the date set on the Observation page)"),
        )),
    "events": Table(
        "Complete history: event history", "one row per event, sorted by person and date", (
            ("person_id, sex", "as in the person records"),
            ("event", "birth, present at start, in-migration, death, out-migration, or "
                      "present at end"),
            ("date", "calendar date"),
            ("time_years", "years since year 0 (negative before the start)"),
            ("age_years", "exact age at the event"),
            ("mother_id", "the mother, on birth rows for babies born here (-1 otherwise)"),
        )),
    "obs_people": Table(
        "HDSS record: registered people",
        "one row per person the HDSS ever registered", (
            ("person_id, sex", "as in the person records"),
            ("birth_date", "date of birth, as reported"),
            ("mother_id", "the mother, if she was registered (-1 otherwise)"),
            ("entry_type", "census, born or in-migrant"),
            ("entry_date", "date of birth (born) or of moving in (in-migrant), as reported"),
            ("enrollment_date", "date the person was registered"),
            ("observed_from", "enrollment or birth"),
            ("obs_start_date, obs_end_date", "the observed interval"),
            ("end_type", "died (death recorded), moved out (departure recorded) or last seen "
                         "(alive on obs_end_date)"),
            ("death_date", "date of death, if recorded"),
            ("departure_date", "date of moving out, if recorded"),
            ("observed_years", "length of the observed interval"),
            ("visits", "number of observation dates"),
        )),
    "obs_visits": Table(
        "HDSS record: observation dates",
        "one row per date on which something was recorded about a person", (
            ("person_id", "as in the person records"),
            ("round", "the fieldwork round (0 is the initial census)"),
            ("date", "calendar date"),
            ("day", "days since year 0"),
            ("result", "enrolled, birth registered, seen (found alive), death recorded or "
                       "departure recorded"),
        )),
    "obs_rounds": Table(
        "HDSS record: fieldwork rounds", "one row per round", (
            ("round", "the fieldwork round (0 is the initial census)"),
            ("start_date, end_date", "the first and last day of the round's fieldwork"),
            ("found_rate", "the round's probability that a visit finds a person living here"),
            ("people_to_visit", "people living in the area on their visit day"),
            ("found", "of them, people found"),
            ("deaths_recorded, departures_recorded",
             "deaths and departures recorded in the round (they may have happened earlier)"),
        )),
}

# the Export list's SPEHR tables are these analysis tables
ALIASES = {"spehr_episodes": "A_Observed_Episodes", "spehr_intervals": "A_Observed_Intervals",
           "spehr_truth_episodes": "A_Observed_Episodes"}


# ----------------------------------------------------------------------------- SPEHR

TABLES.update({
    "A_Observed_Episodes": Table(
        "A_Observed_Episodes: the observed event history",
        "one row per episode: an observed interval of a person, cut at every event in it (a "
        "birth, a death, a move, a marriage, ...), so each row runs from one event to the "
        "next", (
            ("Person_ID", "the person's State_ID in this database (see the notes)"),
            ("Person_Key", "the simulation key: the same person in both databases"),
            ("Sex", "Female or Male"),
            ("DOB", "date of birth"),
            ("Mother_ID", "the mother's Person_ID, for a person observed from birth (else "
                          "empty)"),
            ("Interval", "the person's observed interval: 1, 2, ..."),
            ("Episode", "1, 2, ... within the person, in order of time"),
            ("Start", "when the episode begins"),
            ("Start_Event", "what begins it: Born, In-migration, enrollment, first "
                            "observation, first observation after in-migration, or the "
                            "event that stopped the episode before"),
            ("Stop", "when the episode ends"),
            ("Stop_Event", "what ends it: Birth (a child born to the person), Death, "
                           "Out-migration, Marriage, Separation, ..., or last observation "
                           "or end of record"),
            ("Other_Person_ID", "the other person of the stop event: the child of a Birth, "
                                "the spouse of a Marriage (a Person_ID; empty if none)"),
            ("Age_Start, Age_Stop", "exact ages at Start and Stop, in years of 365.25 days"),
            ("Years", "the episode's length, in years of 365.25 days"),
        ),
        ("Every event is a Stop_Event exactly once (an in-migration or the person's own "
         "birth, Born, is the Start_Event of an interval's first episode; in the HDSS's record an "
         "in-migration there is labelled 'first observation after in-migration'), and the episodes "
         "add up to the observed person-time. Exposure by age and time is the episodes' time "
         "split by age and period; events by age and time are the episodes counted by "
         "Stop_Event, at Stop and Age_Stop, plus the in-migrations that begin an interval "
         "(the first episode's Start_Event), at Start and Age_Start.",
         "From the complete history it is each person's whole life in the area.",
         PERSON_ID)),
    "A_Observed_Intervals": Table(
        "A_Observed_Intervals: the observed intervals",
        "one row per observed interval of a person", (
            ("Person_ID", "the person's State_ID in this database (see the notes)"),
            ("Person_Key", "the simulation key: the same person in both databases"),
            ("Person_Name, Person_Sex", "P and the key; Female or Male"),
            ("DOB, DOD", "date of birth; date of death if recorded (else empty)"),
            ("Mother_ID", "the mother's Person_ID, for a baby observed from birth, on its "
                          "first interval (else empty)"),
            ("Interval", "1, 2, ... within the person"),
            ("Start, Start_Type", "when the interval begins, and how: birth, enrollment, "
                                  "first observation, first observation after in-migration, "
                                  "in-migration"),
            ("Stop, Stop_Type", "when it ends, and how: death, out-migration, last "
                                "observation, end of record"),
            ("Years", "the interval's length, in years of 365.25 days"),
        ), (PERSON_ID,)),
    "A_Observed_Event_Histories": Table(
        "A_Observed_Event_Histories: every event of each person",
        "one row per event of a person within one of the person's observed intervals (an "
        "event at the instant two intervals meet is listed in both)", (
            ("Person_ID", "the person's State_ID in this database (see the notes)"),
            ("Person_Key", "the simulation key: the same person in both databases"),
            ("Interval", "the person's observed interval: 1, 2, ..."),
            ("Seq", "1, 2, ... within the interval, in order of time"),
            ("Event_Timestamp", "when the event happened"),
            ("Event", "the kind of event (Event_Types): Birth, Death, Move, Wedding, "
                      "Observation, ..."),
            ("Influence_Name", "what the event did to this person (Influence_Types): for "
                               "example 'Birth, happens to mother, person'"),
            ("Observation_Action", "what the row did to the person's observation: Start, "
                                   "Stop-Start (a routine observation), Stop or No change"),
            ("Kind", "the event as the analyses count it (Analysis_Concepts): Birth, Death, "
                     "In-migration, Out-migration, Marriage, Separation, Affair, Conception, "
                     "Pregnancy loss, HIV infection; empty for other rows"),
            ("Detail", "the event's texts: cause of death, VA cause, HIV test result, round; "
                       "at the start of the complete history, its name and that it holds "
                       "every HIV infection (empty if none)"),
            ("Other_Person_ID", "the other person of the event: the baby for a parent, the "
                                "mother for a baby, the spouse at a wedding, the source of "
                                "an infection (a Person_ID; empty if none)"),
            ("Recorded_Timestamp", "when the event was recorded: the visit that learned of "
                                   "it (empty if no recording event)"),
            ("Event_ID", "the event's ID in Events"),
            ("In_Interval", "true if the event is at or after the interval's start (false "
                            "for an in-migration that came before the first observation)"),
            ("Starts_Interval, Stops_Interval", "true if the row starts, or stops, the "
                                                "interval"),
            ("Start_Type, Stop_Type", "how the interval began and ended, as in "
                                      "A_Observed_Intervals"),
        ), (PERSON_ID,)),
    "A_Time_Sex_Age_Rates": Table(
        "A_Time_Sex_Age_Rates: fertility and mortality",
        "one row per period, sex and age group, whether or not anything happened in it", (
            CELL,
            ("Births_Observed", "births to observed parents of this sex and age: mothers' "
                                "births in the Female rows, fathers' in the Male rows (see "
                                "the notes)"),
            ("Deaths_Observed", "deaths of people observed when they died"),
            ("Person_Years_Observed", "observed person-years, in years of 365.25 days"),
            ("Fx_per_1000", "Births_Observed / Person_Years_Observed x 1,000 (empty where "
                            "there is no person-time)"),
            ("Mx_per_1000", "Deaths_Observed / Person_Years_Observed x 1,000 (empty where "
                            "there is no person-time)"),
        ), (BIRTHS_TWICE,)),
    "A_Time_Sex_Age_Event_Rates": Table(
        "A_Time_Sex_Age_Event_Rates: rates of every kind of event",
        "one row per period, kind of event, sex and age group; every kind is listed, with "
        "zeros", (
            CELL,
            ("Event_Kind", "Birth, Death, In-migration, Out-migration, Marriage, Separation, "
                           "Affair, Conception, Pregnancy loss, HIV infection (not "
                           "mother-to-child); and deaths by cause: 'Death: AIDS', 'Death: "
                           "Other', or by verbal autopsy, 'Death (VA): AIDS', 'Death (VA): "
                           "Other', 'Death (VA): no VA'"),
            ("Events", "events of that kind to people observed at the time"),
            ("Person_Years", "observed person-years of the cell (the same for every kind)"),
            ("Rate_per_1000", "Events / Person_Years x 1,000 (empty where there is no "
                              "person-time)"),
        ),
        (EVENTS_TWICE,
         "A death is counted under Death and again under its cause, so do not add the Death "
         "kinds together.")),
    "A_HIV_Prevalence": Table(
        "A_HIV_Prevalence: HIV prevalence", "one row per period, sex and age group", (
            CELL,
            ("Tests_Offered", "HIV tests offered in the serosurvey to people observed then"),
            ("Refused", "of them, refused"),
            ("Tested", "of them, done (a positive or a negative result)"),
            ("Positive", "tests with a positive result"),
            ("Prevalence_Tested", "Positive / Tested, a proportion (empty if none tested)"),
            ("Person_Years", "observed person-years of the cell"),
            ("Positive_Person_Years", "observed person-years lived HIV-positive"),
            ("Prevalence_Person_Time", "Positive_Person_Years / Person_Years, a proportion "
                                       "(empty if no person-time, or if the database does "
                                       "not know who is infected: it records no infection "
                                       "and does not say that it holds every one)"),
        ),
        ("The complete history holds every infection and no tests; the HDSS record has "
         "tests (when the serosurvey is on) and no infections. So each database fills one of "
         "the two prevalences. In a run with no HIV the complete history's prevalence by "
         "person-time is 0, not empty.", UNITS)),
    "A_HIV_Incidence": Table(
        "A_HIV_Incidence: HIV incidence", "one row per source, period, sex and age group", (
            CELL,
            ("Source", "infections: new infections among people not yet infected (complete "
                       "history); mother-to-child: infections passed on by the person's "
                       "mother, counted apart, with no rate; serosurvey: seroconversions "
                       "between two tests, at most one a person, placed halfway between the "
                       "last negative and the first positive test"),
            ("New_Infections", "infections of that source in the cell"),
            ("Person_Years_At_Risk", "person-years at risk: observed and not yet infected "
                                     "(serosurvey: between a negative test and the next "
                                     "test, or halfway to it when it is positive, while "
                                     "observed)"),
            ("Incidence_per_1000", "New_Infections / Person_Years_At_Risk x 1,000 (empty "
                                   "where there is no time at risk)"),
        ),
        ("In the complete history of a run with no HIV, everyone is at risk for all their "
         "time and the incidence from infections is 0. In the HDSS record, the source "
         "infections has no time at risk: the HDSS records tests, not infections.", UNITS)),
    "A_Relations": Table(
        "A_Relations: relations between persons",
        "one row per person and counterpart in an event: mother and child, wife and husband "
        "(at a wedding and at a separation), the two partners as an affair begins and as it "
        "ends, the mother and the father at a conception, and the infected and the person who "
        "infected them, a row from each person's side; father and child at a birth, the "
        "father's row only; a widow, a widower or a surviving partner and the person who "
        "died, the survivor's row only; and a child who moves with its mother at a wedding or "
        "a separation, the child's row only", (
            ("Event_ID, Event_Timestamp", "the event (in Events) and when it happened"),
            ("Person_ID", "a person (a State_ID in this database)"),
            ("Influence_Type_ID", "what the event did to that person: a code of "
                                  "Influence_Types (70 a birth to the mother, 71 to the "
                                  "father, 7 the person's own birth, 72 and 73 a wedding for "
                                  "the wife and the husband, ...)"),
            ("Other_Person_ID", "the other person (a Person_ID)"),
            ("Other_Influence_Type_ID", "what the event did to the other person: a code of "
                                        "Influence_Types"),
        ),
        ("The codes' names are in the table Influence_Types of the database "
         "(Influence_Type_ID, Influence_Name).", PERSON_ID, KEY_LOOKUP)),
    "A_Kin": Table(
        "A_Kin: ancestors",
        "one row per person, ancestor and line of descent, to great-grandparents", (
            ("Person_ID", "a person (a State_ID in this database)"),
            ("Ancestor_ID", "an ancestor (a Person_ID)"),
            ("Generation", "1 a parent, 2 a grandparent, 3 a great-grandparent"),
            ("Line", "the sexes along the path from the person: F a woman, M a man. FM is "
                     "the mother's father"),
        ), (PERSON_ID, KEY_LOOKUP)),
    "A_Partners": Table(
        "A_Partners: partners",
        "one row per union (a marriage or an affair) and ordered pair of its two members, "
        "so each union gives two rows", (
            ("Union_ID", "the union (a State_ID in this database)"),
            ("Person_ID", "one member (a State_ID in this database)"),
            ("Membership_Type_ID", "that member's place in the union: 2 wife, 3 husband, "
                                   "4 affair partner (the table Membership_Types)"),
            ("Partner_ID", "the other member (a Person_ID)"),
            ("Partner_Membership_Type_ID", "the other member's place: 2 wife, 3 husband, "
                                           "4 affair partner"),
        ),
        ("Unions ever in the record, whenever they began or ended. The HDSS records "
         "marriages, not affairs.", PERSON_ID, KEY_LOOKUP)),
    "A_Partner_Networks": Table(
        "A_Partner_Networks: partner networks", "one row per person who ever had a partner", (
            ("Person_ID", "a person (a State_ID in this database)"),
            ("Network_ID", "the person's network: the smallest Person_ID in it"),
            ("Network_Size", "the number of people in the network"),
        ),
        ("A network is everyone linked by partnerships (partners, partners' partners, and so "
         "on) at any time in the record: it does not respect the order in time.",
         PERSON_ID, KEY_LOOKUP)),
    "A_Time_Sex_Age_Population": Table(
        "A_Time_Sex_Age_Population: the population at each period's start",
        "one row per period, sex and age group", (
            CELL,
            ("Persons", "people alive and observed at the period's first instant (in the "
                        "complete history: in the area)"),
        ), (FIRST_INSTANT,)),
    "A_Time_Household_Sizes": Table(
        "A_Time_Household_Sizes: households by size at each period's start",
        "one row per period and household size with at least one household", (
            ("Time_Interval", "the period (a label of AD_Time_Intervals)"),
            ("Household_Size", "the number of people counted in the household"),
            ("Households", "households of that size at the period's first instant"),
            ("Persons", "the people in them: Household_Size x Households"),
        ), (FIRST_INSTANT,)),
    "A_Time_Age_Mothers": Table(
        "A_Time_Age_Mothers: where people's mothers are at each period's start",
        "one row per period and age group", (
            ("Time_Interval, Age_Group", "the period and the age group (labels of "
                                         "AD_Time_Intervals and AD_Age_Groups)"),
            ("Persons", "people counted at the period's first instant"),
            ("Mother_Here", "of them, those whose mother is counted then in the same "
                            "household"),
            ("Mother_Elsewhere", "those whose mother is alive but not counted in the same "
                                 "household"),
            ("Mother_Dead", "those whose mother has died"),
            ("Mother_Unknown", "those whose mother is not known"),
        ), (FIRST_INSTANT,)),
    "A_Time_Sex_Age_Marital_Status": Table(
        "A_Time_Sex_Age_Marital_Status: marital status at each period's start",
        "one row per marital status, period, sex and age group", (
            CELL,
            ("Status", "married, 1 spouse; married, 2+ spouses; formerly married (widowed "
                       "or separated); never married"),
            ("Persons", "people of that status counted at the period's first instant"),
        ),
        (FIRST_INSTANT,
         "The complete history holds every marriage of the people in it, also one that ended "
         "before the record began, so its statuses are the simulated population's own from "
         "the first day. The HDSS learns of a marriage only by observing a spouse while it "
         "lasts: in its record 'never married' includes people widowed or separated before it "
         "first saw them, and 'formerly married' starts near zero and grows. A marriage "
         "ended by a death ends in the record only if the HDSS recorded that death.")),
    "A_Time_Sex_Age_Infection_Sources": Table(
        "A_Time_Sex_Age_Infection_Sources: HIV infections by source",
        "one row per source, period, sex and age group", (
            CELL,
            ("Source", "who passed the infection on: spouse, affair partner, mother (at "
                       "birth), outside (no one in the population) or other"),
            ("Infections", "HIV infections of people observed when infected"),
        ),
        ("The HDSS records no infections: in the observed database every row is zero.",)),
    "A_Dropped_Influences": Table(
        "A_Dropped_Influences: rows the analyses could not read",
        "one row per row of Influences the analyses could not use (empty if all is well)", (
            ("Event_ID, State_ID, Influence_Type_ID, Observation_Action_ID",
             "the row of Influences"),
            ("Problem", "why it could not be used"),
        )),
    "A_State_Coalesced_Observed_Intervals": Table(
        "A_State_Coalesced_Observed_Intervals: observed intervals of every state",
        "one row per observed interval of a state (a person, a household, a residence, a "
        "union, ...)", (
            ("State_ID", "the state (in States)"),
            ("Start, Stop", "when the interval begins and ends"),
        )),
    "A_Person_Name_Sex_Observed_Intervals": Table(
        "A_Person_Name_Sex_Observed_Intervals: persons' observed intervals",
        "one row per observed interval of a person (A_Observed_Intervals adds to it)", (
            ("Person_ID", "the person's State_ID in this database"),
            ("Person_Name, Person_Sex", "P and the key; Female or Male"),
            ("DOB, DOD", "date of birth; date of death if recorded (else empty)"),
            ("Start, Stop", "when the interval begins and ends"),
        )),
    "AD_Time_Intervals": Table(
        "AD_Time_Intervals: the analyses' periods", "one row per period", (
            ("ID", "1, 2, ... in order of time"),
            ("Time_Interval", "the period's label, as in the analysis tables (2025, or "
                              "2025-2029)"),
            ("Start_Date, Stop_Date", "the period runs from Start_Date up to, not "
                                      "including, Stop_Date"),
        ),
        ("Periods are calendar periods from the start of the record to its end; the first "
         "and the last can be shorter. The complete history's record ends a little after "
         "the observed database's last visit, so their last periods can differ.",)),
    "AD_Age_Groups": Table(
        "AD_Age_Groups: the analyses' age groups", "one row per age group", (
            ("ID", "1, 2, ... in order of age"),
            ("Age_Group", "the age group's label, as in the analysis tables"),
            ("Start_Age, Start_Age_Unit", "the group starts at this age, in this unit "
                                          "(years)"),
            ("Stop_Age, Stop_Age_Unit", "and runs up to, not including, this age"),
        )),
    "A_Rounds": Table(
        "A_Rounds: the HDSS's fieldwork rounds", "one row per round (observed database only)", (
            ("Round", "the fieldwork round (0 is the initial census)"),
            ("Start_Timestamp, End_Timestamp", "the start and the end of the round's "
                                               "fieldwork"),
            ("Found_Rate", "the round's probability that a visit finds a household"),
            ("Households_Visited, Households_Found", "households visited, and of them found; a "
                                                     "household that has emptied is still "
                                                     "visited, and counted, for 24 rounds"),
            ("People_Observed", "people observed in the round"),
            ("Tests_Offered, Tests_Done", "HIV tests offered and done in the round (0 when "
                                          "the round has no serosurvey)"),
        )),
    "Run_Settings": Table(
        "Run_Settings: what made this file",
        "one row per setting: the app's version, the date, the seed and every setting that "
        "decides the file's content", (
            ("Group", "what the setting belongs to"),
            ("Setting", "the setting, named as in the app"),
            ("Value", "its value when the file was made"),
        )),
    "Data_Dictionary": Table(
        "Data_Dictionary: what the tables and columns mean",
        "one row per table (Column is '(table)': what a row is), per column, and per note "
        "(Column is '(note)')", (
            ("Table", "the table"),
            ("Column", "the column, or (table) or (note)"),
            ("Meaning", "what it means"),
        )),
})

TABLES["graphml"] = Table(
    "The network as GraphML, for Gephi or Cytoscape",
    "one node per person, and one edge per relation between two people (directed; the rows of "
    "A_Relations) or partnership (undirected; each union of A_Partners once)", (
        ("node id", "p and the person's Person_ID in this database"),
        ("label, person_key", "node: the simulation key, the same person in both databases "
                              "(the label is the Person_ID if the person has no key)"),
        ("name, sex, dob, dod", "node: the person's name, Female or Male, date of birth, and "
                                "date of death if recorded"),
        ("kind", "edge: relation or partner"),
        ("relation", "edge: what the event did to each of the two people (the names of their "
                     "two influence types), or the two partners' places in the union (Wife / "
                     "Husband, Affair partner / Affair partner)"),
        ("event_id, time", "edge of a relation: the event and when it happened"),
        ("union_id", "edge of a partnership: the union"),
    ), (PERSON_ID,))

# the SPEHR schema's own tables: a line each; their columns are those of the schema, and the
# *_Types tables beside them name every code
_SCHEMA = {
    "States": "one row per state: a person, a household, a union (a marriage or an affair), "
              "a residence (a person's membership of a household), a pregnancy or an "
              "infection (State_Types names the types)",
    "Events": "one row per event, with its type (Event_Types), its time and the event that "
              "recorded it (Observation_Event_ID: in the observed database, a visit)",
    "Influences": "one row per influence of an event on a state: what the event did "
                  "(Influence_Types) and what it did to the state's observation "
                  "(Observation_Actions)",
    "Memberships": "one row per membership: a member state (a person) belongs to a "
                   "collection state (a household or a union) through a membership state "
                   "(Membership_Types names the kinds)",
    "State_Numbers": "numbers recorded about states (Attribute_Types): a person's sex "
                     "(0 = Female, 1 = Male), the simulation key, ...",
    "State_Texts": "texts recorded about states (Attribute_Types): names, how a person "
                   "entered the record, the union's type",
    "Event_Numbers": "numbers recorded about events (Attribute_Types): a visit's round, "
                     "whether it found the household",
    "Event_Texts": "texts recorded about events (Attribute_Types): cause of death, VA "
                   "cause, HIV test result, the kind of move; and, at the start of the "
                   "complete history, that it holds every HIV infection (HIV infections: all "
                   "recorded)",
    "State_Types": "metadata: the types of state",
    "Event_Types": "metadata: the types of event",
    "Influence_Actions": "metadata: what an influence does to a state (starts it, stops it, "
                         "happens during it, refers to it)",
    "Observation_Actions": "metadata: what an influence does to the observation of a state "
                           "(Start, Stop-Start, Stop, No change)",
    "Influence_Types": "metadata: every kind of influence, with its event type, state type, "
                       "action and counterpart (the influence of the other person in the "
                       "same event)",
    "Membership_Types": "metadata: the kinds of membership (household residence, wife, "
                        "husband, affair partner)",
    "Attribute_Types": "metadata: the attributes of states and events",
    "State_Attributes": "metadata: which attributes each type of state has",
    "Event_Attributes": "metadata: which attributes each type of event has",
    "Analysis_Concepts": "metadata: the events the analyses count (Born, Birth, Death, "
                         "In-migration, ...)",
    "Analysis_Influence_Types": "metadata: the influence types each analysis concept counts",
    "Metadata_Version": "metadata: the version of these metadata tables",
}
TABLES.update({k: Table(f"{k} (SPEHR schema)", v) for k, v in _SCHEMA.items()})
# their columns (the same name means the same in every table of the schema)
SCHEMA_COLUMNS = {
    "State_ID": "a state's ID (a person's State_ID is the Person_ID of the analysis tables)",
    "State_Type_ID": "the type of state: a code of State_Types (2 is a person)",
    "Event_ID": "an event's ID",
    "Event_Type_ID": "the type of event: a code of Event_Types",
    "Observation_Event_ID": "the event that recorded the row: in the observed database, the "
                            "visit that learned of it (empty if none)",
    "Event_Timestamp": "when the event happened",
    "Influence_Type_ID": "what the event did to the state: a code of Influence_Types",
    "Observation_Action_ID": "what the row did to the observation of the state: a code of "
                             "Observation_Actions (1 Start, 2 Stop-Start, 3 Stop, 4 No "
                             "change)",
    "Influence_Action_ID": "what the influence does to the state: a code of "
                           "Influence_Actions (1 Start, 2 During, 3 Stop, 6 Refers to)",
    "Counterpart_Influence_Type_ID": "the influence type of the other person in the same "
                                     "event (empty if none)",
    "Collection_State_ID": "the collection: a household or a union (a State_ID)",
    "Membership_State_ID": "the state that is the membership itself, if it has one (a "
                           "State_ID: the residence of a person in a household)",
    "Member_State_ID": "the member: a person (a State_ID)",
    "Membership_Percent": "the share of the member that belongs (100)",
    "Membership_Type_ID": "the kind of membership: a code of Membership_Types (1 household "
                          "residence, 2 wife, 3 husband, 4 affair partner)",
    "Collection_State_Type_ID": "the type of state of the collection",
    "Member_State_Type_ID": "the type of state of the member",
    "Attribute_Type_ID": "the attribute: a code of Attribute_Types",
    "Attribute_Data_Type": "Number or Short Text",
    "State_Number": "the attribute's value, a number",
    "State_Text": "the attribute's value, a text",
    "Event_Number": "the attribute's value, a number",
    "Event_Text": "the attribute's value, a text",
    "Analysis_Concept_ID": "the analysis concept: a code of Analysis_Concepts",
    "In_Event_Rates": "1 if A_Time_Sex_Age_Event_Rates lists the concept as a kind of event",
    "Metadata_Version": "the version of the metadata tables",
    "Metadata_Date": "its date",
    "Metadata_Description": "what it holds",
}


def _schema(column):
    """The meaning of a column of the SPEHR schema's tables ("" if it is not one)."""
    if column in SCHEMA_COLUMNS:
        return SCHEMA_COLUMNS[column]
    return "the name" if column.endswith("_Name") else \
        "what it means" if column.endswith("_Description") else ""

# objects only the DuckDB file has (docs/spec/spehr-analysis.md, section 5)
DUCKDB_ONLY = (
    ("Select_*", "views of the SQL analyses: the events, the persons and their attributes"),
    ("tmp_*", "working tables of the SQL analyses"),
    ("Check_*", "views that list any breach of the metadata's rules (empty if all is well)"),
    ("V_Persons", "view: every person with Person_ID, Person_Key, name, sex, DOB and DOD"),
    ("V_Person_Event_History", "view: every influence on a person, with names"),
)


# ----------------------------------------------------------------------------- year by year

# what each of the year-by-year table's measures means (yearly.py's keys); the Scenarios tab's
# download uses the same measures
MEASURES = {
    "year": "the calendar year of the record; End: the end of the record",
    "people": "people living in the area at the start of the year (the day of the year on "
              "which the record began: 1 January, unless the calendar date of year 0 is "
              "another); End: at the end of the record",
    "away": "people who have moved away and are alive, then",
    "households": "households in the area, then",
    "hh_size": "people in the area / households, then",
    "married": "% of women aged 15-49 in the area who are married, then",
    "affair": "% of people aged 15-49 in the area who are in an affair, then",
    "polygyny": "% of married men with two or more wives, then",
    "hiv": "% of people aged 15-49 in the area who are HIV-positive, then",
    "py": "person-years observed in the year (in the complete history: lived in the area)",
    "births": "births in the year to mothers observed then (each birth once)",
    "cbr": "births per 1,000 person-years",
    "deaths": "deaths in the year of people observed then",
    "cdr": "deaths per 1,000 person-years",
    "in": "moves into the area in the year",
    "out": "moves out of the area in the year",
    "marriages": "marriages in the year, counted for the woman, so once each",
    "separations": "separations in the year, counted for the woman, so once each",
    "aids": "deaths from AIDS in the year (the cause in the complete history)",
    "affairs": "affairs begun in the year, counted for the woman, so once each",
    "infections": "HIV infections in the year, mother-to-child ones included",
    "mtct": "of them, infections from mother to child",
    "tested": "HIV tests done in the year's serosurvey (a positive or a negative result)",
    "positive": "% of those tests that were positive",
}
_RECORDED = dict(MEASURES, aids="deaths in the year that the verbal autopsy called AIDS")
_YEARLY_NOTE = ("The year's events and rates come from the SPEHR analyses with 1-year "
                "periods: events to people while they are observed (in the complete "
                "history, while in the area), per 1,000 person-years observed.")

TABLES.update({
    "yearly_truth": Table(
        "SPEHS year by year: the complete history",
        "one row per calendar year of the record, and a last row, End, for the population "
        "at the end of the record",
        tuple(((yearly.plain_heading(h),), MEASURES[k]) for k, h, _ in yearly.HISTORY),
        (_YEARLY_NOTE, "The population at the start of each year comes from the run's "
                       "yearly snapshots.")),
    "yearly_observed": Table(
        "SPEHS year by year: the HDSS record", "one row per calendar year of the record",
        tuple(((yearly.plain_heading(h),), _RECORDED[k]) for k, h, _ in yearly.RECORDED),
        (_YEARLY_NOTE, "The HDSS does not count the population on a date: compare "
                       "person-years.")),
})

TABLES["scenarios"] = Table(
    "Scenarios by year: A and B, the mean and range over the runs",
    "one row per scenario and calendar year of the record, and a last row of each scenario, "
    "End, for the population at the end of the record",
    (("scenario", "A or B"),
     ("year", MEASURES["year"]),
     ("runs", "the number of runs of the scenario (with the seeds in the settings)"))
    + tuple((f"lever_{k}", "the scenario's lever: " + plain(label))
            for k, label, *_ in SC.LEVERS)
    + tuple((", ".join(f"{SC.LINE_COLUMNS[k]}_{s}" for s in SC.STATS),
             f"{MEASURES[k]}: its mean, smallest and largest value over the runs")
            for k in SC.LINES),
    ("A and B use the same seeds, so run k of A and run k of B start alike; once a lever "
     "changes one event they part, and their difference then carries chance too.",
     "Each run's numbers come from its complete history: the population at the start of "
     "each year from the run's yearly snapshots, the year's events and rates from the SPEHR "
     "analyses with 1-year periods (events to people while they are in the area). The "
     "event columns are empty on the End row."))


# ----------------------------------------------------------------------------- reading it

def entry(key):
    """The dictionary entry of a table: `key` is a table's name, or an Export list key. A
    table with no entry gets an empty one, so a download never fails for want of a
    description (tests/test_download_records.py finds any such table)."""
    key = ALIASES.get(key, key)
    return TABLES.get(key) or Table(key, "")


def _names(group):
    """The columns of an entry's line: "a, b" names two; a tuple names its members as they
    are (a column whose own name has a comma)."""
    return list(group) if isinstance(group, tuple) else [c.strip() for c in group.split(", ")]


def meanings(key):
    """{column: meaning} of a table, the grouped columns apart."""
    return {c: m for group, m in entry(key).columns for c in _names(group)}


def columns(key):
    """The table's columns, in order."""
    return [c for group, _ in entry(key).columns for c in _names(group)]


def describe(key, cols=None, group=False):
    """(title, what a row is, [(column, meaning)], notes) for a table as it is written:
    `cols` are its columns (all the entry's if None). A column with no entry gets an empty
    meaning; tests/test_download_records.py finds any. `group`: columns that share a meaning
    in the entry stay on one line ("DOB, DOD"), as the Guide shows them."""
    e = entry(key)
    known = meanings(key)
    cols = columns(key) if cols is None else list(cols)
    if not e.columns:               # a table of the SPEHR schema
        return e.title, e.rows, [(c, _schema(c)) for c in cols], e.notes
    if not group:
        return e.title, e.rows, [(c, known.get(c, "")) for c in cols], e.notes
    out, seen = [], set()
    for names, meaning in e.columns:
        here = [c for c in _names(names) if c in cols]
        if here:
            out.append((", ".join(here), meaning))
            seen.update(here)
    return e.title, e.rows, out + [(c, "") for c in cols if c not in seen], e.notes


def markdown(keys, skip=()):
    """The entries as Markdown, for the Guide: a line and a table of columns each, then
    the table's notes (but those in `skip`, which the Guide says once for all)."""
    out = []
    for key in keys:
        e = entry(key)
        out.append(f"**{e.title}**: {e.rows}.")
        if e.columns:
            out.append("\n".join(["| column | meaning |", "|---|---|"]
                                 + [f"| {', '.join(_names(c))} | {m} |"
                                    for c, m in e.columns]))
        out.extend(n for n in e.notes if n not in skip)
    return "\n\n".join(out)


# the tables in the order the Guide lists them
PROJECTION = ("summary_projection", "summary_runs", "counts_projection", "counts_runs", "inputs",
              "lifetables", "micro", "events", "obs_people", "obs_visits", "obs_rounds")
SPEHR = ("A_Observed_Episodes", "A_Observed_Intervals", "A_Observed_Event_Histories",
         "A_Time_Sex_Age_Rates", "A_Time_Sex_Age_Event_Rates", "A_HIV_Prevalence",
         "A_HIV_Incidence", "A_Time_Sex_Age_Population", "A_Time_Household_Sizes",
         "A_Time_Age_Mothers", "A_Time_Sex_Age_Marital_Status",
         "A_Time_Sex_Age_Infection_Sources", "A_Relations", "A_Kin", "A_Partners",
         "A_Partner_Networks", "AD_Time_Intervals", "AD_Age_Groups", "A_Rounds", "graphml")
OTHER = ("yearly_truth", "yearly_observed", "scenarios")
SHARED_NOTES = (PERSON_ID, KEY_LOOKUP, BIRTHS_TWICE, FIRST_INSTANT, UNITS)
