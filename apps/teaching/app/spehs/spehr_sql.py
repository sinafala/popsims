"""The SPEHR analyses in SQL, run by DuckDB.

The reference implementation is the Rust (engines/rust/crates/spehr/src/analysis, Sam,
2026-12-03). This module keeps an equivalent of each of its extracts as SQL, so that every one
can be a view that any reader of the database sees in the same way; the app's test
apps/teaching/tests/test_spehr_analysis.py keeps the two equal. The rules are those of
docs/spec/spehr-analysis.md, cited below by section (§).

The chain began as a port of the queries in the SPEHR 2.0 example databases (Clark 2006); their
names are kept where an object still means what it meant there (A_State_Coalesced_Observed_
Intervals, A_Person_Name_Sex_Observed_Intervals, tmp_Time_Sex_Age_Person_Years,
A_Time_Sex_Age_Rates). Phase 2 of the audit (2026-12-04) rewrote it to Sam's decisions on the
specification's questions Q1-Q24.

The SQL has to run in two versions of DuckDB: the desktop program's (2.0.1) and the browser
build's, which is Pyodide's (1.1.2 in Pyodide 0.27.7). The older one needs the types of a
macro's arguments stated (age_at), and the columns of an ORDER BY named by their table where a
self-join gives two of the name (A_Relations, A_Partners). Until 2026-12-07 these three stopped
every DuckDB download in a browser; apps/teaching/tools/duckdb_versions.py checks a version.

Everything is selected by ID and through the analysis concepts (Analysis_Concepts,
Analysis_Influence_Types), never by name. The concepts used here:
  1 Born, 2 Birth, 3 Death, 4 In-migration, 5 Out-migration, 11 HIV infection, 12 HIV test.
and the event types 1 Initiate and 14 End of record.

The chain, in order (T a table, V a view):
  §2.3  tmp_Events (T)                  events, timestamps to the second
        tmp_Influences (T)              the influence rows the analyses use, with their role
                                        and kind; A_Dropped_Influences (T) the others
  §2.5  Select_Person_Names/Sexes/Keys  one value per attribute, the latest by observation
        tmp_Persons (T)                 P, with DOB, DOD and key
  §2.6  A_State_Coalesced_Observed_Intervals (T), A_Person_Name_Sex_Observed_Intervals (T),
        tmp_Person_Intervals (T)        observed intervals of every state, of persons, numbered
        tmp_In_Migrations (T)           each in-migration and the interval it leads into
  §4.3  A_Observed_Intervals (T)
  §4.4  tmp_Event_Texts (T), tmp_Other_Persons (T), A_Observed_Event_Histories (T)
  §4.19 A_Observed_Episodes (T)         the observed event history (one row per episode)
  §4.8  tmp_Mothers (T), tmp_Mother_To_Child (T)
                                        each person's mother; the infections she transmitted
  §2.7  tmp_Time_Sex_Age_Person_Years (T)
  §4.5  tmp_Person_Events_Observed (T)  the events that count, where they are placed
        A_Time_Sex_Age_Rates (T)
  §4.6  tmp_Event_Kinds (T), tmp_Time_Sex_Age_Event_Counts (T), A_Time_Sex_Age_Event_Rates (T)
  §4.7  tmp_HIV_Tests, tmp_HIV_Infections, tmp_HIV_Recorded, tmp_HIV_Positive_Person_Years,
        tmp_HIV_Test_Counts, A_HIV_Prevalence (T)
  §4.8  tmp_HIV_Test_Spells, tmp_HIV_Negative_Spells, tmp_HIV_Incidence_Exposure,
        tmp_HIV_Incidence_Events, A_HIV_Incidence (T)
  §4.10 A_Relations (T), tmp_Parents (T), A_Kin (T), A_Partners (T), A_Partner_Networks (V)
                                        the graph extracts (docs/design/spehr-graph.md)
  §4.18 A_Time_Sex_Age_Marital_Status (T)  marital status on 1 January
  §4.17 tmp_Infection_Sources (T), A_Time_Sex_Age_Infection_Sources (T)
                                        each infection's source
  §4.14 tmp_Counted (T), tmp_Counted_Households (T), A_Time_Sex_Age_Population (T),
        A_Time_Household_Sizes (T), A_Time_Age_Mothers (T)
                                        structure (docs/design/structure.md)
and the checks of a database against its metadata, Check_Influences, Check_State_Lives and
Check_During (V).
"""

import datetime as _dt

# §4.11: the generations of ancestors A_Kin lists (crates/spehr graph::GENERATIONS)
GENERATIONS = 3

# ----------------------------------------------------------------------------- parameters (§3)

# Ages (§2.4) [Q14]: an age n in a unit is a number of calendar months and then of seconds:
# years: 12 floor(n) months + floor(frac(n) 31,557,600) s; months: floor(n) months +
# floor(frac(n) 2,629,800) s; weeks floor(n 604,800) s; days floor(n 86,400) s. Units are
# year(s), month(s), week(s) or day(s) in any case; anything else is an error.
MACROS = """
CREATE OR REPLACE MACRO age_unit(unit) AS
    CASE regexp_replace(lower(unit), 's$', '')
        WHEN 'year' THEN 'year' WHEN 'month' THEN 'month' WHEN 'week' THEN 'week'
        WHEN 'day' THEN 'day'
        ELSE error('unknown age unit ' || COALESCE('"' || unit || '"', 'NULL')
                   || ': expected year, month, week or day') END;
CREATE OR REPLACE MACRO age_months(n, unit) AS
    CASE age_unit(unit) WHEN 'year' THEN 12 * CAST(floor(n) AS BIGINT)
                        WHEN 'month' THEN CAST(floor(n) AS BIGINT) ELSE 0 END;
CREATE OR REPLACE MACRO age_seconds(n, unit) AS
    CAST(floor(CASE age_unit(unit) WHEN 'year' THEN (n - floor(n)) * 31557600.0
                                   WHEN 'month' THEN (n - floor(n)) * 2629800.0
                                   WHEN 'week' THEN n * 604800.0
                                   ELSE n * 86400.0 END) AS BIGINT);
CREATE OR REPLACE MACRO age_at(dob, months, seconds) AS
    CAST(dob AS TIMESTAMP) + to_months(CAST(months AS INTEGER))
    + to_seconds(CAST(seconds AS BIGINT));
"""


# A week: a period's part in a new year shorter than this is not named in its label, and a last
# period shorter than this is folded into the one before (Sam, 2026-12-04). A record of whole
# years of 365.25 days ends hours into a new year, such as 18:00 on 1 January 2040.
WEEK = _dt.timedelta(days=7)


def period_label(a, b):
    """The label of a period from `a` to `b` (exclusive) [Q12]: its first calendar year, or
    "<first>-<last>" if it runs into a later one. The last year is that of its last second,
    unless the period has less than a WEEK in that year."""
    first, last = a.year, (b - _dt.timedelta(seconds=1)).year
    if last > first and b - _dt.datetime(last, 1, 1) < WEEK:
        last -= 1
    return f"{first}" if last <= first else f"{first}-{last}"


def default_periods(t0, t1, width):
    """AD_Time_Intervals rows (ID, Time_Interval, Start_Date, Stop_Date) by default (§3.1) [Q12,
    Q13]: calendar periods of `width` years (0: one period) from the record's start `t0` (the
    earliest Initiate event) to its end `t1` (the latest event), both whole seconds. Periods
    break at 1 January of the years that are multiples of `width` (2020, 2025, ... for 5) that
    fall after t0 and at or before t1; the last stops one second after t1, so that the
    record's last instant is in it, and is folded into the one before if it is shorter than a
    WEEK (Sam, 2026-12-04). Labels say the calendar years each period runs over
    (period_label)."""
    t0, t1 = _dt.datetime.fromisoformat(str(t0)), _dt.datetime.fromisoformat(str(t1))
    bounds = [t0]
    if width:
        y = (t0.year // width + 1) * width
        while _dt.datetime(y, 1, 1) <= t1:
            bounds.append(_dt.datetime(y, 1, 1))
            y += width
    end = t1 + _dt.timedelta(seconds=1)
    if len(bounds) > 1 and end - bounds[-1] < WEEK:
        bounds.pop()
    bounds.append(end)
    return [(k + 1, period_label(a, b), a, b) for k, (a, b) in enumerate(zip(bounds, bounds[1:]))]


def ad_age_groups(scheme="standard"):
    """AD_Age_Groups rows (ID, Age_Group, Start_Age, Start_Age_Unit, Stop_Age, Stop_Age_Unit)
    (§3.2). standard: 0, 1-4, 5-9, ..., 95-99, 100+ (as in the example databases); five: 0-4,
    5-9, ..., 100+; single: 0, 1, ..., 99, 100+. Any other scheme is an error."""
    if scheme == "single":
        bounds = list(range(0, 101))
    elif scheme == "five":
        bounds = list(range(0, 101, 5))
    elif scheme == "standard":
        bounds = [0, 1] + list(range(5, 101, 5))
    else:
        raise ValueError(f'unknown age groups {scheme!r}: expected "standard", "five" or '
                         '"single"')
    rows = []
    for i, a in enumerate(bounds):
        b = bounds[i + 1] if i + 1 < len(bounds) else 200
        if b == 200:
            name = f"{a}+ Years"
        elif b - a == 1:
            name = f"{a} Years"
        else:
            name = f"{a}-{b - 1} Years"
        rows.append((i + 1, name, float(a), "Year", float(b), "Year"))
    return rows


def set_ad_tables(con, time_rows, age_rows):
    con.execute("CREATE OR REPLACE TABLE AD_Time_Intervals (ID BIGINT, Time_Interval VARCHAR, "
                "Start_Date TIMESTAMP, Stop_Date TIMESTAMP)")
    con.executemany("INSERT INTO AD_Time_Intervals VALUES (?, ?, ?, ?)", time_rows)
    con.execute("CREATE OR REPLACE TABLE AD_Age_Groups (ID BIGINT, Age_Group VARCHAR, "
                "Start_Age DOUBLE, Start_Age_Unit VARCHAR, Stop_Age DOUBLE, "
                "Stop_Age_Unit VARCHAR)")
    con.executemany("INSERT INTO AD_Age_Groups VALUES (?, ?, ?, ?, ?, ?)", age_rows)


# ----------------------------------------------------------------------------- helpers

def person_years_sql(spells):
    """(Time_Interval_ID, Age_Group_ID, Sex, Person_Years) from a query giving spells with the
    columns Person_Sex, DOB, DOD, Start, Stop: the one rule for person-time (§2.7) [Q7]. Each
    spell ends at the person's death; each part of it in a period and an age group counts its
    whole seconds, if positive; person-years are seconds / 31,557,600, not rounded. Age groups
    are matched first by approximate bounds (tmp_Age_Group_Bounds) and then exactly."""
    return f"""
    WITH spells AS ({spells}),
    to_death AS (
        SELECT Person_Sex AS Sex, DOB, Start, LEAST(Stop, COALESCE(DOD, Stop)) AS Stop
        FROM spells WHERE DOB IS NOT NULL),
    in_periods AS (
        SELECT s.Sex, s.DOB, t.ID AS Time_Interval_ID,
               GREATEST(s.Start, t.Start_Date) AS A, LEAST(s.Stop, t.Stop_Date) AS Z
        FROM to_death s JOIN AD_Time_Intervals t
          ON t.Start_Date < s.Stop AND t.Stop_Date > s.Start),
    aged AS (
        SELECT *, date_diff('second', DOB, A) AS Age_A, date_diff('second', DOB, Z) AS Age_Z
        FROM in_periods),
    in_cells AS (
        SELECT p.Time_Interval_ID, p.Sex, g.Age_Group_ID,
               date_diff('second',
                         GREATEST(p.A, age_at(p.DOB, g.Start_Months, g.Start_Seconds)),
                         LEAST(p.Z, age_at(p.DOB, g.Stop_Months, g.Stop_Seconds))) AS Seconds
        FROM aged p JOIN tmp_Age_Group_Bounds g
          ON g.Min_Seconds < p.Age_Z AND g.Max_Seconds > p.Age_A)
    SELECT Time_Interval_ID, Age_Group_ID, Sex, SUM(Seconds) / 31557600.0 AS Person_Years
    FROM in_cells WHERE Seconds > 0
    GROUP BY Time_Interval_ID, Age_Group_ID, Sex"""


def cell_counts_sql(events, by="", counts="COUNT(*) AS Events", period=None):
    """(Time_Interval_ID, Age_Group_ID, Sex, [by], counts) from a query giving events with the
    columns Person_Sex, DOB, T (when the event is placed) and the columns `by`: each event in
    the period and the age group that contain T (§2.8); none without a DOB. With `period`, a
    column of the events naming the period (its ID) instead: the period need not contain T
    (a count on a period's first instant goes to that period only, §4.14)."""
    by_cols = "".join(f", e.{c.strip()}" for c in by.split(",") if c.strip())
    in_period = (f"t.ID = e.{period}" if period else
                 "t.Start_Date <= e.T AND t.Stop_Date > e.T")
    return f"""
    WITH events AS ({events}),
    aged AS (
        SELECT *, date_diff('second', DOB, T) AS Age_Seconds FROM events WHERE DOB IS NOT NULL)
    SELECT t.ID AS Time_Interval_ID, g.Age_Group_ID, e.Person_Sex AS Sex{by_cols}, {counts}
    FROM aged e
    JOIN AD_Time_Intervals t ON {in_period}
    JOIN tmp_Age_Group_Bounds g
      ON g.Min_Seconds <= e.Age_Seconds AND g.Max_Seconds > e.Age_Seconds
    WHERE age_at(e.DOB, g.Start_Months, g.Start_Seconds) <= e.T
      AND age_at(e.DOB, g.Stop_Months, g.Stop_Seconds) > e.T
    GROUP BY t.ID, g.Age_Group_ID, e.Person_Sex{by_cols}"""


def _in_concept(column, concept):
    return (f"{column} IN (SELECT Influence_Type_ID FROM Analysis_Influence_Types "
            f"WHERE Analysis_Concept_ID = {concept})")


# A rate per 1,000, missing when its denominator is 0 or missing (§4.5) [Q8].
def _per_1000(n, py):
    return f"{n} / NULLIF({py}, 0) * 1000"


# ----------------------------------------------------------------------------- the chain

# (kind, name, SQL), run in order; kind is "view" or "table"
CHAIN = [
    # §3.2: each age group's bounds as months and seconds of age [Q14], and approximate bounds
    # in seconds of age (a month as 2,629,800 s, 31 days of margin) to find candidate groups
    ("table", "tmp_Age_Group_Bounds", """
        WITH g AS (
            SELECT ID AS Age_Group_ID,
                   age_months(Start_Age, Start_Age_Unit) AS Start_Months,
                   age_seconds(Start_Age, Start_Age_Unit) AS Start_Seconds,
                   age_months(Stop_Age, Stop_Age_Unit) AS Stop_Months,
                   age_seconds(Stop_Age, Stop_Age_Unit) AS Stop_Seconds
            FROM AD_Age_Groups)
        SELECT *, Start_Months * 2629800 + Start_Seconds - 2678400 AS Min_Seconds,
               Stop_Months * 2629800 + Stop_Seconds + 2678400 AS Max_Seconds
        FROM g"""),
    # §2.4: one precision, the second [Q20]; each event with the time of the event that
    # recorded it (missing if that is not in Events)
    ("table", "tmp_Events", """
        SELECT e.Event_ID, e.Event_Type_ID, e.Observation_Event_ID,
               date_trunc('second', e.Event_Timestamp) AS Event_Timestamp,
               date_trunc('second', r.Event_Timestamp) AS Recorded_Timestamp
        FROM Events e LEFT JOIN Events r ON r.Event_ID = e.Observation_Event_ID"""),
    # §2.3: the influence rows the analyses use: their influence type and its action, event,
    # event type, timestamp, state, state type and observation action all known. Role: the
    # concept that says what the influence is to the analyses (1 Born, 4 In-migration,
    # 5 Out-migration, 11 HIV infection, 12 HIV test, 13 Mother's death); Kind: its concept in the
    # event rates
    ("table", "tmp_Influences", """
        WITH concepts AS (
            SELECT a.Influence_Type_ID,
                   MIN(a.Analysis_Concept_ID) FILTER (
                       WHERE a.Analysis_Concept_ID IN (1, 4, 5, 11, 12, 13)) AS Role,
                   MIN(a.Analysis_Concept_ID) FILTER (WHERE c.In_Event_Rates = 1) AS Kind_ID
            FROM Analysis_Influence_Types a
            JOIN Analysis_Concepts c ON c.Analysis_Concept_ID = a.Analysis_Concept_ID
            GROUP BY a.Influence_Type_ID)
        SELECT ROW_NUMBER() OVER () AS Row_ID, i.Influence_Type_ID, i.Event_ID, i.State_ID,
               i.Observation_Action_ID, e.Event_Type_ID, e.Event_Timestamp, s.State_Type_ID,
               it.Influence_Action_ID, c.Role, c.Kind_ID, k.Analysis_Concept_Name AS Kind
        FROM Influences i
        JOIN Influence_Types it ON it.Influence_Type_ID = i.Influence_Type_ID
        JOIN Influence_Actions ia ON ia.Influence_Action_ID = it.Influence_Action_ID
        JOIN tmp_Events e ON e.Event_ID = i.Event_ID
        JOIN Event_Types et ON et.Event_Type_ID = e.Event_Type_ID
        JOIN States s ON s.State_ID = i.State_ID
        JOIN State_Types st ON st.State_Type_ID = s.State_Type_ID
        JOIN Observation_Actions oa ON oa.Observation_Action_ID = i.Observation_Action_ID
        LEFT JOIN concepts c ON c.Influence_Type_ID = i.Influence_Type_ID
        LEFT JOIN Analysis_Concepts k ON k.Analysis_Concept_ID = c.Kind_ID
        WHERE e.Event_Timestamp IS NOT NULL"""),
    # §2.3 [Q18]: the influence rows left out, each with its first problem
    ("table", "A_Dropped_Influences", """
        SELECT i.Event_ID, i.State_ID, i.Influence_Type_ID, i.Observation_Action_ID,
               CASE WHEN it.Influence_Type_ID IS NULL THEN 'unknown influence type'
                    WHEN ia.Influence_Action_ID IS NULL THEN 'unknown influence action'
                    WHEN e.Event_ID IS NULL THEN 'missing event'
                    WHEN et.Event_Type_ID IS NULL THEN 'unknown event type'
                    WHEN e.Event_Timestamp IS NULL THEN 'event with no timestamp'
                    WHEN s.State_ID IS NULL THEN 'missing state'
                    WHEN st.State_Type_ID IS NULL THEN 'unknown state type'
                    ELSE 'unknown observation action' END AS Problem
        FROM Influences i
        LEFT JOIN Influence_Types it ON it.Influence_Type_ID = i.Influence_Type_ID
        LEFT JOIN Influence_Actions ia ON ia.Influence_Action_ID = it.Influence_Action_ID
        LEFT JOIN tmp_Events e ON e.Event_ID = i.Event_ID
        LEFT JOIN Event_Types et ON et.Event_Type_ID = e.Event_Type_ID
        LEFT JOIN States s ON s.State_ID = i.State_ID
        LEFT JOIN State_Types st ON st.State_Type_ID = s.State_Type_ID
        LEFT JOIN Observation_Actions oa ON oa.Observation_Action_ID = i.Observation_Action_ID
        WHERE it.Influence_Type_ID IS NULL OR ia.Influence_Action_ID IS NULL
           OR e.Event_ID IS NULL OR et.Event_Type_ID IS NULL OR e.Event_Timestamp IS NULL
           OR s.State_ID IS NULL OR st.State_Type_ID IS NULL
           OR oa.Observation_Action_ID IS NULL
        ORDER BY i.Event_ID, i.State_ID, i.Influence_Type_ID, i.Observation_Action_ID"""),
    # every usable influence with the names of its event, influence, actions and state
    ("view", "Select_Event_Influence_State", """
        SELECT f.Event_ID, f.Event_Type_ID, et.Event_Name AS Event, f.Event_Timestamp,
               f.Influence_Type_ID, it.Influence_Name,
               ia.Influence_Action_Name AS Influence_Action, f.Observation_Action_ID,
               oa.Observation_Action_Name AS Observation_Action, f.State_ID, f.State_Type_ID,
               st.State_Name AS State
        FROM tmp_Influences f
        JOIN Event_Types et ON et.Event_Type_ID = f.Event_Type_ID
        JOIN Influence_Types it ON it.Influence_Type_ID = f.Influence_Type_ID
        JOIN Influence_Actions ia ON ia.Influence_Action_ID = f.Influence_Action_ID
        JOIN Observation_Actions oa ON oa.Observation_Action_ID = f.Observation_Action_ID
        JOIN State_Types st ON st.State_Type_ID = f.State_Type_ID"""),

    # §2.5 [Q16]: one value per attribute, the latest by observation: the row whose recording
    # event is latest, then the greatest Observation_Event_ID, then the greatest value
    ("view", "Select_Person_Names", """
        SELECT t.State_ID, t.State_Text AS Person_Name
        FROM State_Texts t LEFT JOIN tmp_Events r ON r.Event_ID = t.Observation_Event_ID
        WHERE t.State_Type_ID = 2 /* Person */ AND t.Attribute_Type_ID = 1 /* Name */
        QUALIFY ROW_NUMBER() OVER (
            PARTITION BY t.State_ID ORDER BY r.Event_Timestamp DESC NULLS LAST,
            t.Observation_Event_ID DESC NULLS LAST, t.State_Text DESC NULLS LAST) = 1"""),
    ("view", "Select_Person_Sexes", """
        SELECT n.State_ID, CASE n.State_Number WHEN 0 THEN 'Female' WHEN 1 THEN 'Male'
                                ELSE '?' END AS Person_Sex
        FROM State_Numbers n LEFT JOIN tmp_Events r ON r.Event_ID = n.Observation_Event_ID
        WHERE n.State_Type_ID = 2 /* Person */ AND n.Attribute_Type_ID = 2 /* Sex */
        QUALIFY ROW_NUMBER() OVER (
            PARTITION BY n.State_ID ORDER BY r.Event_Timestamp DESC NULLS LAST,
            n.Observation_Event_ID DESC NULLS LAST, n.State_Number DESC) = 1"""),
    ("view", "Select_Person_Keys", """
        SELECT n.State_ID, n.State_Number AS Person_Key
        FROM State_Numbers n LEFT JOIN tmp_Events r ON r.Event_ID = n.Observation_Event_ID
        WHERE n.State_Type_ID = 2 /* Person */ AND n.Attribute_Type_ID = 6 /* Simulation key */
        QUALIFY ROW_NUMBER() OVER (
            PARTITION BY n.State_ID ORDER BY r.Event_Timestamp DESC NULLS LAST,
            n.Observation_Event_ID DESC NULLS LAST, n.State_Number DESC) = 1"""),
    # the sexes of the grid (§2.9): of every state with a sex
    ("view", "Select_Sexes", "SELECT DISTINCT Person_Sex AS Sex FROM Select_Person_Sexes"),
    # each state's start (its earliest influence with the action Start) and stop (latest Stop)
    ("view", "Select_State_Starts_Stops", """
        SELECT State_ID,
               MIN(Event_Timestamp) FILTER (WHERE Influence_Action_ID = 1) AS Start_Timestamp,
               MAX(Event_Timestamp) FILTER (WHERE Influence_Action_ID = 3) AS Stop_Timestamp
        FROM tmp_Influences GROUP BY State_ID"""),
    # P: the states with a person's name and sex
    ("table", "tmp_Persons", """
        SELECT n.State_ID AS Person_ID, n.Person_Name, x.Person_Sex,
               ss.Start_Timestamp AS DOB, ss.Stop_Timestamp AS DOD, k.Person_Key
        FROM Select_Person_Names n
        JOIN Select_Person_Sexes x ON x.State_ID = n.State_ID
        LEFT JOIN Select_State_Starts_Stops ss ON ss.State_ID = n.State_ID
        LEFT JOIN Select_Person_Keys k ON k.State_ID = n.State_ID"""),
    ("view", "Select_Person_Names_Sexes_Vital_Dates", """
        SELECT Person_ID, Person_Name, Person_Sex, DOB, DOD FROM tmp_Persons"""),

    # §2.6 [Q10, Q11]: observation read row by row, in order of time, event and action. A row
    # opens an interval if it is a Start, or a Stop-Start with none open (first, or after a
    # Stop); it belongs to the open interval if it opens one, or follows any row but a Stop. An
    # interval runs from its first row to its last: a lone observation is [t, t], and a Start
    # while one is open ends that one at its last row. Touching intervals stay apart.
    ("table", "A_State_Coalesced_Observed_Intervals", """
        WITH actions AS (
            SELECT State_ID, Event_Timestamp AS T, Observation_Action_ID AS Action,
                   LAG(Observation_Action_ID) OVER w AS Previous,
                   ROW_NUMBER() OVER w AS N
            FROM tmp_Influences
            WHERE Observation_Action_ID IN (1, 2, 3) /* Start, Stop-Start, Stop */
            WINDOW w AS (PARTITION BY State_ID
                         ORDER BY Event_Timestamp, Event_ID, Observation_Action_ID)),
        marked AS (
            SELECT *, Action = 1 OR (Action = 2 AND COALESCE(Previous, 3) = 3) AS Opens
            FROM actions),
        numbered AS (
            SELECT *, SUM(CAST(Opens AS INTEGER)) OVER (PARTITION BY State_ID ORDER BY N)
                          AS Interval_No,
                   Opens OR COALESCE(Previous, 3) <> 3 AS Observed
            FROM marked)
        SELECT State_ID, MIN(T) AS Start, MAX(T) AS Stop
        FROM numbered WHERE Observed
        GROUP BY State_ID, Interval_No
        ORDER BY State_ID, Start, Stop"""),
    ("table", "A_Person_Name_Sex_Observed_Intervals", """
        SELECT p.Person_ID, p.Person_Name, p.Person_Sex, p.DOB, p.DOD, c.Start, c.Stop
        FROM tmp_Persons p JOIN A_State_Coalesced_Observed_Intervals c
          ON c.State_ID = p.Person_ID
        ORDER BY p.Person_ID, c.Start, c.Stop"""),
    # the persons' intervals numbered, with the previous one's stop (§4.3)
    ("table", "tmp_Person_Intervals", """
        SELECT Person_ID, Person_Sex, DOB, DOD,
               ROW_NUMBER() OVER w AS Interval, Start, Stop,
               COALESCE(LAG(Stop) OVER w, TIMESTAMP '0001-01-01') AS Prev_Stop
        FROM A_Person_Name_Sex_Observed_Intervals
        WINDOW w AS (PARTITION BY Person_ID ORDER BY Start, Stop)"""),
    # §2.6 [Q1, Q23]: each in-migration leads into the person's first interval that it
    # precedes or falls in other than at its stop (a move at the stop of one interval belongs
    # to the next); it is observed at its own time if it falls in that interval, else at the
    # interval's start, the first observation after it
    ("table", "tmp_In_Migrations", """
        SELECT f.Row_ID, f.State_ID AS Person_ID, f.Event_Timestamp,
               MIN(i.Interval) AS Interval,
               GREATEST(f.Event_Timestamp, arg_min(i.Start, i.Interval)) AS Observed_Timestamp
        FROM tmp_Influences f
        JOIN tmp_Person_Intervals i ON i.Person_ID = f.State_ID
         AND (f.Event_Timestamp <= i.Start OR f.Event_Timestamp < i.Stop)
        WHERE f.Role = 4 /* In-migration */
        GROUP BY f.Row_ID, f.State_ID, f.Event_Timestamp"""),

    # §4.4 [Q9]: the other person of each influence on a person: the one with the counterpart
    # influence in the same event (the smallest State_ID, for twins)
    ("table", "tmp_Other_Persons", """
        SELECT a.Row_ID, MIN(b.State_ID) AS Other_Person_ID
        FROM tmp_Influences a
        JOIN tmp_Persons p ON p.Person_ID = a.State_ID
        JOIN Influence_Types t ON t.Influence_Type_ID = a.Influence_Type_ID
        JOIN tmp_Influences b ON b.Event_ID = a.Event_ID
         AND b.Influence_Type_ID = t.Counterpart_Influence_Type_ID AND b.State_ID <> a.State_ID
        GROUP BY a.Row_ID"""),
    # §4.8 [Q2] (Sam, 2026-12-04): each person's mother, the other person of their "Born"
    # influence (the smallest, if several); and the "HIV infection" influences whose other
    # person, who transmitted the infection, is the person's mother: mother-to-child
    ("table", "tmp_Mothers", """
        SELECT f.State_ID AS Person_ID, MIN(o.Other_Person_ID) AS Mother_ID
        FROM tmp_Influences f JOIN tmp_Other_Persons o ON o.Row_ID = f.Row_ID
        WHERE f.Role = 1 /* Born */
        GROUP BY f.State_ID"""),
    ("table", "tmp_Mother_To_Child", """
        SELECT f.Row_ID
        FROM tmp_Influences f
        JOIN tmp_Other_Persons o ON o.Row_ID = f.Row_ID
        JOIN tmp_Mothers m ON m.Person_ID = f.State_ID AND m.Mother_ID = o.Other_Person_ID
        WHERE f.Role = 11 /* HIV infection */"""),
    # §4.3: how each interval began and ended, and a baby's mother [Q5, Q17, Q23]
    ("table", "A_Observed_Intervals", """
        WITH at_start AS (
            SELECT i.Person_ID, i.Interval,
                   BOOL_OR(f.Role = 1) AS Born,
                   BOOL_OR(f.Event_Type_ID = 1 /* Initiate */) AS Enrolled,
                   MIN(o.Other_Person_ID) FILTER (WHERE f.Role = 1) AS Mother_ID
            FROM tmp_Person_Intervals i
            JOIN tmp_Influences f ON f.State_ID = i.Person_ID AND f.Event_Timestamp = i.Start
            LEFT JOIN tmp_Other_Persons o ON o.Row_ID = f.Row_ID
            GROUP BY i.Person_ID, i.Interval),
        at_stop AS (
            SELECT i.Person_ID, i.Interval,
                   BOOL_OR(f.Role = 5) AS Moved_Out,
                   BOOL_OR(f.Event_Type_ID = 14 /* End of record */) AS Record_Ended
            FROM tmp_Person_Intervals i
            JOIN tmp_Influences f ON f.State_ID = i.Person_ID AND f.Event_Timestamp = i.Stop
            GROUP BY i.Person_ID, i.Interval),
        moved_in AS (
            SELECT m.Person_ID, m.Interval, BOOL_OR(m.Event_Timestamp = i.Start) AS At_Start,
                   BOOL_OR(m.Event_Timestamp < i.Start) AS Before_Start
            FROM tmp_In_Migrations m
            JOIN tmp_Person_Intervals i ON i.Person_ID = m.Person_ID AND i.Interval = m.Interval
            GROUP BY m.Person_ID, m.Interval)
        SELECT i.Person_ID, p.Person_Key, p.Person_Name, p.Person_Sex, p.DOB, p.DOD,
               CASE WHEN i.Interval = 1 THEN s.Mother_ID END AS Mother_ID, i.Interval, i.Start,
               CASE WHEN s.Born THEN 'birth'
                    WHEN m.At_Start THEN 'in-migration'
                    WHEN m.Before_Start THEN 'first observation after in-migration'
                    WHEN s.Enrolled THEN 'enrollment'
                    ELSE 'first observation' END AS Start_Type,
               i.Stop,
               CASE WHEN p.DOD = i.Stop THEN 'death'
                    WHEN e.Moved_Out THEN 'out-migration'
                    WHEN e.Record_Ended THEN 'end of record'
                    ELSE 'last observation' END AS Stop_Type,
               date_diff('second', i.Start, i.Stop) / 31557600.0 AS Years
        FROM tmp_Person_Intervals i
        JOIN tmp_Persons p ON p.Person_ID = i.Person_ID
        LEFT JOIN at_start s ON s.Person_ID = i.Person_ID AND s.Interval = i.Interval
        LEFT JOIN at_stop e ON e.Person_ID = i.Person_ID AND e.Interval = i.Interval
        LEFT JOIN moved_in m ON m.Person_ID = i.Person_ID AND m.Interval = i.Interval
        ORDER BY i.Person_ID, i.Interval"""),

    # §2.8 [Q19]: each event's texts; Detail by attribute, then text
    ("table", "tmp_Event_Texts", """
        SELECT x.Event_ID,
               string_agg(a.Attribute_Name || ': ' || x.Event_Text, '; '
                          ORDER BY x.Attribute_Type_ID, x.Event_Text)
                   FILTER (WHERE a.Attribute_Type_ID IS NOT NULL) AS Detail,
               MAX(x.Event_Text) FILTER (WHERE x.Attribute_Type_ID = 13) AS Cause,
               MAX(x.Event_Text) FILTER (WHERE x.Attribute_Type_ID = 14) AS VA,
               MAX(x.Event_Text) FILTER (WHERE x.Attribute_Type_ID = 15) AS Result
        FROM Event_Texts x
        LEFT JOIN Attribute_Types a ON a.Attribute_Type_ID = x.Attribute_Type_ID
        WHERE x.Event_Text IS NOT NULL
        GROUP BY x.Event_ID"""),
    # every influence on a person in P, with the person and the event's texts
    ("view", "Select_Person_Event_Kinds", """
        SELECT f.*, p.Person_Sex, p.DOB, p.DOD, x.Detail, x.Cause, x.VA, x.Result
        FROM tmp_Influences f
        JOIN tmp_Persons p ON p.Person_ID = f.State_ID
        LEFT JOIN tmp_Event_Texts x ON x.Event_ID = f.Event_ID"""),
    # §4.4 [Q1, Q18, Q19, Q23, Q24]: in each interval, each influence on the person within it
    # (ends included) other than an in-migration, and the in-migrations that lead into it
    ("table", "A_Observed_Event_Histories", """
        WITH members AS (
            SELECT i.Person_ID, i.Interval, f.Row_ID
            FROM tmp_Person_Intervals i
            JOIN tmp_Influences f ON f.State_ID = i.Person_ID
             AND f.Event_Timestamp BETWEEN i.Start AND i.Stop
            WHERE f.Role IS DISTINCT FROM 4 /* In-migration */
            UNION ALL
            SELECT Person_ID, Interval, Row_ID FROM tmp_In_Migrations),
        -- the influence types in order of name, then ID, for Seq
        names AS (
            SELECT Influence_Type_ID, Influence_Name,
                   ROW_NUMBER() OVER (ORDER BY Influence_Name, Influence_Type_ID) AS Name_Rank
            FROM Influence_Types),
        rows AS (
            SELECT iv.Person_ID, iv.Person_Key, iv.Interval, iv.Start, iv.Stop, iv.Start_Type,
                   iv.Stop_Type, f.Event_ID, f.Event_Timestamp, et.Event_Name AS Event,
                   it.Influence_Name, it.Name_Rank, f.Observation_Action_ID,
                   oa.Observation_Action_Name AS Observation_Action, f.Kind, x.Detail,
                   o.Other_Person_ID, e.Recorded_Timestamp
            FROM members m
            JOIN A_Observed_Intervals iv ON iv.Person_ID = m.Person_ID
             AND iv.Interval = m.Interval
            JOIN tmp_Influences f ON f.Row_ID = m.Row_ID
            JOIN Event_Types et ON et.Event_Type_ID = f.Event_Type_ID
            JOIN names it ON it.Influence_Type_ID = f.Influence_Type_ID
            JOIN Observation_Actions oa ON oa.Observation_Action_ID = f.Observation_Action_ID
            JOIN tmp_Events e ON e.Event_ID = f.Event_ID
            LEFT JOIN tmp_Event_Texts x ON x.Event_ID = f.Event_ID
            LEFT JOIN tmp_Other_Persons o ON o.Row_ID = f.Row_ID)
        SELECT Person_ID, Person_Key, Interval,
               ROW_NUMBER() OVER (PARTITION BY Person_ID, Interval
                                  ORDER BY Event_Timestamp, Event_ID, Name_Rank,
                                           Observation_Action_ID) AS Seq,
               Event_Timestamp, Event, Influence_Name, Observation_Action, Kind, Detail,
               Other_Person_ID, Recorded_Timestamp, Event_ID,
               Event_Timestamp >= Start AS In_Interval,
               Event_Timestamp = Start AND Observation_Action_ID IN (1, 2) AS Starts_Interval,
               Event_Timestamp = Stop AND Observation_Action_ID IN (2, 3) AS Stops_Interval,
               Start_Type, Stop_Type
        FROM rows ORDER BY Person_ID, Interval, Seq"""),

    # §4.19 (Sam, 2026-12-05): the observed event history. Each interval is cut at every event
    # of interest in it (an influence with a kind that counts, each once: at the instant two
    # intervals touch it belongs to the earlier), so each episode runs from one event to the
    # next. The interval's first episode starts with its start type and its last stops with its
    # stop type, named as the events are; the in-migration that begins it and the death or
    # out-migration that ends it are those boundaries, not cuts; any other in-migration
    # attached to it is a cut at its time (or at the start, if earlier). Events at one instant
    # are consecutive episodes in 4.4's order (time, event, influence name, type, action, row).
    ("table", "A_Observed_Episodes", """
        WITH names AS (
            SELECT Influence_Type_ID,
                   ROW_NUMBER() OVER (ORDER BY Influence_Name, Influence_Type_ID) AS Name_Rank
            FROM Influence_Types),
        concept AS (
            SELECT COALESCE(MAX(Analysis_Concept_Name) FILTER (WHERE Analysis_Concept_ID = 1),
                            'birth') AS Born,
                   COALESCE(MAX(Analysis_Concept_Name) FILTER (WHERE Analysis_Concept_ID = 3),
                            'death') AS Death,
                   COALESCE(MAX(Analysis_Concept_Name) FILTER (WHERE Analysis_Concept_ID = 4),
                            'in-migration') AS In_Migration,
                   COALESCE(MAX(Analysis_Concept_Name) FILTER (WHERE Analysis_Concept_ID = 5),
                            'out-migration') AS Out_Migration
            FROM Analysis_Concepts),
        inside AS (
            SELECT i.Person_ID, MIN(i.Interval) AS Interval, f.Row_ID
            FROM tmp_Person_Intervals i
            JOIN tmp_Influences f ON f.State_ID = i.Person_ID
             AND f.Event_Timestamp BETWEEN i.Start AND i.Stop
            WHERE f.Kind_ID IS NOT NULL AND f.Role IS DISTINCT FROM 4 /* In-migration */
            GROUP BY i.Person_ID, f.Row_ID),
        moves AS (
            SELECT m.Person_ID, m.Interval, m.Row_ID, m.Event_Timestamp AS T0, iv.Start,
                   iv.Start_Type IN ('in-migration', 'first observation after in-migration')
                       AND m.Event_Timestamp <= iv.Start AS Eligible,
                   f.Event_ID, n.Name_Rank, f.Observation_Action_ID
            FROM tmp_In_Migrations m
            JOIN A_Observed_Intervals iv ON iv.Person_ID = m.Person_ID
             AND iv.Interval = m.Interval
            JOIN tmp_Influences f ON f.Row_ID = m.Row_ID
            JOIN names n ON n.Influence_Type_ID = f.Influence_Type_ID),
        begins AS (            -- the in-migration that begins each interval, if any
            SELECT Person_ID, Interval, arg_max(Row_ID, (T0, Event_ID, Name_Rank,
                                                         Observation_Action_ID, Row_ID)) AS Row_ID
            FROM moves WHERE Eligible GROUP BY Person_ID, Interval),
        cuts AS (
            SELECT x.Person_ID, x.Interval, f.Row_ID, f.Event_Timestamp AS T, f.Event_ID,
                   n.Name_Rank, f.Observation_Action_ID, f.Kind_ID,
                   CASE WHEN v.Row_ID IS NOT NULL THEN f.Kind || ' (mother-to-child)'
                        ELSE f.Kind END AS Label
            FROM inside x
            JOIN tmp_Influences f ON f.Row_ID = x.Row_ID
            JOIN names n ON n.Influence_Type_ID = f.Influence_Type_ID
            LEFT JOIN tmp_Mother_To_Child v ON v.Row_ID = f.Row_ID
            UNION ALL
            SELECT m.Person_ID, m.Interval, m.Row_ID, GREATEST(m.T0, m.Start), m.Event_ID,
                   m.Name_Rank, m.Observation_Action_ID, COALESCE(f.Kind_ID, 4),
                   COALESCE(f.Kind, (SELECT In_Migration FROM concept))
            FROM moves m
            JOIN tmp_Influences f ON f.Row_ID = m.Row_ID
            WHERE NOT EXISTS (SELECT 1 FROM begins b WHERE b.Row_ID = m.Row_ID
                               AND b.Person_ID = m.Person_ID AND b.Interval = m.Interval)),
        ends AS (              -- the death or out-migration that stops each interval, if any
            SELECT c.Person_ID, c.Interval,
                   arg_max(c.Row_ID, (c.T, c.Event_ID, c.Name_Rank, c.Observation_Action_ID,
                                      c.Row_ID)) AS Row_ID
            FROM cuts c
            JOIN A_Observed_Intervals iv ON iv.Person_ID = c.Person_ID
             AND iv.Interval = c.Interval
            WHERE c.T = iv.Stop
              AND ((iv.Stop_Type = 'death' AND c.Kind_ID = 3)
                   OR (iv.Stop_Type = 'out-migration' AND c.Kind_ID = 5))
            GROUP BY c.Person_ID, c.Interval),
        ordered AS (
            SELECT c.Person_ID, c.Interval, c.T, c.Label, o.Other_Person_ID,
                   ROW_NUMBER() OVER (PARTITION BY c.Person_ID, c.Interval
                                      ORDER BY c.T, c.Event_ID, c.Name_Rank,
                                               c.Observation_Action_ID, c.Row_ID) AS N
            FROM cuts c
            LEFT JOIN tmp_Other_Persons o ON o.Row_ID = c.Row_ID
            WHERE NOT EXISTS (SELECT 1 FROM ends e WHERE e.Row_ID = c.Row_ID
                               AND e.Person_ID = c.Person_ID AND e.Interval = c.Interval)),
        labelled AS (
            SELECT iv.Person_ID, iv.Interval, iv.Start, iv.Stop,
                   CASE iv.Start_Type WHEN 'birth' THEN k.Born
                                      WHEN 'in-migration' THEN k.In_Migration
                                      ELSE iv.Start_Type END AS Start_Label,
                   CASE iv.Stop_Type WHEN 'death' THEN k.Death
                                     WHEN 'out-migration' THEN k.Out_Migration
                                     ELSE iv.Stop_Type END AS Stop_Label,
                   o.Other_Person_ID AS Stop_Other
            FROM A_Observed_Intervals iv
            CROSS JOIN concept k
            LEFT JOIN ends e ON e.Person_ID = iv.Person_ID AND e.Interval = iv.Interval
            LEFT JOIN tmp_Other_Persons o ON o.Row_ID = e.Row_ID),
        pieces AS (            -- one row per cut, ending there, and one to the interval's stop
            SELECT l.Person_ID, l.Interval, c.N,
                   COALESCE(LAG(c.T) OVER w, l.Start) AS Start,
                   COALESCE(LAG(c.Label) OVER w, l.Start_Label) AS Start_Event,
                   c.T AS Stop, c.Label AS Stop_Event, c.Other_Person_ID
            FROM ordered c
            JOIN labelled l ON l.Person_ID = c.Person_ID AND l.Interval = c.Interval
            WINDOW w AS (PARTITION BY c.Person_ID, c.Interval ORDER BY c.N)
            UNION ALL
            SELECT l.Person_ID, l.Interval, COALESCE(MAX(c.N), 0) + 1,
                   COALESCE(arg_max(c.T, c.N), l.Start),
                   COALESCE(arg_max(c.Label, c.N), l.Start_Label),
                   l.Stop, l.Stop_Label, l.Stop_Other
            FROM labelled l
            LEFT JOIN ordered c ON c.Person_ID = l.Person_ID AND c.Interval = l.Interval
            GROUP BY l.Person_ID, l.Interval, l.Start, l.Start_Label, l.Stop, l.Stop_Label,
                     l.Stop_Other),
        mothers AS (           -- 4.3's Mother_ID, from interval 1, for every interval
            SELECT Person_ID, Mother_ID FROM A_Observed_Intervals WHERE Interval = 1)
        SELECT x.Person_ID, p.Person_Key, p.Person_Sex AS Sex, p.DOB, m.Mother_ID, x.Interval,
               ROW_NUMBER() OVER (PARTITION BY x.Person_ID ORDER BY x.Interval, x.N)
                   AS Episode,
               x.Start, x.Start_Event, x.Stop, x.Stop_Event, x.Other_Person_ID,
               date_diff('second', p.DOB, x.Start) / 31557600.0 AS Age_Start,
               date_diff('second', p.DOB, x.Stop) / 31557600.0 AS Age_Stop,
               date_diff('second', x.Start, x.Stop) / 31557600.0 AS Years
        FROM pieces x
        JOIN tmp_Persons p ON p.Person_ID = x.Person_ID
        LEFT JOIN mothers m ON m.Person_ID = x.Person_ID
        ORDER BY x.Person_ID, x.Interval, x.N"""),

    # §2.7 [Q7]: observed person-years by period, sex and age group
    ("table", "tmp_Time_Sex_Age_Person_Years", person_years_sql(
        "SELECT Person_Sex, DOB, DOD, Start, Stop FROM tmp_Person_Intervals")),
    # §2.9: the grid
    ("view", "Select_Time_Sex_Age", """
        SELECT t.ID AS Time_Interval_ID, t.Time_Interval, t.Start_Date, t.Stop_Date, s.Sex,
               g.ID AS Age_Group_ID, g.Age_Group
        FROM AD_Time_Intervals t, Select_Sexes s, AD_Age_Groups g"""),
    # §4.5, §4.6 [Q1, Q5, Q6, Q10, Q21]: the person influences with a kind that count, and when:
    # an in-migration at its first observation; any other within an observed interval, ends
    # included, at its own time, apart from mother-to-child infections (Sam, 2026-12-04)
    ("table", "tmp_Person_Events_Observed", """
        WITH observed AS (
            SELECT DISTINCT f.Row_ID, f.Event_Timestamp AS T
            FROM tmp_Influences f
            JOIN tmp_Person_Intervals i ON i.Person_ID = f.State_ID
             AND f.Event_Timestamp BETWEEN i.Start AND i.Stop
            WHERE f.Kind_ID IS NOT NULL AND f.Role IS DISTINCT FROM 4 /* In-migration */
              AND NOT EXISTS (SELECT 1 FROM tmp_Mother_To_Child v WHERE v.Row_ID = f.Row_ID)
            UNION ALL
            SELECT Row_ID, Observed_Timestamp FROM tmp_In_Migrations)
        SELECT k.State_ID AS Person_ID, k.Person_Sex, k.DOB, k.Event_ID, o.T, k.Kind_ID,
               k.Kind, k.Cause, k.VA
        FROM observed o JOIN Select_Person_Event_Kinds k ON k.Row_ID = o.Row_ID
        WHERE k.Kind_ID IS NOT NULL"""),
    # §4.5: births to each parent (concept 2, Birth) and deaths (concept 3)
    ("view", "Select_Time_Age_Births", cell_counts_sql(
        "SELECT Person_Sex, DOB, T FROM tmp_Person_Events_Observed WHERE Kind_ID = 2")),
    ("view", "Select_Time_Age_Deaths", cell_counts_sql(
        "SELECT Person_Sex, DOB, T FROM tmp_Person_Events_Observed WHERE Kind_ID = 3")),
    ("table", "A_Time_Sex_Age_Rates", f"""
        SELECT c.Time_Interval, c.Sex, c.Age_Group,
               COALESCE(b.Events, 0) AS Births_Observed,
               COALESCE(d.Events, 0) AS Deaths_Observed,
               COALESCE(py.Person_Years, 0) AS Person_Years_Observed,
               {_per_1000("COALESCE(b.Events, 0)", "py.Person_Years")} AS Fx_per_1000,
               {_per_1000("COALESCE(d.Events, 0)", "py.Person_Years")} AS Mx_per_1000
        FROM Select_Time_Sex_Age c
        LEFT JOIN Select_Time_Age_Births b ON b.Time_Interval_ID = c.Time_Interval_ID
             AND b.Sex = c.Sex AND b.Age_Group_ID = c.Age_Group_ID
        LEFT JOIN Select_Time_Age_Deaths d ON d.Time_Interval_ID = c.Time_Interval_ID
             AND d.Sex = c.Sex AND d.Age_Group_ID = c.Age_Group_ID
        LEFT JOIN tmp_Time_Sex_Age_Person_Years py ON py.Time_Interval_ID = c.Time_Interval_ID
             AND py.Sex = c.Sex AND py.Age_Group_ID = c.Age_Group_ID
        ORDER BY c.Start_Date, c.Time_Interval_ID, c.Sex, c.Age_Group_ID"""),

    # §4.6 [Q15, Q22]: every kind, with zeros: each concept in the event rates, and the kinds
    # of the deaths of persons in P (observed or not): "Death: <cause>" per cause; if any has a
    # verbal autopsy, "Death (VA): <cause>" per VA cause and "Death (VA): no VA"
    ("table", "tmp_Event_Kinds", """
        WITH deaths AS (SELECT Cause, VA FROM Select_Person_Event_Kinds WHERE Kind_ID = 3),
        va AS (SELECT EXISTS (SELECT 1 FROM deaths WHERE VA IS NOT NULL) AS Recorded)
        SELECT Analysis_Concept_Name AS Kind FROM Analysis_Concepts WHERE In_Event_Rates = 1
        UNION
        SELECT 'Death: ' || Cause FROM deaths WHERE Cause IS NOT NULL
        UNION
        SELECT 'Death (VA): ' || COALESCE(d.VA, 'no VA') FROM deaths d, va WHERE va.Recorded
        UNION
        SELECT 'Death (VA): no VA' FROM va WHERE va.Recorded"""),
    ("table", "tmp_Time_Sex_Age_Event_Counts", cell_counts_sql("""
        SELECT Person_Sex, DOB, T, Kind FROM tmp_Person_Events_Observed
        UNION ALL
        SELECT Person_Sex, DOB, T, 'Death: ' || Cause FROM tmp_Person_Events_Observed
        WHERE Kind_ID = 3 AND Cause IS NOT NULL
        UNION ALL
        SELECT Person_Sex, DOB, T, 'Death (VA): ' || COALESCE(VA, 'no VA')
        FROM tmp_Person_Events_Observed
        WHERE Kind_ID = 3
          AND EXISTS (SELECT 1 FROM tmp_Event_Kinds WHERE Kind = 'Death (VA): no VA')""",
        by="Kind")),
    ("table", "A_Time_Sex_Age_Event_Rates", f"""
        SELECT c.Time_Interval, c.Sex, c.Age_Group, k.Kind AS Event_Kind,
               COALESCE(n.Events, 0) AS Events,
               COALESCE(py.Person_Years, 0) AS Person_Years,
               {_per_1000("COALESCE(n.Events, 0)", "py.Person_Years")} AS Rate_per_1000
        FROM Select_Time_Sex_Age c CROSS JOIN tmp_Event_Kinds k
        LEFT JOIN tmp_Time_Sex_Age_Event_Counts n ON n.Time_Interval_ID = c.Time_Interval_ID
             AND n.Age_Group_ID = c.Age_Group_ID AND n.Sex = c.Sex AND n.Kind = k.Kind
        LEFT JOIN tmp_Time_Sex_Age_Person_Years py ON py.Time_Interval_ID = c.Time_Interval_ID
             AND py.Age_Group_ID = c.Age_Group_ID AND py.Sex = c.Sex
        ORDER BY c.Start_Date, c.Time_Interval_ID, k.Kind, c.Sex, c.Age_Group_ID"""),

    # §4.7 [Q21]: the HIV tests that count (within an observed interval, ends included)
    ("table", "tmp_HIV_Tests", """
        SELECT k.State_ID AS Person_ID, k.Person_Sex, k.DOB, k.DOD, k.Event_ID,
               k.Event_Timestamp AS Test_Timestamp, k.Result
        FROM Select_Person_Event_Kinds k
        WHERE k.Role = 12 /* HIV test */
          AND EXISTS (SELECT 1 FROM tmp_Person_Intervals i WHERE i.Person_ID = k.State_ID
                      AND k.Event_Timestamp BETWEEN i.Start AND i.Stop)"""),
    # each person's date of infection: the earliest infection, observed or not; From_Mother
    # if an infection at that instant is mother-to-child
    ("table", "tmp_HIV_Infections", """
        WITH f AS (
            SELECT k.State_ID, k.Person_Sex, k.DOB, k.DOD, k.Event_Timestamp,
                   v.Row_ID IS NOT NULL AS From_Mother,
                   MIN(k.Event_Timestamp) OVER (PARTITION BY k.State_ID) AS DOI
            FROM Select_Person_Event_Kinds k
            LEFT JOIN tmp_Mother_To_Child v ON v.Row_ID = k.Row_ID
            WHERE k.Role = 11 /* HIV infection */)
        SELECT State_ID AS Person_ID, Person_Sex, DOB, DOD, DOI,
               BOOL_OR(From_Mother AND Event_Timestamp = DOI) AS From_Mother
        FROM f GROUP BY State_ID, Person_Sex, DOB, DOD, DOI"""),
    # [Q2]: whether the database knows its people's HIV status: it records an infection, or
    # says that it holds every one (the attribute "HIV infections", 17, with the text "all
    # recorded": a complete history, where no infection means none; Sam, 2026-12-08)
    ("table", "tmp_HIV_Recorded", """
        SELECT EXISTS (SELECT 1 FROM tmp_HIV_Infections)
            OR EXISTS (SELECT 1 FROM Event_Texts x
                       WHERE x.Attribute_Type_ID = 17 /* HIV infections */
                         AND x.Event_Text = 'all recorded') AS Recorded"""),
    # HIV-positive observed person-years: [max(Start, DOI), Stop) for each interval
    ("table", "tmp_HIV_Positive_Person_Years", person_years_sql("""
        SELECT i.Person_Sex, i.DOB, i.DOD, GREATEST(i.Start, h.DOI) AS Start, i.Stop
        FROM tmp_Person_Intervals i JOIN tmp_HIV_Infections h ON h.Person_ID = i.Person_ID
        WHERE h.DOI < i.Stop""")),
    ("table", "tmp_HIV_Test_Counts", cell_counts_sql(
        "SELECT Person_Sex, DOB, Test_Timestamp AS T, Result FROM tmp_HIV_Tests",
        counts="""COUNT(*) AS Offered,
           COUNT(*) FILTER (WHERE e.Result = 'refused') AS Refused,
           COUNT(*) FILTER (WHERE e.Result IN ('positive', 'negative')) AS Tested,
           COUNT(*) FILTER (WHERE e.Result = 'positive') AS Positive""")),
    ("table", "A_HIV_Prevalence", """
        SELECT c.Time_Interval, c.Sex, c.Age_Group,
               COALESCE(n.Offered, 0) AS Tests_Offered, COALESCE(n.Refused, 0) AS Refused,
               COALESCE(n.Tested, 0) AS Tested, COALESCE(n.Positive, 0) AS Positive,
               n.Positive / NULLIF(n.Tested, 0) AS Prevalence_Tested,
               COALESCE(py.Person_Years, 0) AS Person_Years,
               COALESCE(pp.Person_Years, 0) AS Positive_Person_Years,
               CASE WHEN (SELECT Recorded FROM tmp_HIV_Recorded)
                    THEN COALESCE(pp.Person_Years, 0) / NULLIF(py.Person_Years, 0) END
                   AS Prevalence_Person_Time
        FROM Select_Time_Sex_Age c
        LEFT JOIN tmp_HIV_Test_Counts n ON n.Time_Interval_ID = c.Time_Interval_ID
             AND n.Age_Group_ID = c.Age_Group_ID AND n.Sex = c.Sex
        LEFT JOIN tmp_Time_Sex_Age_Person_Years py ON py.Time_Interval_ID = c.Time_Interval_ID
             AND py.Age_Group_ID = c.Age_Group_ID AND py.Sex = c.Sex
        LEFT JOIN tmp_HIV_Positive_Person_Years pp ON pp.Time_Interval_ID = c.Time_Interval_ID
             AND pp.Age_Group_ID = c.Age_Group_ID AND pp.Sex = c.Sex
        ORDER BY c.Start_Date, c.Time_Interval_ID, c.Sex, c.Age_Group_ID"""),

    # §4.8 [Q3, Q4, Q19, Q20]: serosurvey spells. Each person's positive and negative tests by
    # time (a positive first at one instant, then by event) up to the first positive; each
    # negative followed by another test starts a spell, to it, or to the midpoint (to the
    # second below) if it is positive: a seroconversion
    ("table", "tmp_HIV_Test_Spells", """
        WITH valid AS (
            SELECT *,
                   LEAD(Test_Timestamp) OVER w AS Next_Timestamp,
                   LEAD(Result) OVER w AS Next_Result,
                   COUNT(*) FILTER (WHERE Result = 'positive') OVER (
                       w ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS Positives_Before
            FROM tmp_HIV_Tests WHERE Result IN ('positive', 'negative')
            WINDOW w AS (PARTITION BY Person_ID
                         ORDER BY Test_Timestamp, Result <> 'positive', Event_ID))
        SELECT Person_ID, Person_Sex, DOB, DOD, Test_Timestamp AS Start,
               CASE WHEN Next_Result = 'positive'
                    THEN Test_Timestamp + to_seconds(
                             date_diff('second', Test_Timestamp, Next_Timestamp) // 2)
                    ELSE Next_Timestamp END AS Stop,
               Next_Result = 'positive' AS Seroconversion
        FROM valid
        WHERE Result = 'negative' AND Next_Timestamp IS NOT NULL AND Positives_Before = 0"""),
    # [Q2]: the time at risk of a recorded infection, if the database knows its people's HIV
    # status (tmp_HIV_Recorded): each interval from its start to the infection (none if
    # infected at or before the start)
    ("table", "tmp_HIV_Negative_Spells", """
        SELECT i.Person_ID, i.Person_Sex, i.DOB, i.DOD, i.Start,
               LEAST(i.Stop, COALESCE(h.DOI, i.Stop)) AS Stop
        FROM tmp_Person_Intervals i LEFT JOIN tmp_HIV_Infections h ON h.Person_ID = i.Person_ID
        WHERE (h.DOI IS NULL OR h.DOI > i.Start)
          AND (SELECT Recorded FROM tmp_HIV_Recorded)"""),
    # [Q3]: serosurvey spells only while observed, to death (person_years_sql)
    ("table", "tmp_HIV_Incidence_Exposure", "SELECT 'serosurvey' AS Source, * FROM ("
        + person_years_sql("""
        SELECT s.Person_Sex, s.DOB, s.DOD, GREATEST(s.Start, i.Start) AS Start,
               LEAST(s.Stop, i.Stop) AS Stop
        FROM tmp_HIV_Test_Spells s JOIN tmp_Person_Intervals i ON i.Person_ID = s.Person_ID
         AND i.Start < s.Stop AND i.Stop > s.Start""")
        + ") UNION ALL SELECT 'infections' AS Source, * FROM ("
        + person_years_sql("SELECT Person_Sex, DOB, DOD, Start, Stop FROM tmp_HIV_Negative_Spells")
        + ")"),
    # [Q2]: new infections: recorded ones during observation, apart from mother-to-child ones
    # (reported apart; Sam, 2026-12-04); seroconversions at their midpoints
    ("table", "tmp_HIV_Incidence_Events", cell_counts_sql("""
        WITH observed AS (
            SELECT h.* FROM tmp_HIV_Infections h
            WHERE EXISTS (SELECT 1 FROM tmp_Person_Intervals i WHERE i.Person_ID = h.Person_ID
                          AND h.DOI BETWEEN i.Start AND i.Stop))
        SELECT Person_Sex, DOB, DOI AS T,
               CASE WHEN From_Mother THEN 'mother-to-child' ELSE 'infections' END AS Source
        FROM observed
        UNION ALL
        SELECT Person_Sex, DOB, Stop, 'serosurvey' FROM tmp_HIV_Test_Spells
        WHERE Seroconversion""", by="Source")),
    # [Q22]: every source, with zeros
    ("table", "A_HIV_Incidence", f"""
        WITH sources AS (
            SELECT * FROM (VALUES ('infections'), ('mother-to-child'), ('serosurvey')) s(Source))
        SELECT c.Time_Interval, c.Sex, c.Age_Group, s.Source,
               COALESCE(n.Events, 0) AS New_Infections,
               COALESCE(x.Person_Years, 0) AS Person_Years_At_Risk,
               {_per_1000("COALESCE(n.Events, 0)", "x.Person_Years")} AS Incidence_per_1000
        FROM Select_Time_Sex_Age c CROSS JOIN sources s
        LEFT JOIN tmp_HIV_Incidence_Exposure x ON x.Source = s.Source
             AND x.Time_Interval_ID = c.Time_Interval_ID AND x.Age_Group_ID = c.Age_Group_ID
             AND x.Sex = c.Sex
        LEFT JOIN tmp_HIV_Incidence_Events n ON n.Source = s.Source
             AND n.Time_Interval_ID = c.Time_Interval_ID AND n.Age_Group_ID = c.Age_Group_ID
             AND n.Sex = c.Sex
        ORDER BY s.Source, c.Start_Date, c.Time_Interval_ID, c.Sex, c.Age_Group_ID"""),

    # §4.10-4.13 (docs/design/spehr-graph.md): the graph extracts. §4.10: the relations, each
    # pair of counterpart influences in one event: the person's (in P) and every other state's
    ("table", "A_Relations", """
        SELECT a.Event_ID, a.Event_Timestamp, a.State_ID AS Person_ID, a.Influence_Type_ID,
               b.State_ID AS Other_Person_ID, b.Influence_Type_ID AS Other_Influence_Type_ID
        FROM tmp_Influences a
        JOIN tmp_Persons p ON p.Person_ID = a.State_ID
        JOIN Influence_Types t ON t.Influence_Type_ID = a.Influence_Type_ID
        JOIN tmp_Influences b ON b.Event_ID = a.Event_ID
         AND b.Influence_Type_ID = t.Counterpart_Influence_Type_ID AND b.State_ID <> a.State_ID
        ORDER BY a.State_ID, a.Event_Timestamp, a.Event_ID, a.Influence_Type_ID, b.State_ID,
                 b.Influence_Type_ID"""),
    # §4.11: parents (a relation whose other influence is in the concept "Born" makes the
    # person a parent of the other person), and each person's ancestors to 3 generations, one
    # row per line of descent: the sexes along the path, F, M or ? each
    ("table", "tmp_Parents", """
        SELECT DISTINCT r.Other_Person_ID AS Child_ID, r.Person_ID AS Parent_ID
        FROM A_Relations r
        JOIN Analysis_Influence_Types a ON a.Influence_Type_ID = r.Other_Influence_Type_ID
        WHERE a.Analysis_Concept_ID = 1 /* Born */"""),
    ("table", "A_Kin", f"""
        WITH RECURSIVE letters AS (
            SELECT Person_ID, CASE Person_Sex WHEN 'Female' THEN 'F' WHEN 'Male' THEN 'M'
                                              ELSE '?' END AS Letter
            FROM tmp_Persons),
        kin(Person_ID, Ancestor_ID, Generation, Line) AS (
            SELECT p.Person_ID, q.Parent_ID, 1, COALESCE(l.Letter, '?')
            FROM tmp_Persons p JOIN tmp_Parents q ON q.Child_ID = p.Person_ID
            LEFT JOIN letters l ON l.Person_ID = q.Parent_ID
            UNION ALL
            SELECT k.Person_ID, q.Parent_ID, k.Generation + 1, k.Line || COALESCE(l.Letter, '?')
            FROM kin k JOIN tmp_Parents q ON q.Child_ID = k.Ancestor_ID
            LEFT JOIN letters l ON l.Person_ID = q.Parent_ID
            WHERE k.Generation < {GENERATIONS})
        SELECT Person_ID, Ancestor_ID, CAST(Generation AS BIGINT) AS Generation, Line
        FROM kin ORDER BY Person_ID, Generation, Line, Ancestor_ID"""),
    # §4.12: partners: the members in P of each union state, paired both ways. A union that
    # stopped before the record began (its Stop earlier than the earliest Initiate event) is
    # left out: the complete history holds marriages that ended before the record
    ("table", "A_Partners", """
        WITH rec AS (
            SELECT MIN(Event_Timestamp) AS T0 FROM tmp_Events
            WHERE Event_Type_ID = 1 /* Initiate */),
        m AS (
            SELECT DISTINCT m.Collection_State_ID AS Union_ID, m.Member_State_ID AS Person_ID,
                   m.Membership_Type_ID
            FROM Memberships m
            JOIN States s ON s.State_ID = m.Collection_State_ID
             AND s.State_Type_ID = 4 /* Union */
            JOIN tmp_Persons p ON p.Person_ID = m.Member_State_ID
            LEFT JOIN Select_State_Starts_Stops ss ON ss.State_ID = m.Collection_State_ID
            CROSS JOIN rec
            WHERE ss.Stop_Timestamp IS NULL OR rec.T0 IS NULL OR ss.Stop_Timestamp >= rec.T0)
        SELECT DISTINCT a.Union_ID, a.Person_ID, a.Membership_Type_ID, b.Person_ID AS Partner_ID,
               b.Membership_Type_ID AS Partner_Membership_Type_ID
        FROM m a JOIN m b ON b.Union_ID = a.Union_ID AND b.Person_ID <> a.Person_ID
        ORDER BY a.Person_ID, a.Union_ID, b.Person_ID, a.Membership_Type_ID,
                 b.Membership_Type_ID"""),
    # §4.13: partner networks, the connected components of the partner pairs, each named by its
    # smallest Person_ID. A label starts at each person with no smaller partner and passes to
    # a partner only while it is smaller than every person on the way; a network's smallest
    # person starts and reaches everyone in it. A view: computed only when queried
    ("view", "A_Partner_Networks", """
        WITH RECURSIVE pairs AS (SELECT DISTINCT Person_ID AS a, Partner_ID AS b FROM A_Partners),
        reach(Person_ID, Label) AS (
            SELECT a, a FROM pairs GROUP BY a HAVING MIN(b) > a
            UNION
            SELECT p.b, r.Label FROM reach r JOIN pairs p ON p.a = r.Person_ID
            WHERE p.b > r.Label),
        nets AS (SELECT Person_ID, MIN(Label) AS Network_ID FROM reach GROUP BY Person_ID)
        SELECT Person_ID, Network_ID,
               COUNT(*) OVER (PARTITION BY Network_ID) AS Network_Size
        FROM nets ORDER BY Person_ID"""),

    # §4.14-4.16 (docs/design/structure.md): who is counted on each period's first instant S:
    # a person in P with a DOB, alive (no DOD, or DOD > S), in an observed interval with
    # Start <= S < Stop (half-open: no one twice where intervals meet, no one in a lone instant)
    ("table", "tmp_Counted", """
        SELECT t.ID AS Time_Interval_ID, t.Start_Date AS S, p.Person_ID, p.Person_Sex, p.DOB,
               p.DOD
        FROM AD_Time_Intervals t
        JOIN tmp_Person_Intervals i ON i.Start <= t.Start_Date AND t.Start_Date < i.Stop
        JOIN tmp_Persons p ON p.Person_ID = i.Person_ID
        WHERE p.DOB IS NOT NULL AND (p.DOD IS NULL OR p.DOD > t.Start_Date)"""),
    # and the household each lives in then: of their residences (memberships of a household
    # state) current at S (begun by S, or with no start, and not stopped; and, if observed,
    # within an observed interval, Start <= S < Stop: the observed database's residences have no
    # starts or stops, the truth's no observation), the latest begun (its start, else its
    # observed interval's), then the smallest
    ("table", "tmp_Counted_Households", """
        WITH res AS (
            -- as numbers: an empty Memberships read from a file has text columns (the SPEHR 2.0
            -- example's)
            SELECT DISTINCT CAST(m.Member_State_ID AS BIGINT) AS Person_ID,
                   CAST(m.Membership_State_ID AS BIGINT) AS Residence_ID,
                   CAST(m.Collection_State_ID AS BIGINT) AS Household_ID
            FROM Memberships m
            JOIN States h ON h.State_ID = m.Collection_State_ID
             AND h.State_Type_ID = 3 /* Household */
            JOIN tmp_Persons p ON p.Person_ID = m.Member_State_ID),
        seen AS (SELECT DISTINCT State_ID FROM A_State_Coalesced_Observed_Intervals),
        cur AS (
            SELECT c.Time_Interval_ID, c.Person_ID, r.Household_ID,
                   ROW_NUMBER() OVER (PARTITION BY c.Time_Interval_ID, c.Person_ID
                                      ORDER BY COALESCE(ss.Start_Timestamp, o.Start)
                                               DESC NULLS LAST, r.Residence_ID) AS k
            FROM tmp_Counted c
            JOIN res r ON r.Person_ID = c.Person_ID
            LEFT JOIN Select_State_Starts_Stops ss ON ss.State_ID = r.Residence_ID
            LEFT JOIN A_State_Coalesced_Observed_Intervals o ON o.State_ID = r.Residence_ID
             AND o.Start <= c.S AND c.S < o.Stop
            WHERE (ss.Start_Timestamp IS NULL OR ss.Start_Timestamp <= c.S)
              AND (ss.Stop_Timestamp IS NULL OR ss.Stop_Timestamp > c.S)
              AND (o.State_ID IS NOT NULL
                   OR r.Residence_ID NOT IN (SELECT State_ID FROM seen)))
        SELECT c.*, cur.Household_ID
        FROM tmp_Counted c LEFT JOIN cur ON cur.Time_Interval_ID = c.Time_Interval_ID
         AND cur.Person_ID = c.Person_ID AND cur.k = 1"""),
    # §4.14: the counted, by sex and age group, every cell
    ("table", "A_Time_Sex_Age_Population", f"""
        WITH n AS ({cell_counts_sql(
            "SELECT Person_Sex, DOB, S AS T, Time_Interval_ID FROM tmp_Counted",
            counts="COUNT(*) AS Persons", period="Time_Interval_ID")})
        SELECT c.Time_Interval, c.Sex, c.Age_Group, COALESCE(n.Persons, 0) AS Persons
        FROM Select_Time_Sex_Age c
        LEFT JOIN n ON n.Time_Interval_ID = c.Time_Interval_ID AND n.Sex = c.Sex
             AND n.Age_Group_ID = c.Age_Group_ID
        ORDER BY c.Start_Date, c.Time_Interval_ID, c.Sex, c.Age_Group_ID"""),
    # §4.15: households by size
    ("table", "A_Time_Household_Sizes", """
        WITH sizes AS (
            SELECT Time_Interval_ID, Household_ID, COUNT(*) AS Size
            FROM tmp_Counted_Households WHERE Household_ID IS NOT NULL
            GROUP BY Time_Interval_ID, Household_ID)
        SELECT t.Time_Interval, s.Size AS Household_Size, COUNT(*) AS Households,
               s.Size * COUNT(*) AS Persons
        FROM sizes s JOIN AD_Time_Intervals t ON t.ID = s.Time_Interval_ID
        GROUP BY t.Start_Date, t.ID, t.Time_Interval, s.Size
        ORDER BY t.Start_Date, t.ID, s.Size"""),
    # §4.16: the counted, by age group, by their mother (§4.8): here (counted in the same
    # household), dead (DOD <= S; for a mother not in P, the earliest influence of the concept
    # "Mother's death" on the person), unknown (neither), else elsewhere
    ("table", "A_Time_Age_Mothers", f"""
        WITH lost AS (
            SELECT State_ID, MIN(Event_Timestamp) AS Died FROM tmp_Influences
            WHERE Role = 13 /* Mother's death */ GROUP BY State_ID),
        m AS (
            SELECT c.Time_Interval_ID, c.Person_Sex, c.DOB, c.S,
                   CASE WHEN mp.Person_ID IS NULL AND l.State_ID IS NULL THEN 3
                        WHEN mp.Person_ID IS NULL AND l.Died <= c.S THEN 2
                        WHEN mp.Person_ID IS NULL THEN 1
                        WHEN mp.DOD <= c.S THEN 2
                        WHEN mh.Household_ID = c.Household_ID THEN 0
                        ELSE 1 END AS Mother
            FROM tmp_Counted_Households c
            LEFT JOIN tmp_Mothers mo ON mo.Person_ID = c.Person_ID
            LEFT JOIN tmp_Persons mp ON mp.Person_ID = mo.Mother_ID
            LEFT JOIN lost l ON l.State_ID = c.Person_ID
            LEFT JOIN tmp_Counted_Households mh ON mh.Time_Interval_ID = c.Time_Interval_ID
             AND mh.Person_ID = mo.Mother_ID),
        n AS ({cell_counts_sql(
            "SELECT Person_Sex, DOB, S AS T, Time_Interval_ID, Mother FROM m", by="Mother",
            counts="COUNT(*) AS N", period="Time_Interval_ID")}),
        a AS (
            SELECT Time_Interval_ID, Age_Group_ID, SUM(N) AS Persons,
                   SUM(N) FILTER (WHERE Mother = 0) AS Here,
                   SUM(N) FILTER (WHERE Mother = 1) AS Elsewhere,
                   SUM(N) FILTER (WHERE Mother = 2) AS Dead,
                   SUM(N) FILTER (WHERE Mother = 3) AS Unknown
            FROM n GROUP BY Time_Interval_ID, Age_Group_ID)
        SELECT t.Time_Interval, g.Age_Group,
               CAST(COALESCE(a.Persons, 0) AS BIGINT) AS Persons,
               CAST(COALESCE(a.Here, 0) AS BIGINT) AS Mother_Here,
               CAST(COALESCE(a.Elsewhere, 0) AS BIGINT) AS Mother_Elsewhere,
               CAST(COALESCE(a.Dead, 0) AS BIGINT) AS Mother_Dead,
               CAST(COALESCE(a.Unknown, 0) AS BIGINT) AS Mother_Unknown
        FROM AD_Time_Intervals t CROSS JOIN AD_Age_Groups g
        LEFT JOIN a ON a.Time_Interval_ID = t.ID AND a.Age_Group_ID = g.ID
        ORDER BY t.Start_Date, t.ID, g.ID"""),

    # §4.18: marital status on each period's first instant S: each counted person's marriages
    # (unions in which they are a wife or a husband, membership types 2 and 3), current at S as
    # residences are (§4.15: the life covers S; if observed, an observed interval does);
    # married to 2+ or to 1 now; formerly (a marriage begun by S); else never
    ("table", "A_Time_Sex_Age_Marital_Status", f"""
        WITH marriages AS (
            SELECT DISTINCT CAST(m.Member_State_ID AS BIGINT) AS Person_ID,
                   CAST(m.Collection_State_ID AS BIGINT) AS Union_ID
            FROM Memberships m
            JOIN States u ON u.State_ID = CAST(m.Collection_State_ID AS BIGINT)
             AND u.State_Type_ID = 4 /* Union */
            WHERE CAST(m.Membership_Type_ID AS BIGINT) IN (2, 3) /* wife, husband */),
        seen AS (SELECT DISTINCT State_ID FROM A_State_Coalesced_Observed_Intervals),
        m AS (
            SELECT c.Time_Interval_ID, c.Person_ID,
                   COUNT(*) FILTER (
                       WHERE (ss.Start_Timestamp IS NULL OR ss.Start_Timestamp <= c.S)
                         AND (ss.Stop_Timestamp IS NULL OR ss.Stop_Timestamp > c.S)
                         AND (o.State_ID IS NOT NULL
                              OR mm.Union_ID NOT IN (SELECT State_ID FROM seen))) AS Now,
                   COUNT(*) FILTER (
                       WHERE ss.Start_Timestamp IS NULL OR ss.Start_Timestamp <= c.S) AS Ever
            FROM tmp_Counted c
            JOIN marriages mm ON mm.Person_ID = c.Person_ID
            LEFT JOIN Select_State_Starts_Stops ss ON ss.State_ID = mm.Union_ID
            LEFT JOIN A_State_Coalesced_Observed_Intervals o ON o.State_ID = mm.Union_ID
             AND o.Start <= c.S AND c.S < o.Stop
            GROUP BY c.Time_Interval_ID, c.Person_ID),
        st AS (
            SELECT c.Person_Sex, c.DOB, c.S AS T, c.Time_Interval_ID,
                   CASE WHEN m.Now >= 2 THEN 'married, 2+ spouses'
                        WHEN m.Now = 1 THEN 'married, 1 spouse'
                        WHEN m.Ever > 0 THEN 'formerly married'
                        ELSE 'never married' END AS Status
            FROM tmp_Counted c LEFT JOIN m ON m.Time_Interval_ID = c.Time_Interval_ID
             AND m.Person_ID = c.Person_ID),
        n AS ({cell_counts_sql("SELECT * FROM st", by="Status", counts="COUNT(*) AS Persons",
                               period="Time_Interval_ID")}),
        statuses AS (
            SELECT * FROM (VALUES ('formerly married'), ('married, 1 spouse'),
                                  ('married, 2+ spouses'), ('never married')) s(Status))
        SELECT c.Time_Interval, c.Sex, c.Age_Group, s.Status, COALESCE(n.Persons, 0) AS Persons
        FROM Select_Time_Sex_Age c CROSS JOIN statuses s
        LEFT JOIN n ON n.Time_Interval_ID = c.Time_Interval_ID AND n.Sex = c.Sex
             AND n.Age_Group_ID = c.Age_Group_ID AND n.Status = s.Status
        ORDER BY s.Status, c.Start_Date, c.Time_Interval_ID, c.Sex, c.Age_Group_ID"""),

    # §4.17: the source of each infection: mother (§4.8); outside (no one transmitted it);
    # spouse or affair partner (the event influences a union of which the person and the
    # transmitter are partners, §4.12: the person's membership type in the smallest such union,
    # wife or husband 2 or 3, affair partner 4); else other
    ("table", "tmp_Infection_Sources", """
        WITH inf AS (
            SELECT Row_ID, Event_ID, State_ID AS Person_ID, Person_Sex, DOB,
                   Event_Timestamp AS T
            FROM Select_Person_Event_Kinds WHERE Role = 11 /* HIV infection */),
        unions AS (
            SELECT DISTINCT Event_ID, State_ID AS Union_ID FROM tmp_Influences
            WHERE State_Type_ID = 4 /* Union */),
        kinds AS (
            SELECT i.Row_ID, arg_min(p.Membership_Type_ID, p.Union_ID) AS Membership_Type_ID
            FROM inf i
            JOIN tmp_Other_Persons o ON o.Row_ID = i.Row_ID
            JOIN unions u ON u.Event_ID = i.Event_ID
            JOIN A_Partners p ON p.Union_ID = u.Union_ID AND p.Person_ID = i.Person_ID
             AND p.Partner_ID = o.Other_Person_ID
            GROUP BY i.Row_ID)
        SELECT i.*, CASE WHEN v.Row_ID IS NOT NULL THEN 'mother'
                         WHEN o.Row_ID IS NULL THEN 'outside'
                         WHEN k.Membership_Type_ID = 4 THEN 'affair partner'
                         WHEN k.Membership_Type_ID IN (2, 3) THEN 'spouse'
                         ELSE 'other' END AS Source
        FROM inf i
        LEFT JOIN tmp_Mother_To_Child v ON v.Row_ID = i.Row_ID
        LEFT JOIN tmp_Other_Persons o ON o.Row_ID = i.Row_ID
        LEFT JOIN kinds k ON k.Row_ID = i.Row_ID"""),
    # each infection observed (within an observed interval, ends included, as events, §2.8),
    # at its time; every source, every cell
    ("table", "A_Time_Sex_Age_Infection_Sources", f"""
        WITH observed AS (
            SELECT s.* FROM tmp_Infection_Sources s
            WHERE EXISTS (SELECT 1 FROM tmp_Person_Intervals i WHERE i.Person_ID = s.Person_ID
                          AND s.T BETWEEN i.Start AND i.Stop)),
        n AS ({cell_counts_sql("SELECT Person_Sex, DOB, T, Source FROM observed", by="Source",
                               counts="COUNT(*) AS Infections")}),
        sources AS (
            SELECT * FROM (VALUES ('affair partner'), ('mother'), ('other'), ('outside'),
                                  ('spouse')) s(Source))
        SELECT c.Time_Interval, c.Sex, c.Age_Group, s.Source,
               COALESCE(n.Infections, 0) AS Infections
        FROM Select_Time_Sex_Age c CROSS JOIN sources s
        LEFT JOIN n ON n.Time_Interval_ID = c.Time_Interval_ID AND n.Sex = c.Sex
             AND n.Age_Group_ID = c.Age_Group_ID AND n.Source = s.Source
        ORDER BY s.Source, c.Start_Date, c.Time_Interval_ID, c.Sex, c.Age_Group_ID"""),

    # the person influences in time order, with the person's name
    ("view", "Select_Person_Event_History", """
        SELECT s.State_ID, p.Person_Name, s.Event_ID, s.Event, s.Influence_Name,
               s.Observation_Action, s.Event_Timestamp
        FROM Select_Event_Influence_State s
        LEFT JOIN Select_Person_Names p ON p.State_ID = s.State_ID
        WHERE s.State_Type_ID = 2 /* Person */
        ORDER BY s.State_ID, s.Event_Timestamp, s.Event_ID"""),
]

# Checks of the database against its metadata (docs/design/spehr-metadata.md, F): every row of
# these views is a breach; the Rust builders check the same and more (crates/spehr check.rs).
CHECKS = {
    "Check_Influences": """
        SELECT i.Influence_Type_ID, i.Event_ID, i.State_ID,
               CASE WHEN it.Influence_Type_ID IS NULL THEN 'unknown influence type'
                    WHEN e.Event_ID IS NULL THEN 'missing event'
                    WHEN s.State_ID IS NULL THEN 'missing state'
                    WHEN e.Event_Type_ID <> it.Event_Type_ID THEN 'event of another type'
                    ELSE 'state of another type' END AS Problem
        FROM Influences i
        LEFT JOIN Influence_Types it ON it.Influence_Type_ID = i.Influence_Type_ID
        LEFT JOIN Events e ON e.Event_ID = i.Event_ID
        LEFT JOIN States s ON s.State_ID = i.State_ID
        WHERE it.Influence_Type_ID IS NULL OR e.Event_ID IS NULL OR s.State_ID IS NULL
           OR e.Event_Type_ID <> it.Event_Type_ID OR s.State_Type_ID <> it.State_Type_ID""",
    "Check_State_Lives": """
        WITH a AS (
            SELECT i.State_ID, it.Influence_Action_ID AS Action, e.Event_Timestamp AS T
            FROM Influences i
            JOIN Influence_Types it ON it.Influence_Type_ID = i.Influence_Type_ID
            JOIN Events e ON e.Event_ID = i.Event_ID
            WHERE it.Influence_Action_ID IN (1, 3) /* Start, Stop */),
        g AS (
            SELECT State_ID, COUNT(*) FILTER (WHERE Action = 1) AS Starts,
                   COUNT(*) FILTER (WHERE Action = 3) AS Stops,
                   MIN(T) FILTER (WHERE Action = 1) AS Start,
                   MAX(T) FILTER (WHERE Action = 3) AS Stop
            FROM a GROUP BY State_ID)
        SELECT * FROM g WHERE Starts > 1 OR Stops > 1 OR Stop < Start""",
    # an influence During a state falls within its life; one that may follow its end (a
    # posthumous father) has the action Refers to (6)
    "Check_During": """
        WITH life AS (
            SELECT i.State_ID,
                   MIN(e.Event_Timestamp) FILTER (WHERE it.Influence_Action_ID = 1) AS Start,
                   MAX(e.Event_Timestamp) FILTER (WHERE it.Influence_Action_ID = 3) AS Stop
            FROM Influences i
            JOIN Influence_Types it ON it.Influence_Type_ID = i.Influence_Type_ID
            JOIN Events e ON e.Event_ID = i.Event_ID
            GROUP BY i.State_ID)
        SELECT i.Influence_Type_ID, i.Event_ID, i.State_ID,
               CASE WHEN e.Event_Timestamp < l.Start THEN 'before its life'
                    ELSE 'after its life' END AS Problem
        FROM Influences i
        JOIN Influence_Types it ON it.Influence_Type_ID = i.Influence_Type_ID
        JOIN Events e ON e.Event_ID = i.Event_ID
        JOIN life l ON l.State_ID = i.State_ID
        WHERE it.Influence_Action_ID = 2 /* During */
          AND (e.Event_Timestamp < l.Start OR e.Event_Timestamp > l.Stop)""",
}

# the tables the analyses return (spehr.analyse), in this order
RESULTS = ["AD_Time_Intervals", "AD_Age_Groups", "A_State_Coalesced_Observed_Intervals",
           "A_Person_Name_Sex_Observed_Intervals", "A_Observed_Intervals",
           "A_Observed_Event_Histories", "A_Observed_Episodes", "A_Time_Sex_Age_Rates",
           "A_Time_Sex_Age_Event_Rates",
           "A_HIV_Prevalence", "A_HIV_Incidence", "A_Dropped_Influences",
           "A_Relations", "A_Kin", "A_Partners", "A_Partner_Networks",
           "A_Time_Sex_Age_Population", "A_Time_Household_Sizes", "A_Time_Age_Mothers",
           "A_Time_Sex_Age_Infection_Sources", "A_Time_Sex_Age_Marital_Status"]


def run_chain(con):
    """Create the views and (re)build every tmp_ and A_ table in a SPEHR database that has
    AD_Time_Intervals and AD_Age_Groups and the current metadata (an older database:
    spehr.upgrade first)."""
    have = {r[0] for r in con.execute("SELECT table_name FROM information_schema.tables")
            .fetchall()}
    if not {"Analysis_Concepts", "Analysis_Influence_Types", "Metadata_Version"} <= have:
        raise ValueError("an older SPEHR database (no Metadata_Version): run spehr.upgrade(con) "
                         "first")
    con.execute(MACROS)
    for name, sql in CHECKS.items():
        con.execute(f'CREATE OR REPLACE VIEW "{name}" AS {sql}')
    for kind, name, sql in CHAIN:
        con.execute(f'CREATE OR REPLACE {kind.upper()} "{name}" AS {sql}')


def fetch(con, table):
    """A table as (columns, rows)."""
    cur = con.execute(f'SELECT * FROM "{table}"')
    cols = [d[0] for d in cur.description]
    return cols, cur.fetchall()
