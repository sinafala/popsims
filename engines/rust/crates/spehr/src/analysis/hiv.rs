//! HIV prevalence and incidence (spec 4.7, 4.8): tests, dates of infection, HIV-positive
//! person-years, and incidence from recorded infections, mother-to-child infections and the
//! serosurvey.

use super::db::{Codes, Database, IdMap, Inf, Role};
use super::events::{EventTexts, OtherPersons};
use super::exposure::{Cells, Grid, add};
use super::intervals::PersonIntervals;
use super::persons::Persons;
use super::time::{Ts, US_PER_SECOND};
use crate::schema::{ALL_RECORDED, AT_INFECTIONS};

/// Test results the analyses read (spec 2.2).
pub const POSITIVE: &str = "positive";
/// See [`POSITIVE`].
pub const NEGATIVE: &str = "negative";
/// See [`POSITIVE`].
pub const REFUSED: &str = "refused";

/// A test's result: the texts the analyses test for, or any other text or none.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub enum TestResult {
    /// "positive" (first among tests at one instant [Q19]).
    Positive,
    /// "negative".
    Negative,
    /// "refused".
    Refused,
    /// Any other text, or none.
    Other,
}

impl TestResult {
    fn of(text: Option<&str>) -> TestResult {
        match text {
            Some(POSITIVE) => TestResult::Positive,
            Some(NEGATIVE) => TestResult::Negative,
            Some(REFUSED) => TestResult::Refused,
            _ => TestResult::Other,
        }
    }
}

/// An HIV test that counts (`tmp_HIV_Tests`, spec 4.7).
#[derive(Clone, Debug)]
pub struct Test {
    /// The person's `State_ID`.
    pub person: i64,
    /// The person's position in [`Persons::rows`].
    pub p: usize,
    /// When.
    pub t: Ts,
    /// The event's `Event_ID`.
    pub event_id: i64,
    /// The event's "HIV test result" text, as the analyses read it.
    pub result: TestResult,
}

/// Every "HIV test" influence on a person in P whose time lies in one of the person's observed
/// intervals, ends included [Q21], in the influence rows' order.
pub fn tests(
    db: &Database,
    codes: &Codes,
    inf: &[Inf],
    persons: &Persons,
    pint: &PersonIntervals,
    texts: &EventTexts,
) -> Vec<Test> {
    let mut out = Vec::new();
    for r in inf {
        if codes.itypes[r.itype as usize].role != Role::Test || !pint.covers(r.state, r.ts) {
            continue;
        }
        if let Some(p) = persons.get(r.state) {
            out.push(Test {
                person: r.state,
                p,
                t: r.ts,
                event_id: db.events.id[r.event as usize],
                result: TestResult::of(texts.result[r.event as usize].as_deref()),
            });
        }
    }
    out
}

/// Test counts by cell: offered (every test), refused, tested (positive or negative), positive.
#[derive(Clone, Debug)]
pub struct TestCounts {
    /// `Tests_Offered`.
    pub offered: Cells<i64>,
    /// `Refused`.
    pub refused: Cells<i64>,
    /// `Tested`.
    pub tested: Cells<i64>,
    /// `Positive`.
    pub positive: Cells<i64>,
}

/// The tests placed by time and the person's sex and age (spec 4.7).
pub fn test_counts(grid: &Grid, persons: &Persons, tests: &[Test]) -> TestCounts {
    let mut c = TestCounts {
        offered: Cells::new(grid),
        refused: Cells::new(grid),
        tested: Cells::new(grid),
        positive: Cells::new(grid),
    };
    for x in tests {
        let p = &persons.rows[x.p];
        let r = x.result;
        grid.place(x.t, p.dob, |q, a| {
            *c.offered.get_mut(q, p.sex_ix, a) += 1;
            if r == TestResult::Refused {
                *c.refused.get_mut(q, p.sex_ix, a) += 1;
            }
            if r == TestResult::Positive || r == TestResult::Negative {
                *c.tested.get_mut(q, p.sex_ix, a) += 1;
            }
            if r == TestResult::Positive {
                *c.positive.get_mut(q, p.sex_ix, a) += 1;
            }
        });
    }
    c
}

/// Each person's mother, and so the infections a person's mother transmitted (`tmp_Mothers`,
/// `tmp_Mother_To_Child`, spec 4.8; Sam, 2026-12-04).
///
/// - A person's mother is the other person of their "Born" influence (its counterpart, the
///   mother, as `Mother_ID` in 4.3), the smallest if several; none if not recorded.
/// - An "HIV infection" influence is **mother-to-child** if its other person (its counterpart,
///   who transmitted it) is the person's mother.
#[derive(Clone, Debug, Default)]
pub struct Mothers(IdMap<i64>);

impl Mothers {
    /// The mothers of the persons in P.
    pub fn build(codes: &Codes, inf: &[Inf], persons: &Persons, others: &OtherPersons) -> Self {
        let mut m: IdMap<i64> = IdMap::default();
        for r in inf {
            if codes.itypes[r.itype as usize].role == Role::BirthStarts
                && persons.get(r.state).is_some()
            {
                if let Some(o) = others.of(r.event as usize, r.state, r.itype) {
                    let e = m.entry(r.state).or_insert(o);
                    *e = (*e).min(o);
                }
            }
        }
        Mothers(m)
    }

    /// The mother of person `id`, if recorded.
    pub fn get(&self, id: i64) -> Option<i64> {
        self.0.get(&id).copied()
    }

    /// Whether influence `r` is an "HIV infection" its person's mother transmitted.
    pub fn transmitted(&self, codes: &Codes, others: &OtherPersons, r: &Inf) -> bool {
        codes.itypes[r.itype as usize].role == Role::Infection
            && self
                .0
                .get(&r.state)
                .is_some_and(|&m| others.of(r.event as usize, r.state, r.itype) == Some(m))
    }
}

/// A person's HIV infection (`tmp_HIV_Infections`, spec 4.7).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Infection {
    /// The date of infection (DOI): the earliest "HIV infection" influence, observed or not.
    pub doi: Ts,
    /// Mother-to-child: an "HIV infection" influence at DOI was transmitted by the person's
    /// mother ([`Mothers::transmitted`]).
    pub from_mother: bool,
}

/// The infection of each person in P with an "HIV infection" influence.
pub fn infections(
    codes: &Codes,
    inf: &[Inf],
    persons: &Persons,
    mothers: &Mothers,
    others: &OtherPersons,
) -> IdMap<Infection> {
    let mut out: IdMap<Infection> = IdMap::default();
    for r in inf {
        if codes.itypes[r.itype as usize].role == Role::Infection && persons.get(r.state).is_some()
        {
            let x = Infection {
                doi: r.ts,
                from_mother: mothers.transmitted(codes, others, r),
            };
            let e = out.entry(r.state).or_insert(x);
            if x.doi < e.doi {
                *e = x;
            } else if x.doi == e.doi {
                e.from_mother |= x.from_mother;
            }
        }
    }
    out
}

/// HIV-positive observed person-time by cell, in seconds (spec 4.7): for each observed interval
/// [S, E] with DOI < E, the spell [max(S, DOI), E), by the one rule [Q7].
pub fn positive_seconds(
    grid: &Grid,
    persons: &Persons,
    pint: &PersonIntervals,
    doi: &IdMap<Infection>,
) -> Cells<i64> {
    let mut c = Cells::new(grid);
    for r in &pint.rows {
        if let Some(&Infection { doi: d, .. }) = doi.get(&r.id) {
            if d < r.stop {
                let p = &persons.rows[r.p];
                add(
                    grid,
                    &mut c,
                    p.sex_ix,
                    (r.start.max(d), r.stop),
                    p.dob,
                    p.dod,
                );
            }
        }
    }
    c
}

/// Person-time at risk (seconds) and new infections by cell, for one source.
#[derive(Clone, Debug)]
pub struct Incidence {
    /// The time at risk in whole seconds.
    pub seconds: Cells<i64>,
    /// New infections.
    pub infections: Cells<i64>,
}

impl Incidence {
    fn new(grid: &Grid) -> Self {
        Incidence {
            seconds: Cells::new(grid),
            infections: Cells::new(grid),
        }
    }
}

/// The midpoint of two tests, to the whole second below [Q20].
pub fn midpoint(a: Ts, b: Ts) -> Ts {
    a + (b - a).div_euclid(2 * US_PER_SECOND) * US_PER_SECOND
}

/// Incidence from the serosurvey (`tmp_HIV_Test_Spells`, spec 4.8): each person's counted tests
/// with a positive or negative result, by time, a positive first among tests at one instant,
/// then `Event_ID` [Q19], up to the first positive [Q4]. Each negative test followed by another
/// starts a spell: to that test if it is negative, or to the midpoint if it is positive (a
/// seroconversion, placed at the midpoint). The time at risk is the spell's part within the
/// person's observed intervals, to the person's death [Q3].
pub fn serosurvey(
    grid: &Grid,
    persons: &Persons,
    pint: &PersonIntervals,
    tests: &[Test],
) -> Incidence {
    let mut inc = Incidence::new(grid);
    let mut valid: Vec<(i64, Ts, TestResult, i64)> = tests
        .iter()
        .filter(|x| matches!(x.result, TestResult::Positive | TestResult::Negative))
        .map(|x| (x.person, x.t, x.result, x.event_id))
        .collect();
    valid.sort_unstable();
    for g in valid.chunk_by(|a, b| a.0 == b.0) {
        let p = &persons.rows[persons.get(g[0].0).unwrap_or(0)];
        for w in g.windows(2) {
            let ((_, t1, r1, _), (_, t2, r2, _)) = (w[0], w[1]);
            if r1 == TestResult::Positive {
                break; // a person seroconverts at most once [Q4]
            }
            let end = if r2 == TestResult::Positive {
                let mid = midpoint(t1, t2);
                grid.place(mid, p.dob, |q, a| {
                    *inc.infections.get_mut(q, p.sex_ix, a) += 1
                });
                mid
            } else {
                t2
            };
            for iv in pint.of(p.id) {
                let (a, z) = (t1.max(iv.start), end.min(iv.stop));
                if a < z {
                    add(grid, &mut inc.seconds, p.sex_ix, (a, z), p.dob, p.dod);
                }
            }
        }
    }
    inc
}

/// Whether the database knows its people's HIV status (`tmp_HIV_Recorded`, spec 4.7, 4.8)
/// [Q2]: some person in P has a DOI, or the database says that it holds every infection (the
/// attribute "HIV infections", [`AT_INFECTIONS`], with the text [`ALL_RECORDED`]: a complete
/// history, where no infection means none; Sam, 2026-12-08). Otherwise no infection may mean
/// that infections are not recorded, and prevalence and the time at risk are missing.
pub fn status_known(db: &Database, doi: &IdMap<Infection>) -> bool {
    let x = &db.event_texts;
    !doi.is_empty()
        || (0..x.attribute.len())
            .any(|k| x.attribute[k] == AT_INFECTIONS && x.value[k].as_deref() == Some(ALL_RECORDED))
}

/// Incidence from recorded infections during observation (`tmp_HIV_Negative_Spells`, spec 4.8)
/// [Q2]: zero unless the database knows its people's HIV status (`known`, [`status_known`]).
/// For each observed interval [S, E] with no DOI or DOI > S, the time at risk [S, min(E, DOI));
/// a new infection if S ≤ DOI ≤ E, unless it is mother-to-child (Sam, 2026-12-04).
pub fn recorded(
    grid: &Grid,
    persons: &Persons,
    pint: &PersonIntervals,
    doi: &IdMap<Infection>,
    known: bool,
) -> Incidence {
    let mut inc = Incidence::new(grid);
    if !known {
        return inc;
    }
    for r in &pint.rows {
        let p = &persons.rows[r.p];
        let d = doi.get(&r.id).map(|x| x.doi);
        if d.is_none_or(|d| d > r.start) {
            let end = d.map_or(r.stop, |d| d.min(r.stop));
            add(
                grid,
                &mut inc.seconds,
                p.sex_ix,
                (r.start, end),
                p.dob,
                p.dod,
            );
        }
    }
    // each infection once, if observed (as every event, spec 2.8)
    for p in &persons.rows {
        if let Some(&Infection {
            doi: d,
            from_mother,
        }) = doi.get(&p.id)
        {
            if !from_mother && pint.covers(p.id, d) {
                grid.place(d, p.dob, |q, a| {
                    *inc.infections.get_mut(q, p.sex_ix, a) += 1
                });
            }
        }
    }
    inc
}

/// Mother-to-child infections (spec 4.8) [Q2]: a person whose infection is mother-to-child
/// (Sam, 2026-12-04), if DOI lies in one of their observed intervals, placed at DOI. Reported
/// apart from incidence: no time at risk.
pub fn mother_to_child(
    grid: &Grid,
    persons: &Persons,
    pint: &PersonIntervals,
    doi: &IdMap<Infection>,
) -> Incidence {
    let mut inc = Incidence::new(grid);
    for p in &persons.rows {
        if let Some(&Infection {
            doi: d,
            from_mother,
        }) = doi.get(&p.id)
        {
            if from_mother && pint.covers(p.id, d) {
                grid.place(d, p.dob, |q, a| {
                    *inc.infections.get_mut(q, p.sex_ix, a) += 1
                });
            }
        }
    }
    inc
}

// ---------------------------------------------------------------------------------- 4.17

/// The sources of infection (spec 4.17), in byte order: every one listed.
pub const INFECTION_SOURCES: [&str; 5] = ["affair partner", "mother", "other", "outside", "spouse"];

/// The source of each "HIV infection" influence on a person in P (spec 4.17), as an index into
/// [`INFECTION_SOURCES`], by the influence's row in `inf`: **mother** if her mother transmitted it
/// (4.8); **outside** if no one did (no other person); **spouse** or **affair partner** if the
/// event influences a union state (type 4) of which the person and the transmitter are partners
/// (4.12), by the person's membership type in the smallest such union (wife or husband, 2 or 3; an
/// affair partner, 4); else **other**.
#[allow(clippy::too_many_arguments)]
pub fn infection_sources(
    db: &Database,
    codes: &Codes,
    inf: &[Inf],
    persons: &Persons,
    others: &OtherPersons,
    mothers: &Mothers,
    partners: &super::graph::PartnersTable,
) -> Vec<(usize, usize)> {
    use crate::schema::ST_UNION;
    let states = super::db::IdIndex::new(&db.states.id);
    // the union states each event influences, in order
    let mut unions: std::collections::HashMap<u32, Vec<i64>> = std::collections::HashMap::new();
    for r in inf {
        if states
            .get(r.state)
            .is_some_and(|i| db.states.type_id[i] == ST_UNION)
        {
            unions.entry(r.event).or_default().push(r.state);
        }
    }
    for v in unions.values_mut() {
        v.sort_unstable();
        v.dedup();
    }
    // the person's membership type in each (union, person, partner)
    let mut kind: std::collections::HashMap<(i64, i64, i64), i64> =
        std::collections::HashMap::new();
    for k in 0..partners.union.len() {
        kind.insert(
            (partners.union[k], partners.person[k], partners.partner[k]),
            partners.mtype[k],
        );
    }
    let at = |name: &str| {
        INFECTION_SOURCES
            .iter()
            .position(|&s| s == name)
            .unwrap_or(2)
    };
    let mut out = Vec::new();
    for (k, r) in inf.iter().enumerate() {
        if codes.itypes[r.itype as usize].role != Role::Infection || persons.get(r.state).is_none()
        {
            continue;
        }
        let source = if mothers.transmitted(codes, others, r) {
            at("mother")
        } else if let Some(o) = others.of(r.event as usize, r.state, r.itype) {
            let t = unions
                .get(&r.event)
                .into_iter()
                .flatten()
                .find_map(|&u| kind.get(&(u, r.state, o)));
            match t {
                Some(4) => at("affair partner"),
                Some(2 | 3) => at("spouse"),
                _ => at("other"),
            }
        } else {
            at("outside")
        };
        out.push((k, source));
    }
    out
}
