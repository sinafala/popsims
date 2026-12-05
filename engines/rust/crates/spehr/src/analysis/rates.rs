//! The rate tables (spec 4.5, 4.6): births, deaths and observed person-years by period, sex and
//! age group; events of each kind over the same person-years.

use std::collections::BTreeMap;

use super::db::{Codes, Inf, Role};
use super::events::{DeathKinds, EventTexts, OtherPersons};
use super::exposure::{Cells, Grid, add};
use super::hiv::Mothers;
use super::intervals::{InMigration, PersonIntervals};
use super::persons::Persons;
use crate::schema::{C_BIRTH, C_DEATH};

/// A rate per 1,000, missing when the denominator is 0 [Q8].
pub fn per_1000(n: f64, py: f64) -> Option<f64> {
    (py != 0.0).then(|| n / py * 1000.0)
}

/// A proportion, missing when the denominator is 0 (the prevalences, spec 4.7).
pub fn ratio(n: f64, d: f64) -> Option<f64> {
    (d != 0.0).then(|| n / d)
}

/// Observed person-time by cell in seconds (spec 2.7): every observed interval of a person in P.
pub fn observed_seconds(grid: &Grid, persons: &Persons, pint: &PersonIntervals) -> Cells<i64> {
    let mut secs = Cells::new(grid);
    for r in &pint.rows {
        let p = &persons.rows[r.p];
        add(grid, &mut secs, p.sex_ix, (r.start, r.stop), p.dob, p.dod);
    }
    secs
}

/// Counted influences of one concept by cell (spec 4.5) [Q5, Q6]: each influence of `concept`
/// on a person in P whose time lies in one of the person's observed intervals, ends included,
/// placed by its time and the person's age and sex. With "Birth", births to mothers fall in
/// women's rows and to fathers in men's.
pub fn concept_counts(
    grid: &Grid,
    codes: &Codes,
    inf: &[Inf],
    persons: &Persons,
    pint: &PersonIntervals,
    concept: i64,
) -> Cells<i64> {
    let mut c = Cells::new(grid);
    for r in inf {
        if codes.itypes[r.itype as usize].kind != Some(concept) {
            continue;
        }
        let Some(p) = persons.get(r.state) else {
            continue;
        };
        if pint.covers(r.state, r.ts) {
            let p = &persons.rows[p];
            grid.place(r.ts, p.dob, |q, a| *c.get_mut(q, p.sex_ix, a) += 1);
        }
    }
    c
}

/// `Births_Observed` by cell (spec 4.5) [Q5].
pub fn birth_counts(
    grid: &Grid,
    codes: &Codes,
    inf: &[Inf],
    persons: &Persons,
    pint: &PersonIntervals,
) -> Cells<i64> {
    concept_counts(grid, codes, inf, persons, pint, C_BIRTH)
}

/// `Deaths_Observed` by cell (spec 4.5) [Q6].
pub fn death_counts(
    grid: &Grid,
    codes: &Codes,
    inf: &[Inf],
    persons: &Persons,
    pint: &PersonIntervals,
) -> Cells<i64> {
    concept_counts(grid, codes, inf, persons, pint, C_DEATH)
}

/// What the event counts read.
pub struct EventInput<'a> {
    /// The grid.
    pub grid: &'a Grid,
    /// The codes.
    pub codes: &'a Codes,
    /// The influence rows.
    pub inf: &'a [Inf],
    /// P.
    pub persons: &'a Persons,
    /// The persons' intervals.
    pub pint: &'a PersonIntervals,
    /// The in-migrations, attached to their intervals.
    pub moves: &'a [InMigration],
    /// The events' texts.
    pub texts: &'a EventTexts,
    /// The death kinds.
    pub deaths: &'a DeathKinds,
    /// The other person of each influence.
    pub others: &'a OtherPersons,
    /// The persons' mothers.
    pub mothers: &'a Mothers,
}

/// Counted events by kind label and cell (spec 4.6), every kind listed [Q22]: every concept with
/// `In_Event_Rates` and every death kind, with zeros. An in-migration counts at its first
/// observation [Q1]; any other influence with a kind if its time lies in one of the person's
/// observed intervals, ends included [Q21]; a counted death also under its death kinds.
/// "HIV infection" leaves out mother-to-child infections, which incidence reports apart (Sam,
/// 2026-12-04).
pub fn event_counts(x: &EventInput) -> BTreeMap<String, Cells<i64>> {
    let mut counts: BTreeMap<String, Cells<i64>> = x
        .codes
        .kind_names
        .values()
        .chain(&x.deaths.labels)
        .map(|k| (k.clone(), Cells::new(x.grid)))
        .collect();
    let mut place = |label: &str, t, p: usize| {
        let p = &x.persons.rows[p];
        if let Some(c) = counts.get_mut(label) {
            x.grid
                .place(t, p.dob, |q, a| *c.get_mut(q, p.sex_ix, a) += 1);
        }
    };
    for m in x.moves {
        let r = &x.inf[m.inf as usize];
        if let (Some(kind), Some(p)) = (
            x.codes.itypes[r.itype as usize].kind,
            x.persons.get(r.state),
        ) {
            place(&x.codes.kind_names[&kind], m.observed, p);
        }
    }
    for r in x.inf {
        let it = &x.codes.itypes[r.itype as usize];
        let (Some(kind), Some(p)) = (it.kind, x.persons.get(r.state)) else {
            continue;
        };
        if it.role == Role::MoveIn
            || !x.pint.covers(r.state, r.ts)
            || x.mothers.transmitted(x.codes, x.others, r)
        {
            continue;
        }
        place(&x.codes.kind_names[&kind], r.ts, p);
        if kind == C_DEATH {
            for label in DeathKinds::of(x.deaths.va, x.texts, r.event as usize) {
                place(&label, r.ts, p);
            }
        }
    }
    counts
}
