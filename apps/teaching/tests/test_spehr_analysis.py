"""The SPEHR analyses in Rust (`spehr::analysis`, the reference, through `spehs_spehr.analyse`)
against the SQL (`spehs.study.analyse`, run by DuckDB): the rule (CLAUDE.md, "SPEHR") that every
analytical extract is kept in both, equal by test.

Phase 1 of the audit wrote the Rust from docs/spec/spehr-analysis.md alone and showed the two
equal; phase 2 applied Sam's decisions on the specification's questions Q1-Q24 to both
(docs/decisions.md). Every output table is compared row by row, in order:

- integers, text, booleans and timestamps exactly; missing must match missing (dtypes too);
- floats within 1e-12 relative (person-years are whole seconds summed exactly and divided once,
  so they agree to the last bit; the tolerance covers the rates' arithmetic).

On databases from `spehs_rust.simulate` (v0.1 and v0.3, years, burn-in, scale, seed prevalence,
migration on and off), observed under several fieldwork settings (serosurvey and verbal autopsy
on and off) from several start dates, with the tab's period and age options; on parameter rows
of other shapes (fractional ages, other units, overlapping periods and gaps); and on small
hand-made databases, one for each decided question, named after it (`edge_cases`).

`KNOWN` lists discrepancies that are understood; it is empty, and the tests fail on any
discrepancy. `python tests/test_spehr_analysis.py [--quick]` runs the whole matrix and prints
every discrepancy compactly (table, column, cells, largest difference, an example row) with
timings."""

import sys
import time
from dataclasses import dataclass

import numpy as np
import pytest

from popsims import spehs_hdss as RH
from popsims import spehs_rust as SR
from popsims import spehs_spehr as RS
from popsims.rust import spehs_rs
from spehs import hdss, spehr, study

# ----------------------------------------------------------------------------- comparison

# the columns that identify a row in an example
KEYS = {"AD_Time_Intervals": ["ID"], "AD_Age_Groups": ["ID"],
        "A_State_Coalesced_Observed_Intervals": ["State_ID", "Start"],
        "A_Person_Name_Sex_Observed_Intervals": ["Person_ID", "Start"],
        "A_Observed_Intervals": ["Person_ID", "Interval"],
        "A_Observed_Event_Histories": ["Person_ID", "Interval", "Seq", "Event_ID"],
        "A_Observed_Episodes": ["Person_ID", "Episode"],
        "A_Time_Sex_Age_Rates": ["Time_Interval", "Sex", "Age_Group"],
        "A_Time_Sex_Age_Event_Rates": ["Time_Interval", "Event_Kind", "Sex", "Age_Group"],
        "A_HIV_Prevalence": ["Time_Interval", "Sex", "Age_Group"],
        "A_HIV_Incidence": ["Source", "Time_Interval", "Sex", "Age_Group"],
        "A_Dropped_Influences": ["Event_ID", "State_ID", "Influence_Type_ID"],
        "A_Relations": ["Person_ID", "Event_ID", "Other_Person_ID"],
        "A_Kin": ["Person_ID", "Generation", "Line", "Ancestor_ID"],
        "A_Partners": ["Person_ID", "Union_ID", "Partner_ID"],
        "A_Partner_Networks": ["Person_ID"],
        "A_Time_Sex_Age_Population": ["Time_Interval", "Sex", "Age_Group"],
        "A_Time_Household_Sizes": ["Time_Interval", "Household_Size"],
        "A_Time_Age_Mothers": ["Time_Interval", "Age_Group"],
        "A_Time_Sex_Age_Infection_Sources": ["Source", "Time_Interval", "Sex", "Age_Group"],
        "A_Time_Sex_Age_Marital_Status": ["Status", "Time_Interval", "Sex", "Age_Group"]}


@dataclass
class Discrepancy:
    table: str
    column: str          # a column, or "(columns)", "(rows)", "(table)"
    cells: int = 0
    largest: float = 0.0  # the largest absolute difference (floats and timestamps, in s)
    example: str = ""
    dtype: str = ""

    def __str__(self):
        s = f"{self.table}.{self.column}"
        if self.dtype:
            s += f" dtype {self.dtype}"
        if self.cells:
            s += f": {self.cells} cells"
        if self.largest:
            s += f", largest {self.largest:.3g}"
        return s + (f"; e.g. {self.example}" if self.example else "")


def _show(x):
    if isinstance(x, (np.datetime64,)):
        return str(x)[:26]
    if isinstance(x, (float, np.floating)):
        return f"{x:.12g}"
    return repr(x.item() if isinstance(x, np.generic) else x)


def _row(tab, k, cols):
    return ", ".join(f"{c}={_show(tab[c][k])}" for c in cols)


def _differ(a, b):
    """Which cells of a column differ (Rust `a`, SQL `b`), and the largest difference."""
    if b.dtype.kind == "M" or a.dtype.kind == "M":
        x = np.asarray(a, "datetime64[us]").view("i8")
        y = np.asarray(b, "datetime64[us]").view("i8")
        nat = np.iinfo(np.int64).min
        d = x != y
        both = d & (x != nat) & (y != nat)
        return d, float(np.abs(x[both] - y[both]).max() / 1e6) if both.any() else 0.0
    if b.dtype.kind == "f" or a.dtype.kind == "f":
        x = np.asarray(a, float)
        y = np.asarray(b, float)
        diff = np.abs(x - y)
        tol = 1e-12 * np.maximum(np.abs(x), np.abs(y))
        d = ~((np.isnan(x) & np.isnan(y)) | (diff <= tol))
        real = d & ~np.isnan(diff)
        return d, float(diff[real].max()) if real.any() else 0.0
    if a.dtype == object or b.dtype == object:
        d = np.fromiter(((x is None) != (y is None) or (x is not None and x != y)
                         for x, y in zip(a, b)), bool, count=len(b))
        return d, 0.0
    return np.asarray(a != b), 0.0


def compare(rust, sql):
    """Every discrepancy between the Rust's tables and the SQL's."""
    out = []
    for t, s in sql.items():
        r = rust.get(t)
        if r is None:
            out.append(Discrepancy(t, "(table)", example="missing in the Rust"))
            continue
        if list(r) != list(s):
            out.append(Discrepancy(t, "(columns)", example=f"Rust {list(r)}, SQL {list(s)}"))
            continue
        nr, ns = len(next(iter(r.values()))), len(next(iter(s.values())))
        if nr != ns:
            out.append(Discrepancy(t, "(rows)", abs(nr - ns), example=f"Rust {nr}, SQL {ns}"))
        for c in s:
            a, b = r[c], s[c]
            dt = "" if a.dtype == b.dtype else f"Rust {a.dtype}, SQL {b.dtype}"
            if nr != ns:
                if dt:
                    out.append(Discrepancy(t, c, dtype=dt))
                continue
            d, big = _differ(a, b)
            if d.any() or dt:
                ex = ""
                if d.any():
                    k = int(np.argmax(d))
                    keys = [x for x in KEYS.get(t, []) if x != c]
                    ex = (f"[{_row(s, k, keys)}] Rust {_show(a[k])}, SQL {_show(b[k])}"
                          if keys else f"row {k}: Rust {_show(a[k])}, SQL {_show(b[k])}")
                out.append(Discrepancy(t, c, int(d.sum()), big, ex, dt))
    return out


# ----------------------------------------------------------------------------- databases

MIG = (5, *spehs_rs.demog.migration_rates(20, 16, 23, 0.3, 1.0, 5))
MIG_HIGH = (5, *spehs_rs.demog.migration_rates(20, 16, 23, 0.6, 1.2, 5))

RUNS = {
    "v0.3": dict(model="v0.3", years=15, seed=1),
    "v0.3-burnin-migration": dict(model="v0.3", years=15, burnin=3, seed=2, migration=MIG),
    "v0.1-scale2-seeded": dict(model="v0.1", years=15, scale=2, seed=3, seed_prevalence=0.1),
    "v0.3-seeded-migration": dict(model="v0.3", years=10, seed=4, seed_prevalence=0.2,
                                  migration=MIG_HIGH),
    "v0.1-1year": dict(model="v0.1", years=1, seed=5),
    "v0.3-6years-noincidence": dict(model="v0.3", years=6, seed=6, migration=MIG,
                                    random_incidence=False),
}

# (keyword arguments of spehs_hdss.observe, start date)
FIELDWORK = {
    "default": (dict(), "2025-01-01"),
    "sero-off": (dict(rounds_per_year=1, round_months=12.0, found=(0.6, 0.8),
                      sero=hdss.Serosurvey(enabled=False),
                      va=hdss.VerbalAutopsy(completion=0.5, sensitivity=0.6, specificity=0.7)),
                 "1999-12-31"),
    "va-off": (dict(rounds_per_year=4, round_months=2.0, found=(0.98, 0.5),
                    sero=hdss.Serosurvey(every=1, offset=0, min_age=0.0, max_age=100.0,
                                         consent=0.7, sensitivity=0.95, specificity=0.98),
                    va=hdss.VerbalAutopsy(enabled=False)),
               "2000-02-29T06:30"),
    "both-off": (dict(rounds_per_year=2, round_months=7.0, found=(0.3, 0.5),
                      sero=hdss.Serosurvey(enabled=False), va=hdss.VerbalAutopsy(enabled=False)),
                 "1970-01-01"),
    "pre-1970": (dict(rounds_per_year=3, round_months=1.0,
                      sero=hdss.Serosurvey(every=1, min_age=10.0, max_age=60.0, consent=0.9,
                                           sensitivity=0.9, specificity=0.95)),
                 "1960-07-01T12:00"),
}

OPTIONS = [(p, a) for p in (0, 1, 5) for a in ("standard", "five", "single")]

_cache = {}


def run(name):
    if name not in _cache:
        pop = SR.simulate(**RUNS[name])
        _cache[name] = (pop, RS.record(pop))
    return _cache[name]


def databases(run_name, fw_name):
    """The truth and observed databases of a run under a fieldwork setting."""
    key = (run_name, fw_name)
    if key not in _cache:
        pop, rec = run(run_name)
        kw, start = FIELDWORK[fw_name]
        ob = RH.observe(pop, seed=11, rec=rec, **kw)
        _cache[key] = {"truth": RS.build_truth(pop, start, rec=rec)[0],
                       "observed": RS.build_observed(pop, ob, start, rec=rec)[0]}
    return _cache[key]


# ----------------------------------------------------------------------------- known findings

# Discrepancies that are understood: (case, table, column) -> the cause. Phase 1 listed the
# SQL's rounding of half ages to even [Q14], an undefined order of ties in Seq [Q19] and
# duplicated attribute rows [Q16]; Sam's decisions resolved all three, so it is empty.
KNOWN = {}


def unexplained(found, case=""):
    return [d for d in found if (case, d.table, d.column) not in KNOWN]


def check(rust, sql, label, case=""):
    bad = unexplained(compare(rust, sql), case)
    assert not bad, f"{label}:\n" + "\n".join(f"  {d}" for d in bad)


# ----------------------------------------------------------------------------- tests

# one options pair per (run, fieldwork), rotating, so every pair is covered across the matrix
PAIRS = [(r, f, OPTIONS[(i * len(FIELDWORK) + j) % len(OPTIONS)])
         for i, r in enumerate(RUNS) for j, f in enumerate(FIELDWORK)
         if not (r == "v0.1-scale2-seeded" and f not in ("default", "va-off"))]


@pytest.mark.parametrize("run_name,fw_name,opt", PAIRS)
def test_rust_matches_sql(run_name, fw_name, opt):
    periods, ages = opt
    for db, tabs in databases(run_name, fw_name).items():
        check(RS.analyse(tabs, periods, ages), study.analyse(tabs, periods, ages),
              f"{run_name}/{fw_name}/{db} periods={periods} ages={ages}")


@pytest.mark.parametrize("opt", OPTIONS)
def test_every_option(opt):
    periods, ages = opt
    for db, tabs in databases("v0.3-burnin-migration", "default").items():
        check(RS.analyse(tabs, periods, ages), study.analyse(tabs, periods, ages),
              f"{db} periods={periods} ages={ages}")


def _ad(tabs, kind):
    """Parameter rows of other shapes (the SQL's form: (time rows, age rows))."""
    times, ages = study.ad(tabs, 1, "standard")
    day = np.timedelta64(1, "D").astype(object)
    if kind == "fractional-ages":  # fractional ages, kept [Q14]
        ages = [(1, "0-0.4", 0.0, "Year", 0.4, "Year"), (2, "0.4-1.6", 0.4, "Year", 1.6, "Year"),
                (3, "1.6-14.7", 1.6, "Year", 14.7, "Year"),
                (4, "14.7-49.4", 14.7, "Year", 49.4, "Year"),
                (5, "49.4+", 49.4, "Year", 200.0, "Year")]
    elif kind == "half-ages":     # halves, kept (phase 1: the SQL rounded them to even)
        ages = [(1, "0-0.5", 0.0, "Year", 0.5, "Year"), (2, "0.5-1.5", 0.5, "Year", 1.5, "Year"),
                (3, "1.5-14.5", 1.5, "Year", 14.5, "Year"),
                (4, "14.5-49.5", 14.5, "Year", 49.5, "Year"),
                (5, "49.5+", 49.5, "Year", 200.0, "Year")]
    elif kind == "units":         # years, months, weeks and days in any case [Q14]
        ages = [(1, "a", 0.0, "YEAR", 15.0, "years"), (2, "b", 15.0, "Years", 300.5, "Month"),
                (3, "c", 300.5, "months", 2610.0, "WEEK"), (4, "d", 2610.0, "weeks", 18262.5,
                                                            "day"),
                (5, "e", 18262.5, "Days", 200.0, "YeAr")]
    elif kind == "bad-unit":      # anything else is an error [Q14]
        ages = [(1, "a", 0.0, "Year", 15.0, "fortnight")]
    elif kind in ("overlaps", "tied-periods"):
        # overlapping periods and age groups, a gap, unsorted IDs, an empty group; periods
        # that start together are ordered by ID [Q19]
        t0, t1 = times[0][2], times[-1][3]
        mid = times[len(times) // 2][2]
        t0b = t0 + day if kind == "overlaps" else t0
        times = [(3, "late", mid, t1), (1, "all", t0, t1), (2, "early", t0b, mid),
                 (4, "gap", times[1][2], times[1][3])]
        ages = [(2, "15-49", 15.0, "Year", 50.0, "Year"), (1, "0-200", 0.0, "Year", 200.0, "Year"),
                (3, "40-60", 40.0, "Year", 60.0, "Year"), (4, "empty", 30.0, "Year", 20.0, "Year")]
    return times, ages


AD_KINDS = ["fractional-ages", "half-ages", "units", "overlaps", "tied-periods"]


@pytest.mark.parametrize("kind", AD_KINDS)
def test_other_parameter_rows(kind):
    for db, tabs in databases("v0.3-seeded-migration", "va-off").items():
        ad = _ad(tabs, kind)
        check(RS.analyse(tabs, ad=ad), spehr.analyse(tabs, ad), f"{db} {kind}", kind)


def test_unknown_units_are_errors():
    """[Q14] An age unit other than year, month, week or day is an error in both."""
    tabs = databases("v0.1-1year", "default")["truth"]
    ad = _ad(tabs, "bad-unit")
    with pytest.raises(ValueError, match="unknown age unit"):
        RS.analyse(tabs, ad=ad)
    with pytest.raises(Exception, match="unknown age unit"):
        spehr.analyse(tabs, ad)


# ----------------------------------------------------------------------------- hand-made

def _meta():
    pop, rec = run("v0.1-1year")
    t = RS.build_truth(pop, "2025-01-01", rec=rec)[0]
    return {k: t[k] for k in spehr.META_TABLES}


def tiny(states, events, influences, numbers=(), texts=(), etexts=(), members=()):
    """A hand-made database: states (id, type); events (id, type, observed by, timestamp or
    None); influences (type, event, state, observation action); numbers and texts (state, state
    type, attribute, value[, recorded by], recorded by event 1 if not given); memberships
    (collection, member, membership type[, membership state: the collection if not given]),
    recorded by event 1; event texts
    (event, event type, attribute, text)."""
    d = dict(_meta())
    i64 = lambda rows, k: np.array([r[k] for r in rows], np.int64)  # noqa: E731
    d["States"] = dict(State_ID=i64(states, 0), State_Type_ID=i64(states, 1))
    d["Events"] = dict(Event_ID=i64(events, 0), Event_Type_ID=i64(events, 1),
                       Observation_Event_ID=i64(events, 2),
                       Event_Timestamp=np.array([np.datetime64(e[3] or "NaT", "s")
                                                 for e in events], "datetime64[s]"))
    d["Influences"] = dict(Influence_Type_ID=i64(influences, 0), Event_ID=i64(influences, 1),
                           State_ID=i64(influences, 2), Observation_Event_ID=i64(influences, 1),
                           Observation_Action_ID=i64(influences, 3))
    d["Memberships"] = dict(
        Collection_State_ID=i64(members, 0),
        Membership_State_ID=np.array([r[3] if len(r) > 3 else r[0] for r in members], np.int64),
        Member_State_ID=i64(members, 1), Membership_Percent=np.full(len(members), 100.0),
        Membership_Type_ID=i64(members, 2), Observation_Event_ID=np.ones(len(members), np.int64))

    def attrs(rows, value, kind):
        return {"State_ID" if value.startswith("State") else "Event_ID": i64(rows, 0),
                "State_Type_ID" if value.startswith("State") else "Event_Type_ID": i64(rows, 1),
                "Attribute_Type_ID": i64(rows, 2),
                "Observation_Event_ID": np.array([r[4] if len(r) > 4 else 1 for r in rows],
                                                 np.int64),
                value: np.array([r[3] for r in rows], kind)}
    d["State_Numbers"] = attrs(numbers, "State_Number", np.int64)
    d["State_Texts"] = attrs(texts, "State_Text", object)
    d["Event_Numbers"] = attrs((), "Event_Number", np.int64)
    d["Event_Texts"] = attrs(etexts, "Event_Text", object)
    return d


# codes (the metadata files): event types, influence types, observation actions, attributes
INIT, OBS, BIRTH, DEATH, MOVE, TEST, INFECT, WED, END = 1, 2, 3, 4, 5, 13, 12, 6, 14
I_ENROL, I_OBS, I_BORN, I_DIES, I_IN, I_OUT, I_END = 2, 5, 7, 9, 10, 11, 79
I_MOTHER, I_FATHER = 70, 71                      # one influence type per role
I_WIFE, I_HUSBAND, I_WED_MOVES = 72, 73, 33
I_INFECTED, I_TRANSMITTED, I_TESTED = 62, 63, 66
# a residence: started by a birth, stopped by a death, observed at a visit
I_RES_BORN, I_RES_DIES, I_RES_SEEN = 20, 25, 16
I_INF_UNION = 64                                 # "HIV infection, happens in, union"
I_UNION_DIES = 22                                # "Death, stops, union"
# a union's life, and what its events do to the partners
SEP, AFFAIR_BEGINS, AFFAIR_ENDS = 7, 8, 9        # event types
I_WED_STARTS, I_SEP_STOPS, I_SEP_WIFE, I_SEP_HUSBAND, I_WIDOWS = 34, 43, 74, 75, 21
I_LOSES_MOTHER = 80                              # "Death, takes the mother of, person"
I_AFFAIR_STARTS, I_AFFAIR_STOPS = 49, 51
START, STOPSTART, STOP, NONE = 1, 2, 3, 4
NAME, SEX, KEY, CAUSE, VA, RESULT = 1, 2, 6, 13, 14, 15


def person(pid, sex=0, name=None, key=None):
    """Name, sex and key rows of a person."""
    nums = [(pid, 2, SEX, sex)] + ([(pid, 2, KEY, key)] if key is not None else [])
    return nums, [(pid, 2, NAME, name or f"P{pid}")]


def _people(*specs):
    """Name, sex and key rows of persons (id, sex)."""
    nums, txt = [], []
    for p, s in specs:
        n, t = person(p, s, key=100 + p)
        nums += n
        txt += t
    return nums, txt


# every case: the study starts on 2025-01-01 (Initiate, event 1) and the record ends on
# 2027-01-01 at 06:00 (End of record, event 2); persons 2-5 are born in 1990, 1992 and 1980
BASE_EVENTS = [(1, INIT, 1, "2025-01-01"), (2, END, 2, "2027-01-01T06:00"),
               (3, BIRTH, 3, "1990-02-28"), (4, BIRTH, 4, "1992-02-29T12:00"),
               (5, BIRTH, 5, "1980-06-01")]
BASE_BIRTHS = [(I_BORN, 3, 2, NONE), (I_BORN, 4, 3, NONE), (I_BORN, 5, 4, NONE),
               (I_BORN, 5, 5, NONE)]
STATES = [(1, 1)] + [(p, 2) for p in range(2, 12)]
NUMS, TXT = _people((2, 0), (3, 1), (4, 0), (5, 1))


def _observed(*persons):
    """Each person enrolled at the start and observed to the end of the record."""
    return [x for p in persons for x in ((I_ENROL, 1, p, START), (I_END, 2, p, STOP))]


def edge_cases():
    """Small databases, one for each decided question (named after it), and the edge cases of
    the specification's section 6."""
    cases = {}

    # Q1, Q23: in-migrations counted at the first observation after them. Person 2 moves in on
    # 2025-03-01 and is first seen on 2025-06-01; leaves (Stop) on 2025-09-01 and moves in
    # again at that instant, seen again on 2025-12-01 [Q23: the move at the boundary belongs to
    # the next interval]. Person 3 moves in after his last observation (never observed).
    # Person 4 moves in at the start of observation (as in the truth database).
    e = BASE_EVENTS + [(6, MOVE, 6, "2025-03-01"), (7, OBS, 7, "2025-06-01"),
                       (8, OBS, 8, "2025-09-01"), (9, MOVE, 9, "2025-09-01"),
                       (10, OBS, 10, "2025-12-01"), (11, MOVE, 11, "2026-06-01"),
                       (12, MOVE, 12, "2025-04-01")]
    cases["q01-q23-in-migration"] = tiny(STATES, e, BASE_BIRTHS + [
        (I_IN, 6, 2, NONE), (I_OBS, 7, 2, START), (I_OBS, 8, 2, STOP), (I_IN, 9, 2, NONE),
        (I_OBS, 10, 2, START), (I_END, 2, 2, STOP),
        (I_ENROL, 1, 3, START), (I_OBS, 7, 3, STOP), (I_IN, 11, 3, NONE),
        (I_IN, 12, 4, START), (I_END, 2, 4, STOP)], NUMS, TXT)

    # Q2: mother-to-child infections (an infection the person's mother transmitted; Sam,
    # 2026-12-04) apart from incidence and from the event rates. Person 6 is born observed and
    # infected at birth by her mother (2); person 7 is infected by her mother two months after
    # birth (mother-to-child, at risk until then); person 8 is infected at birth by no one
    # recorded (an infection); person 3 at the instant his observation starts (an infection);
    # person 4 while observed, by person 5, not her mother (an infection); person 5 in a gap in
    # observation (not counted, and not at risk after it). See test_mother_to_child_by_source.
    e = BASE_EVENTS + [(6, BIRTH, 6, "2025-05-05"), (7, INFECT, 7, "2025-05-05"),
                       (8, OBS, 8, "2025-03-01"), (9, INFECT, 9, "2025-03-01"),
                       (10, INFECT, 10, "2025-07-01"), (11, OBS, 11, "2025-04-01"),
                       (12, INFECT, 12, "2025-06-01"), (13, OBS, 13, "2025-09-01"),
                       (14, BIRTH, 14, "2025-08-01"), (15, INFECT, 15, "2025-10-01"),
                       (16, BIRTH, 16, "2026-02-01"), (17, INFECT, 17, "2026-02-01")]
    n2, t2 = _people((6, 0), (7, 0), (8, 1))
    cases["q02-mother-to-child"] = tiny(STATES, e, BASE_BIRTHS + _observed(2, 4) + [
        (I_MOTHER, 6, 2, NONE), (I_BORN, 6, 6, START), (I_END, 2, 6, STOP),
        (I_INFECTED, 7, 6, NONE), (I_TRANSMITTED, 7, 2, NONE),
        (I_MOTHER, 14, 2, NONE), (I_BORN, 14, 7, START), (I_END, 2, 7, STOP),
        (I_INFECTED, 15, 7, NONE), (I_TRANSMITTED, 15, 2, NONE),
        (I_MOTHER, 16, 2, NONE), (I_BORN, 16, 8, START), (I_END, 2, 8, STOP),
        (I_INFECTED, 17, 8, NONE),
        (I_OBS, 8, 3, START), (I_END, 2, 3, STOP), (I_INFECTED, 9, 3, NONE),
        (I_INFECTED, 10, 4, NONE), (I_TRANSMITTED, 10, 5, NONE),
        (I_ENROL, 1, 5, START), (I_OBS, 11, 5, STOP), (I_INFECTED, 12, 5, NONE),
        (I_OBS, 13, 5, START), (I_END, 2, 5, STOP)], NUMS + n2, TXT + t2)

    # Q3, Q4, Q19, Q20, Q21: the serosurvey. Person 2: negative, away for a while, negative,
    # positive one second later (the midpoint floored to the second), negative again (ignored
    # after the first positive). Person 3: negative, then dies before his next, positive, test
    # (at risk to his death). Person 4: a test before observation (not counted), then a
    # negative and a negative and a positive at one instant (the positive first). Person 5:
    # negative, positive, negative, positive (one seroconversion).
    e = BASE_EVENTS + [
        (6, TEST, 6, "2025-02-01"), (7, OBS, 7, "2025-04-01"), (8, OBS, 8, "2025-08-01"),
        (9, TEST, 9, "2025-10-01"), (10, TEST, 10, "2025-10-01T00:00:01"),
        (11, TEST, 11, "2026-02-01"),
        (12, TEST, 12, "2025-03-01"), (13, DEATH, 13, "2025-11-11"), (14, TEST, 14, "2025-11-11"),
        (15, TEST, 15, "2024-06-01"), (16, TEST, 16, "2025-05-01"), (17, TEST, 17, "2025-09-01"),
        (18, TEST, 18, "2025-09-01"),
        (19, TEST, 19, "2025-02-02"), (20, TEST, 20, "2025-06-02"), (21, TEST, 21, "2025-10-02"),
        (22, TEST, 22, "2026-02-02")]
    infl = BASE_BIRTHS + _observed(4, 5) + [
        (I_ENROL, 1, 2, START), (I_OBS, 7, 2, STOP), (I_OBS, 8, 2, START), (I_END, 2, 2, STOP),
        (I_ENROL, 1, 3, START), (I_DIES, 13, 3, STOP)] + [
        (I_TESTED, k, p, NONE) for k, p in ((6, 2), (9, 2), (10, 2), (11, 2), (12, 3), (14, 3),
                                            (15, 4), (16, 4), (17, 4), (18, 4), (19, 5), (20, 5),
                                            (21, 5), (22, 5))]
    res = [(k, TEST, RESULT, r) for k, r in (
        (6, "negative"), (9, "negative"), (10, "positive"), (11, "negative"), (12, "negative"),
        (14, "positive"), (15, "negative"), (16, "negative"), (17, "negative"), (18, "positive"),
        (19, "negative"), (20, "positive"), (21, "negative"), (22, "positive"))]
    cases["q03-q04-q19-q20-q21-serosurvey"] = tiny(STATES, e, infl, NUMS, TXT, res)

    # Q5, Q6: one definition each of a birth and a death. A baby observed from birth to a
    # mother whose observation ends then; a baby first seen later (its birth still counts for
    # its observed mother); the father's births in men's rows; a posthumous father (not
    # observed: not counted); a birth on a period boundary; a death exactly at a period
    # boundary; a death recorded outside observation (No change: not counted); a mother with no
    # DOB (counted, not placed)
    e = BASE_EVENTS + [(6, BIRTH, 6, "2026-01-01"), (7, BIRTH, 7, "2025-05-05"),
                       (8, OBS, 8, "2025-07-01"), (9, DEATH, 9, "2025-03-03"),
                       (10, DEATH, 10, "2026-01-01"), (11, BIRTH, 11, "2025-08-08"),
                       (12, OBS, 12, "2025-08-08"), (13, DEATH, 13, "2026-05-05")]
    n3, t3 = _people((6, 1), (7, 0), (8, 1), (9, 0))
    infl = BASE_BIRTHS + [
        (I_ENROL, 1, 2, START), (I_MOTHER, 6, 2, STOP), (I_FATHER, 6, 3, NONE),
        (I_BORN, 6, 6, START), (I_END, 2, 6, STOP),                        # observed from birth
        (I_MOTHER, 7, 4, NONE), (I_FATHER, 7, 5, NONE), (I_ENROL, 1, 4, START),
        (I_END, 2, 4, STOP),
        (I_BORN, 7, 7, NONE), (I_OBS, 8, 7, START), (I_END, 2, 7, STOP),   # first seen later
        (I_ENROL, 1, 5, START), (I_DIES, 9, 5, STOP),                      # father dies first
        (I_ENROL, 1, 3, START), (I_OBS, 12, 3, STOP), (I_DIES, 13, 3, NONE),
        (I_FATHER, 11, 3, NONE), (I_BORN, 11, 8, START), (I_END, 2, 8, STOP),
        (I_ENROL, 1, 9, START), (I_DIES, 10, 9, STOP)]                     # no DOB
    cases["q05-q06-births-deaths"] = tiny(STATES, e, infl, NUMS + n3, TXT + t3,
                                          [(10, DEATH, CAUSE, "AIDS")])

    # Q7, Q8: one person-year rule. Person 2's observation runs past her death (time ends at
    # death); person 3 dies at a period boundary; cells with no person-time have missing rates
    e = BASE_EVENTS + [(6, DEATH, 6, "2025-10-10T10:10:10"), (7, OBS, 7, "2026-03-01"),
                       (8, DEATH, 8, "2026-01-01")]
    cases["q07-q08-person-years"] = tiny(STATES, e, BASE_BIRTHS + _observed(4, 5) + [
        (I_ENROL, 1, 2, START), (I_DIES, 6, 2, NONE), (I_OBS, 7, 2, STOP),
        (I_ENROL, 1, 3, START), (I_DIES, 8, 3, STOP)], NUMS, TXT)

    # Q10, Q11, Q24: observation read in order (time, event, action). Person 2: Start, Start,
    # Stop (a zero-length interval, then one); person 3: a lone observation, with a test then
    # (counted); person 4: a Stop-Start after a Stop opens an interval (Starts_Interval);
    # person 5: leaves and returns at one instant, two events (two intervals); person 6: born
    # and dying at one instant, two events (a zero-length interval: the death counts; the
    # birth falls in a gap in its mother's observation); person 7: a Start and a Stop of one
    # event (a visit that saw her once: [t, t])
    e = BASE_EVENTS + [(6, OBS, 6, "2025-06-01"), (7, OBS, 7, "2025-09-01"),
                       (8, OBS, 8, "2026-01-01"), (9, TEST, 9, "2025-06-01"),
                       (10, BIRTH, 10, "2025-07-07"), (11, DEATH, 11, "2025-07-07"),
                       (12, MOVE, 12, "2025-09-01"), (13, MOVE, 13, "2025-09-01")]
    n4, t4 = _people((6, 1), (7, 0))
    cases["q10-q11-q24-observation"] = tiny(STATES, e, BASE_BIRTHS + [
        (I_ENROL, 1, 2, START), (I_OBS, 6, 2, START), (I_END, 2, 2, STOP),
        (I_OBS, 6, 3, START), (I_TESTED, 9, 3, NONE),
        (I_ENROL, 1, 4, START), (I_OBS, 6, 4, STOP), (I_OBS, 7, 4, STOPSTART),
        (I_END, 2, 4, STOP),
        (I_ENROL, 1, 5, START), (I_OUT, 12, 5, STOP), (I_IN, 13, 5, START),
        (I_OBS, 8, 5, STOP),
        (I_MOTHER, 10, 4, NONE), (I_BORN, 10, 6, START), (I_DIES, 11, 6, STOP),
        (I_BORN, 3, 7, NONE), (I_OBS, 8, 7, STOP), (I_OBS, 8, 7, START)],
        NUMS + n4, TXT + t4, [(9, TEST, RESULT, "negative")])

    # Q12, Q13: default periods from an Initiate later in the day and the year, to a record
    # end one second later than a whole year
    e = [(1, INIT, 1, "2025-07-01T09:30"), (2, END, 2, "2027-07-01T09:30:01"),
         (3, BIRTH, 3, "1990-02-28")]
    cases["q12-q13-periods"] = tiny([(1, 1), (2, 2)], e, [
        (I_BORN, 3, 2, NONE), (I_ENROL, 1, 2, START), (I_END, 2, 2, STOP)], *person(2, 0, key=1))

    # Q15, Q22: a VA text only on a wedding (no VA kinds); every kind listed, with zeros
    e = BASE_EVENTS + [(6, WED, 6, "2025-04-01")]
    cases["q15-q22-kinds"] = tiny(STATES, e, BASE_BIRTHS + _observed(2, 3) + [
        (I_WIFE, 6, 2, NONE), (I_HUSBAND, 6, 3, NONE)], NUMS, TXT, [(6, WED, VA, "AIDS")])

    # Q16: several values of an attribute: the latest by observation. Person 2 has two names
    # and two sexes recorded by events 6 and 7 (the later wins), person 3 two keys recorded by
    # one event (the greater wins), person 4 a name recorded by an event that is not there
    e = BASE_EVENTS + [(6, OBS, 6, "2025-03-01"), (7, OBS, 7, "2025-02-01")]
    n5 = NUMS + [(2, 2, SEX, 1, 7), (3, 2, KEY, 999, 1), (4, 2, SEX, 1, 99)]
    t5 = TXT + [(2, 2, NAME, "P2b", 6), (2, 2, NAME, "P2c", 7), (4, 2, NAME, "P4b", 99)]
    cases["q16-attributes"] = tiny(STATES, e, BASE_BIRTHS + _observed(2, 3, 4, 5) + [
        (I_OBS, 6, 2, NONE), (I_OBS, 7, 2, NONE)], n5, t5)

    # Q17: the end of the record by its event type; the text "End of record" on an
    # observation (no effect)
    e = BASE_EVENTS + [(6, OBS, 6, "2026-06-01")]
    cases["q17-end-of-record"] = tiny(STATES, e, BASE_BIRTHS + _observed(2) + [
        (I_ENROL, 1, 3, START), (I_OBS, 6, 3, STOP)], NUMS, TXT,
        [(6, OBS, NAME, "End of record"), (2, END, NAME, "End of record")])

    # Q18: influence rows that cannot be used, reported: an unknown influence type, an
    # unknown observation action, a missing event, a missing state, an event with no
    # timestamp, a state of an unknown type; and a history row whose recording event is not
    # there (kept, with no recorded time)
    e = BASE_EVENTS + [(6, OBS, 99, "2025-05-01"), (7, OBS, 7, None)]
    st = STATES + [(20, 99)]
    cases["q18-dropped"] = tiny(st, e, BASE_BIRTHS + _observed(2, 3) + [
        (999, 1, 3, START), (I_OBS, 6, 2, 9), (I_OBS, 77, 2, NONE), (I_OBS, 6, 55, NONE),
        (I_OBS, 7, 2, NONE), (I_OBS, 6, 20, NONE), (I_OBS, 6, 3, NONE)], NUMS, TXT)

    # Q19: ties. One event influences person 2 twice through one type (a Stop and a Start);
    # two texts of one attribute
    e = BASE_EVENTS + [(6, OBS, 6, "2025-06-01")]
    cases["q19-ties"] = tiny(STATES, e, BASE_BIRTHS + _observed(3) + [
        (I_ENROL, 1, 2, START), (I_OBS, 6, 2, STOP), (I_OBS, 6, 2, START),
        (I_END, 2, 2, STOP)], NUMS, TXT, [(6, OBS, NAME, "b visit"), (6, OBS, NAME, "a visit")])

    # Q9: Other_Person_ID, the counterpart: a wedding of three people, the bride's child moving
    # with her
    e = BASE_EVENTS + [(6, WED, 6, "2025-04-01")]
    cases["q09-other-person"] = tiny(STATES, e, BASE_BIRTHS + _observed(2, 3, 4) + [
        (I_WIFE, 6, 2, NONE), (I_HUSBAND, 6, 3, NONE), (I_WED_MOVES, 6, 4, NONE)], NUMS, TXT)

    # a mother with no DOB: her baby's birth is counted but cannot be placed
    e = [(1, INIT, 1, "2025-01-01"), (2, END, 2, "2026-01-01"), (3, BIRTH, 3, "2025-06-01")]
    n6, t6 = person(2, 0)
    n7, t7 = person(3, 1)
    cases["mother-no-dob"] = tiny([(1, 1), (2, 2), (3, 2)], e, [
        (I_ENROL, 1, 2, START), (I_MOTHER, 3, 2, NONE), (I_END, 2, 2, STOP),
        (I_BORN, 3, 3, START), (I_END, 2, 3, STOP)], n6 + n7, t6 + t7)

    # no persons; no events in the grid
    cases["no-persons"] = tiny([(1, 1)], [(1, INIT, 1, "2025-01-01"), (2, OBS, 2, "2026-01-01")],
                               [], [], [], [])
    # The graph extracts (spec 4.10–4.13; docs/design/spehr-graph.md). Twins 6 (F) and 7 (M) born to 2
    # and 3; 8 born to the twin 6; 9 born to both twins (two lines to each grandparent); 11
    # born to 4 and to 10, whose sex code is 2 ("?"); 2 and 3 marry; 5 is infected by 4.
    # Partners: 2-3 married (union 20, its membership recorded twice) and 3-4 in an affair
    # (21), one network; 5-6 married (22), another; union 23 has one member in P (12, no name
    # or sex); household 24 is not a union. See test_graph_extracts.
    e = BASE_EVENTS + [(6, BIRTH, 6, "2025-03-01"), (7, BIRTH, 7, "2025-06-01"),
                       (8, BIRTH, 8, "2025-07-01"), (9, BIRTH, 9, "2025-08-01"),
                       (10, INFECT, 10, "2025-09-01"), (11, WED, 11, "2025-10-01")]
    n2, t2 = _people((6, 0), (7, 1), (8, 0), (9, 1), (10, 2), (11, 0))
    states = STATES + [(12, 2), (20, 4), (21, 4), (22, 4), (23, 4), (24, 3)]
    cases["graph-relations-kin-partners"] = tiny(states, e, BASE_BIRTHS + _observed(2, 3) + [
        (I_MOTHER, 6, 2, NONE), (I_FATHER, 6, 3, NONE), (I_BORN, 6, 6, START),
        (I_BORN, 6, 7, START), (I_END, 2, 6, STOP), (I_END, 2, 7, STOP),
        (I_MOTHER, 7, 6, NONE), (I_BORN, 7, 8, NONE),
        (I_MOTHER, 8, 6, NONE), (I_FATHER, 8, 7, NONE), (I_BORN, 8, 9, NONE),
        (I_MOTHER, 9, 4, NONE), (I_FATHER, 9, 10, NONE), (I_BORN, 9, 11, NONE),
        (I_INFECTED, 10, 5, NONE), (I_TRANSMITTED, 10, 4, NONE),
        (I_WIFE, 11, 2, NONE), (I_HUSBAND, 11, 3, NONE)], NUMS + n2, TXT + t2,
        members=[(20, 2, 2), (20, 3, 3), (20, 3, 3), (21, 3, 4), (21, 4, 4), (22, 5, 3),
                 (22, 6, 2), (23, 4, 4), (23, 12, 4), (24, 2, 1), (24, 4, 1)])
    # Structure (spec 4.14-4.16; docs/design/structure.md), counted on 1 January 2025 and 2026.
    # Households 30 and 31; residences 40-45. 2 (F) and 3 (M) in 30, 3 to his death in October
    # 2025; 6 born in March 2025 to 2, a residence in 30 from birth; 7 born in 2024 to 4 (F),
    # both in 31, 4 to her death in December 2025; 8 with no recorded mother, his residence in
    # 31 observed only between visits in March and September 2025; 5 seen until June 2025, with
    # no residence. Marriages: 3 with 2 (union 50) and with 4 (51), both from before the record
    # and ended by his death. See test_structure.
    e = BASE_EVENTS + [(6, BIRTH, 6, "2025-03-01"), (7, BIRTH, 7, "2024-05-01"),
                       (8, DEATH, 8, "2025-10-01"), (9, DEATH, 9, "2025-12-01"),
                       (10, OBS, 10, "2025-03-01"), (11, OBS, 11, "2025-09-01"),
                       (12, BIRTH, 12, "1985-01-01"), (13, OBS, 13, "2025-06-01")]
    n2, t2 = _people((6, 0), (7, 1), (8, 1))
    states = STATES + [(30, 3), (31, 3)] + [(r, 5) for r in range(40, 46)] + [(50, 4), (51, 4)]
    cases["structure"] = tiny(states, e, BASE_BIRTHS + _observed(2, 7, 8) + [
        (I_MOTHER, 6, 2, NONE), (I_BORN, 6, 6, START), (I_END, 2, 6, STOP),
        (I_MOTHER, 7, 4, NONE), (I_BORN, 7, 7, NONE), (I_BORN, 12, 8, NONE),
        (I_ENROL, 1, 3, START), (I_DIES, 8, 3, STOP), (I_ENROL, 1, 4, START),
        (I_DIES, 9, 4, STOP), (I_ENROL, 1, 5, START), (I_OBS, 13, 5, STOP),
        (I_RES_BORN, 6, 41, NONE), (I_RES_DIES, 8, 44, NONE), (I_RES_DIES, 9, 43, NONE),
        (I_RES_SEEN, 10, 45, START), (I_RES_SEEN, 11, 45, STOP),
        (I_UNION_DIES, 8, 50, NONE), (I_UNION_DIES, 8, 51, NONE)], NUMS + n2, TXT + t2,
        members=[(30, 2, 1, 40), (30, 6, 1, 41), (31, 7, 1, 42), (31, 4, 1, 43),
                 (30, 3, 1, 44), (31, 8, 1, 45), (50, 2, 2), (50, 3, 3), (51, 4, 2), (51, 3, 3)])
    # Sources of infection (spec 4.17): 6 infected at birth by her mother 2; 5 by his wife 4 in
    # their marriage (union 20); 3 by 2 in their affair (21); 7 by no one (outside); 8 by 3,
    # with no union recorded (other). See test_infection_sources.
    e = BASE_EVENTS + [(6, BIRTH, 6, "2025-03-01"), (7, INFECT, 7, "2025-03-01"),
                       (8, INFECT, 8, "2025-04-01"), (9, INFECT, 9, "2025-05-01"),
                       (10, INFECT, 10, "2025-06-01"), (11, INFECT, 11, "2025-07-01"),
                       (12, BIRTH, 12, "1990-01-01"), (13, BIRTH, 13, "1991-01-01")]
    n2, t2 = _people((6, 0), (7, 1), (8, 1))
    states = STATES + [(20, 4), (21, 4)]
    cases["infection-sources"] = tiny(states, e, BASE_BIRTHS + _observed(2, 3, 4, 5, 7, 8) + [
        (I_BORN, 12, 7, NONE), (I_BORN, 13, 8, NONE),
        (I_MOTHER, 6, 2, NONE), (I_BORN, 6, 6, START), (I_END, 2, 6, STOP),
        (I_INFECTED, 7, 6, NONE), (I_TRANSMITTED, 7, 2, NONE),
        (I_INFECTED, 8, 5, NONE), (I_TRANSMITTED, 8, 4, NONE), (I_INF_UNION, 8, 20, NONE),
        (I_INFECTED, 9, 3, NONE), (I_TRANSMITTED, 9, 2, NONE), (I_INF_UNION, 9, 21, NONE),
        (I_INFECTED, 10, 7, NONE),
        (I_INFECTED, 11, 8, NONE), (I_TRANSMITTED, 11, 3, NONE)], NUMS + n2, TXT + t2,
        members=[(20, 4, 2), (20, 5, 3), (21, 2, 4), (21, 3, 4)])
    # Marriages that ended before the record (spec 4.12, 4.18; the complete history carries
    # them, Sam 2026-12-07). 2 (F) and 3 (M) married in 2010 and separated in 2020 (union 50);
    # 4 (F) married in 2012 a man who is not in the database and was widowed in 2022 (51); 3
    # and 4 married in 2023 and separated in September 2025, in the record (52); 2 and 5 (M)
    # had an affair that ended at the very instant the record began (53). So on 1 January
    # 2025 woman 2 is formerly married, not never married; 50 is no partnership of the record,
    # 53 still is; and only the separation of 52 is an event of the record. See
    # test_earlier_marriages.
    e = BASE_EVENTS + [(6, WED, 1, "2010-03-01"), (7, SEP, 1, "2020-06-01"),
                       (8, WED, 1, "2012-05-01"), (9, DEATH, 1, "2022-08-01"),
                       (10, WED, 1, "2023-02-01"), (11, SEP, 11, "2025-09-01"),
                       (12, AFFAIR_BEGINS, 1, "2024-04-01"), (13, AFFAIR_ENDS, 1, "2025-01-01")]
    states = STATES + [(50, 4), (51, 4), (52, 4), (53, 4)]
    cases["earlier-marriages"] = tiny(states, e, BASE_BIRTHS + _observed(2, 3, 4, 5) + [
        (I_WED_STARTS, 6, 50, NONE), (I_WIFE, 6, 2, NONE), (I_HUSBAND, 6, 3, NONE),
        (I_SEP_STOPS, 7, 50, NONE), (I_SEP_WIFE, 7, 2, NONE), (I_SEP_HUSBAND, 7, 3, NONE),
        (I_WED_STARTS, 8, 51, NONE), (I_WIFE, 8, 4, NONE),
        (I_UNION_DIES, 9, 51, NONE), (I_WIDOWS, 9, 4, NONE),
        (I_WED_STARTS, 10, 52, NONE), (I_WIFE, 10, 4, NONE), (I_HUSBAND, 10, 3, NONE),
        (I_SEP_STOPS, 11, 52, NONE), (I_SEP_WIFE, 11, 4, NONE), (I_SEP_HUSBAND, 11, 3, NONE),
        (I_AFFAIR_STARTS, 12, 53, NONE), (I_AFFAIR_STOPS, 13, 53, NONE)], NUMS, TXT,
        members=[(50, 2, 2), (50, 3, 3), (51, 4, 2), (52, 4, 2), (52, 3, 3), (53, 2, 4),
                 (53, 5, 4)])
    # Mothers who are not in the record (spec 4.16; the complete history carries the deaths of
    # those who died before it, 2026-12-23). The mother of 2 and 3 died in 2020 (event 6); 4's
    # mother dies in July 2025 (event 7), so she is alive elsewhere on 1 January 2025 and dead
    # a year later; 5's is unknown.
    e = BASE_EVENTS + [(6, DEATH, 1, "2020-06-01"), (7, DEATH, 7, "2025-07-01")]
    cases["lost-mothers"] = tiny(STATES, e, BASE_BIRTHS + _observed(2, 3, 4, 5) + [
        (I_LOSES_MOTHER, 6, 2, NONE), (I_LOSES_MOTHER, 6, 3, NONE),
        (I_LOSES_MOTHER, 7, 4, NONE)], NUMS, TXT)
    return cases


@pytest.mark.parametrize("case", list(edge_cases()))
def test_edge_cases(case):
    tabs = edge_cases()[case]
    for periods, ages in ((1, "standard"), (0, "single")):
        check(RS.analyse(tabs, periods, ages), study.analyse(tabs, periods, ages),
              f"{case} periods={periods} ages={ages}", case)


def test_mother_to_child_by_source():
    """The Q2 case's counts (both implementations, as test_edge_cases keeps them equal): persons
    6 and 7, infected by their mother, are mother-to-child, at birth and two months after it;
    3, 4 and 8 are infections, and the only ones in the event rates' "HIV infection"; person 7
    is at risk of an infection until hers, 6 and 8 never."""
    a = RS.analyse(edge_cases()["q02-mother-to-child"], 0, "standard")
    inc = a["A_HIV_Incidence"]
    by = {(s, x): int(inc["New_Infections"][(inc["Source"] == s) & (inc["Sex"] == x)].sum())
          for s in ("infections", "mother-to-child") for x in ("Female", "Male")}
    # person 8, the boy infected at birth by no one recorded, is an infection
    assert by == {("infections", "Female"): 1, ("infections", "Male"): 2,
                  ("mother-to-child", "Female"): 2, ("mother-to-child", "Male"): 0}
    assert set(a["AD_Time_Intervals"]["Time_Interval"]) == {"2025-2026"}  # 6 hours of 2027
    er = a["A_Time_Sex_Age_Event_Rates"]
    assert int(er["Events"][er["Event_Kind"] == "HIV infection"].sum()) == 3
    risk = inc["Person_Years_At_Risk"][(inc["Source"] == "infections")
                                       & (inc["Age_Group"] == "0 Years")]
    assert risk.sum() == pytest.approx(61 * 86400 / 31557600)  # 1 August to 1 October 2025


def _without_the_text(tabs):
    """`tabs` without the text that says every HIV infection is recorded (attribute 17 of the
    Initiate event, "all recorded"): the database as one written before SPEHS-5."""
    x = tabs["Event_Texts"]
    keep = ~((np.asarray(x["Attribute_Type_ID"]) == spehr.AT_INFECTIONS)
             & (np.asarray(x["Event_Text"], object) == spehr.ALL_RECORDED))
    assert (~keep).sum() == 1
    return dict(tabs, Event_Texts={k: np.asarray(v)[keep] for k, v in x.items()})


def _bits(x):
    x = np.asarray(x)
    return repr(x.tolist()).encode() if x.dtype == object else x.tobytes()


def _hiv(a):
    """The HIV tables' numbers: person-years, positive person-years and prevalence by
    person-time (4.7), and the time at risk, new infections and incidence of each source
    (4.8), as floats (missing: NaN)."""
    p, i = a["A_HIV_Prevalence"], a["A_HIV_Incidence"]
    out = {"py": np.asarray(p["Person_Years"], float),
           "pos": np.asarray(p["Positive_Person_Years"], float),
           "prev": np.asarray(p["Prevalence_Person_Time"], float)}
    for s in ("infections", "mother-to-child", "serosurvey"):
        m = np.asarray(i["Source"], object) == s
        out[s] = {c: np.asarray(i[c], float)[m]
                  for c in ("Person_Years_At_Risk", "New_Infections", "Incidence_per_1000")}
    return out


def test_a_complete_history_with_no_hiv_says_zero_not_missing():
    """[Q2] (Sam, 2026-12-08). A complete history says that it holds every HIV infection of its
    people (the attribute 17 of its Initiate event, "all recorded"), so with no infection there
    is no HIV: prevalence by person-time is 0 wherever there are person-years, everyone is at
    risk for all their observed time, and incidence is 0, in both implementations. The HDSS's
    database of the same run does not say so (it cannot tell "no HIV" from "HIV not recorded"):
    its prevalence by person-time and its time at risk stay missing and zero, as does the
    complete history's own if the text is taken out. A database that records an infection gets
    the same tables with the text as without it, bit for bit."""
    dbs = databases("v0.3-6years-noincidence", "default")
    for tabs in dbs.values():                        # no infection in either database
        assert not (np.asarray(tabs["Influences"]["Influence_Type_ID"]) == 62).any()
    says = lambda tabs: bool(  # noqa: E731
        (np.asarray(tabs["Event_Texts"]["Attribute_Type_ID"]) == spehr.AT_INFECTIONS).any())
    assert says(dbs["truth"]) and not says(dbs["observed"])
    for analyse in (RS.analyse, study.analyse):
        h = _hiv(analyse(dbs["truth"], 1, "five"))
        some = h["py"] > 0
        assert some.any() and not some.all()
        assert not h["pos"].any()
        np.testing.assert_array_equal(h["prev"], np.where(some, 0.0, np.nan))
        inf = h["infections"]
        np.testing.assert_array_equal(inf["Person_Years_At_Risk"], h["py"])
        assert not inf["New_Infections"].any()
        np.testing.assert_array_equal(inf["Incidence_per_1000"], np.where(some, 0.0, np.nan))
        for s in ("mother-to-child", "serosurvey"):  # no infection, and no test in the truth
            assert not h[s]["Person_Years_At_Risk"].any() and not h[s]["New_Infections"].any()
            assert np.isnan(h[s]["Incidence_per_1000"]).all()
        # the HDSS's database, and the complete history without the text: as before
        for tabs in (dbs["observed"], _without_the_text(dbs["truth"])):
            h = _hiv(analyse(tabs, 1, "five"))
            assert (h["py"] > 0).any() and np.isnan(h["prev"]).all()
            assert not h["infections"]["Person_Years_At_Risk"].any()
            assert np.isnan(h["infections"]["Incidence_per_1000"]).all()
    old = _without_the_text(dbs["truth"])
    check(RS.analyse(old, 1, "five"), study.analyse(old, 1, "five"), "no HIV, without the text")
    # with an infection recorded the text changes nothing but the Detail of the start of the
    # record in the event histories, where it is shown as every event's texts are
    tabs = databases("v0.3", "default")["truth"]
    assert (np.asarray(tabs["Influences"]["Influence_Type_ID"]) == 62).any() and says(tabs)
    for analyse in (RS.analyse, study.analyse):
        a, b = analyse(tabs, 1, "five"), analyse(_without_the_text(tabs), 1, "five")
        assert list(a) == list(b)
        for t in a:
            assert list(a[t]) == list(b[t]), t
            for c in a[t]:
                if (t, c) != ("A_Observed_Event_Histories", "Detail"):
                    assert _bits(a[t][c]) == _bits(b[t][c]), (analyse.__module__, t, c)
        d = [np.asarray(x["A_Observed_Event_Histories"]["Detail"], object) for x in (a, b)]
        differ = d[0] != d[1]
        assert set(d[0][differ]) == {"Name: Start of record; HIV infections: all recorded"}
        assert set(d[1][differ]) == {"Name: Start of record"}


def test_graph_extracts():
    """The graph case's extracts (both implementations, as test_edge_cases keeps them equal)."""
    a = RS.analyse(edge_cases()["graph-relations-kin-partners"], 0, "standard")
    r = a["A_Relations"]
    rows = list(zip(*(r[c].tolist() for c in ("Person_ID", "Influence_Type_ID",
                                              "Other_Person_ID", "Other_Influence_Type_ID"))))
    # the twins' birth: the mother and each twin both ways, the father to each twin
    assert [x for x in rows if x[0] in (2, 3) and x[1] in (I_MOTHER, I_FATHER)] == [
        (2, I_MOTHER, 6, I_BORN), (2, I_MOTHER, 7, I_BORN),
        (3, I_FATHER, 6, I_BORN), (3, I_FATHER, 7, I_BORN)]
    assert (6, I_BORN, 2, I_MOTHER) in rows and (7, I_BORN, 3, I_FATHER) not in rows
    assert {(5, I_INFECTED, 4, I_TRANSMITTED), (4, I_TRANSMITTED, 5, I_INFECTED),
            (2, I_WIFE, 3, I_HUSBAND), (3, I_HUSBAND, 2, I_WIFE)} <= set(rows)
    k = a["A_Kin"]
    kin = list(zip(k["Person_ID"].tolist(), k["Generation"].tolist(), k["Line"].tolist(),
                   k["Ancestor_ID"].tolist()))
    assert [x for x in kin if x[0] == 9] == [
        (9, 1, "F", 6), (9, 1, "M", 7),
        (9, 2, "FF", 2), (9, 2, "FM", 3), (9, 2, "MF", 2), (9, 2, "MM", 3)]
    assert [x for x in kin if x[0] == 11] == [(11, 1, "?", 10), (11, 1, "F", 4)]
    p = a["A_Partners"]
    assert list(zip(p["Person_ID"].tolist(), p["Union_ID"].tolist(), p["Partner_ID"].tolist())) == [
        (2, 20, 3), (3, 20, 2), (3, 21, 4), (4, 21, 3), (5, 22, 6), (6, 22, 5)]
    n = a["A_Partner_Networks"]
    assert list(zip(*(n[c].tolist() for c in ("Person_ID", "Network_ID", "Network_Size")))) == [
        (2, 2, 3), (3, 2, 3), (4, 2, 3), (5, 5, 2), (6, 5, 2)]


def test_structure():
    """The structure case's tables (both implementations, as test_edge_cases keeps them equal)."""
    a = RS.analyse(edge_cases()["structure"], 1, "standard")
    assert list(a["AD_Time_Intervals"]["Time_Interval"]) == ["2025", "2026"]
    P = a["A_Time_Sex_Age_Population"]
    total = {y: int(P["Persons"][P["Time_Interval"] == y].sum()) for y in ("2025", "2026")}
    # 2025: 2, 3, 4, 5, 7, 8 (6 not yet born); 2026: 2, 6, 7, 8 (3 and 4 dead, 5 gone)
    assert total == {"2025": 6, "2026": 4}
    H = a["A_Time_Household_Sizes"]
    sizes = list(zip(H["Time_Interval"].tolist(), H["Household_Size"].tolist(),
                     H["Households"].tolist(), H["Persons"].tolist()))
    # 8's residence is current only within its observed interval; 5 has none
    assert sizes == [("2025", 2, 2, 4), ("2026", 1, 1, 1), ("2026", 2, 1, 2)]
    M = a["A_Time_Age_Mothers"]
    cols = ("Persons", "Mother_Here", "Mother_Elsewhere", "Mother_Dead", "Mother_Unknown")
    by = {y: tuple(int(M[c][M["Time_Interval"] == y].sum()) for c in cols)
          for y in ("2025", "2026")}
    # 2025: 7 with his mother 4; 2026: 6 with her mother 2, 7's mother dead
    assert by == {"2025": (6, 1, 0, 0, 5), "2026": (4, 1, 0, 1, 2)}
    S = a["A_Time_Sex_Age_Marital_Status"]
    status = ("formerly married", "married, 1 spouse", "married, 2+ spouses", "never married")
    st = {y: tuple(int(S["Persons"][(S["Time_Interval"] == y) & (S["Status"] == x)].sum())
                   for x in status) for y in ("2025", "2026")}
    # 2025: 2 and 4 married to 3, who has two wives; 2026: 3 dead, 2 formerly married
    assert st == {"2025": (0, 2, 1, 3), "2026": (1, 0, 0, 3)}


def test_earlier_marriages():
    """The earlier-marriages case (both implementations, as test_edge_cases keeps them equal):
    a marriage that ended before the record makes its partners formerly married from the
    record's first instant; it is no partnership of the record; its events are not events of
    the record."""
    a = RS.analyse(edge_cases()["earlier-marriages"], 1, "standard")
    S = a["A_Time_Sex_Age_Marital_Status"]
    status = ("formerly married", "married, 1 spouse", "married, 2+ spouses", "never married")
    st = {(y, x): tuple(int(S["Persons"][(S["Time_Interval"] == y) & (S["Status"] == k)
                                         & (S["Sex"] == x)].sum()) for k in status)
          for y in ("2025", "2026") for x in ("Female", "Male")}
    # 1 January 2025: 2 formerly married (50 ended in 2020), 4 married to 3 (her first
    # husband died in 2022), 5 never married; a year later 3 and 4 have separated
    assert st == {("2025", "Female"): (1, 1, 0, 0), ("2025", "Male"): (0, 1, 0, 1),
                  ("2026", "Female"): (2, 0, 0, 0), ("2026", "Male"): (1, 0, 0, 1)}
    p = a["A_Partners"]
    # 50 stopped before the record began; 51 has one member; 53 stopped as it began
    assert list(zip(p["Person_ID"].tolist(), p["Union_ID"].tolist(), p["Partner_ID"].tolist())) == [
        (2, 53, 5), (3, 52, 4), (4, 52, 3), (5, 53, 2)]
    n = a["A_Partner_Networks"]
    assert list(zip(*(n[c].tolist() for c in ("Person_ID", "Network_ID", "Network_Size")))) == [
        (2, 2, 2), (3, 3, 2), (4, 3, 2), (5, 2, 2)]
    er = a["A_Time_Sex_Age_Event_Rates"]
    events = {k: int(er["Events"][er["Event_Kind"] == k].sum()) for k in set(er["Event_Kind"])}
    # the weddings, the first separation and the husband's death are before the record
    assert events["Separation"] == 2 and events["Marriage"] == 0
    assert all(v == 0 for k, v in events.items() if k.startswith("Death"))
    r = a["A_Relations"]
    # relations are of every event in the database, whenever it happened: both weddings of
    # two people here, and both separations
    assert sorted(set(r["Event_ID"].tolist())) == [6, 7, 10, 11]


def test_mothers_who_are_not_in_the_record():
    """The lost-mothers case (both implementations, as test_edge_cases keeps them equal). Such a
    death is an event of no one's record."""
    a = RS.analyse(edge_cases()["lost-mothers"], 1, "standard")
    m = a["A_Time_Age_Mothers"]
    got = {y: tuple(int(m[c][m["Time_Interval"] == y].sum()) for c in (
        "Persons", "Mother_Here", "Mother_Elsewhere", "Mother_Dead", "Mother_Unknown"))
        for y in ("2025", "2026")}
    assert got == {"2025": (4, 0, 1, 2, 1), "2026": (4, 0, 0, 3, 1)}
    er = a["A_Time_Sex_Age_Event_Rates"]
    assert er["Events"].sum() == 0 and a["A_Time_Sex_Age_Rates"]["Deaths_Observed"].sum() == 0
    assert len(a["A_Relations"]["Event_ID"]) == 0


def test_infection_sources():
    """The sources case (both implementations, as test_edge_cases keeps them equal)."""
    a = RS.analyse(edge_cases()["infection-sources"], 0, "standard")
    S = a["A_Time_Sex_Age_Infection_Sources"]
    got = {(s, x): int(S["Infections"][(S["Source"] == s) & (S["Sex"] == x)].sum())
           for s in ("affair partner", "mother", "other", "outside", "spouse")
           for x in ("Female", "Male")}
    assert got == {("affair partner", "Female"): 0, ("affair partner", "Male"): 1,
                   ("mother", "Female"): 1, ("mother", "Male"): 0,
                   ("other", "Female"): 0, ("other", "Male"): 1,
                   ("outside", "Female"): 0, ("outside", "Male"): 1,
                   ("spouse", "Female"): 0, ("spouse", "Male"): 1}


def test_unknown_age_scheme_is_an_error():
    tabs = databases("v0.1-1year", "default")["truth"]
    with pytest.raises(ValueError, match="unknown age groups"):
        RS.analyse(tabs, 0, "5")
    with pytest.raises(ValueError, match="unknown age groups"):
        study.analyse(tabs, 0, "5")


def test_no_initiate_is_an_error():
    """[Q13] The default periods start at the Initiate event: without one, a clear error in
    both; a record of one second still has a period (edge case q12-q13-periods)."""
    tabs = edge_cases()["no-persons"]
    tabs["Events"] = dict(tabs["Events"], Event_Type_ID=np.array([2, 2], np.int64))
    with pytest.raises(ValueError, match="no Initiate event"):
        RS.analyse(tabs, 1)
    with pytest.raises(ValueError, match="no Initiate event"):
        study.analyse(tabs, 1)


# ----------------------------------------------------------------------------- the audit

def audit(quick=False):
    """Every database and option, with a compact report of every discrepancy."""
    jobs = []
    for r in RUNS:
        for f in FIELDWORK:
            opts = OPTIONS if not quick else OPTIONS[::4]
            jobs += [(r, f, p, a) for p, a in opts]
    found, n, t_sql, t_rust = {}, 0, 0.0, 0.0
    for r, f, p, a in jobs:
        dbs = databases(r, f)
        for db, tabs in dbs.items():
            if db == "truth" and f != "default" and FIELDWORK[f][1] == "2025-01-01":
                continue
            t = time.perf_counter()
            S = study.analyse(tabs, p, a)
            t_sql += time.perf_counter() - t
            t = time.perf_counter()
            R = RS.analyse(tabs, p, a)
            t_rust += time.perf_counter() - t
            n += 1
            for d in compare(R, S):
                found.setdefault(("", d.table, d.column), []).append(
                    (f"{r}/{f}/{db} {p} {a}", d))
    for kind in AD_KINDS:
        for db, tabs in databases("v0.3-seeded-migration", "va-off").items():
            ad = _ad(tabs, kind)
            n += 1
            for d in compare(RS.analyse(tabs, ad=ad), spehr.analyse(tabs, ad)):
                found.setdefault((kind, d.table, d.column), []).append((f"{db} ad={kind}", d))
    for case, tabs in edge_cases().items():
        for p, a in ((1, "standard"), (0, "single")):
            n += 1
            for d in compare(RS.analyse(tabs, p, a), study.analyse(tabs, p, a)):
                found.setdefault((case, d.table, d.column), []).append((f"edge {case} {p} {a}",
                                                                        d))
    print(f"{n} comparisons; SQL {t_sql:.1f} s, Rust {t_rust:.2f} s on the simulated databases")
    if not found:
        print("no discrepancies")
    for (case, t, c), ds in sorted(found.items()):
        cells = sum(d.cells for _, d in ds)
        big = max(d.largest for _, d in ds)
        why = KNOWN.get((case, t, c), "UNEXPLAINED")
        print(f"\n{case or 'simulated'}: {t}.{c}: {len(ds)} comparisons, {cells} cells, "
              f"largest {big:.3g}\n  [{why}]")
        for where, d in ds[:3]:
            print(f"  {where}: {d}")
    return found


if __name__ == "__main__":
    audit(quick="--quick" in sys.argv)
