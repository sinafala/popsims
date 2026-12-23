//! Population structure (spec 4.14–4.16; `docs/design/structure.md`): who is counted on each
//! period's first instant, by sex and age; households by size; and the persons by where their
//! mother is. The SQL equivalents are in `spehr_sql.py` (`tmp_Counted`, `tmp_Counted_Households`,
//! `A_Time_Sex_Age_Population`, `A_Time_Household_Sizes`, `A_Time_Age_Mothers`), kept equal by test.

use std::collections::{BTreeMap, HashSet};

use super::db::{Codes, Database, IdIndex, IdMap, Inf, Role};
use super::exposure::{Cells, Grid};
use super::hiv::Mothers;
use super::intervals::{Interval, PersonIntervals};
use super::params::Params;
use super::persons::{PRow, Persons};
use super::time::Ts;
use crate::schema::{ST_HOUSEHOLD, ST_UNION};

/// The marital statuses (spec 4.18), in byte order.
pub const MARITAL: [&str; 4] = [
    "formerly married",
    "married, 1 spouse",
    "married, 2+ spouses",
    "never married",
];

/// Membership types of a marriage's partners: wife (2) and husband (3); an affair partner is 4.
const MARRIED: [i64; 2] = [2, 3];

/// Where a counted person's mother is (spec 4.16), in the table's column order.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Mother {
    /// Counted at the instant, in the same household.
    Here = 0,
    /// Alive, not in the same household (or not observed).
    Elsewhere = 1,
    /// Dead at the instant (DOD ≤ the instant; for a mother not in P, the earliest "Mother's
    /// death" influence on the person).
    Dead = 2,
    /// No mother in P recorded, and no death of one.
    Unknown = 3,
}

/// The structure of each period, in the parameters' order of periods.
#[derive(Clone, Debug)]
pub struct Structure {
    /// 4.14: the persons counted at each period's start, by (period, sex, age group).
    pub population: Cells<i64>,
    /// 4.15: by period, the number of households of each size.
    pub households: Vec<BTreeMap<i64, i64>>,
    /// 4.16: by period and age group (parameters' order): the persons counted, then by
    /// [`Mother`].
    pub mothers: Vec<Vec<[i64; 5]>>,
    /// 4.18: the persons counted, by (period, sex, age group), one for each of [`MARITAL`].
    pub marital: Vec<Cells<i64>>,
}

/// Whether person `p` is counted at `s`: a DOB, alive (no DOD, or DOD > `s`), and observed at
/// `s` (an interval with Start ≤ `s` < Stop: half-open, so no one counts twice where intervals
/// meet, and a zero-length interval counts no one).
fn counted(p: &PRow, pint: &PersonIntervals, s: Ts) -> bool {
    p.dob.is_some()
        && p.dod.is_none_or(|d| d > s)
        && pint.of(p.id).iter().any(|iv| iv.start <= s && s < iv.stop)
}

/// The structure of `db` (spec 4.14–4.16).
#[allow(clippy::too_many_arguments)]
pub fn structure(
    db: &Database,
    codes: &Codes,
    inf: &[Inf],
    persons: &Persons,
    pint: &PersonIntervals,
    observed: &[Interval],
    grid: &Grid,
    params: &Params,
    mothers: &Mothers,
) -> Structure {
    // the lives of states: the earliest Start, the latest Stop (as DOB and DOD, spec 2.5)
    let mut start: IdMap<Ts> = IdMap::default();
    let mut stop: IdMap<Ts> = IdMap::default();
    // the death of a person's mother who is not in the record, the earliest if several
    let mut lost: IdMap<Ts> = IdMap::default();
    for r in inf {
        let it = &codes.itypes[r.itype as usize];
        if it.role == Role::MotherDies {
            let e = lost.entry(r.state).or_insert(r.ts);
            *e = (*e).min(r.ts);
        }
        if it.starts {
            let e = start.entry(r.state).or_insert(r.ts);
            *e = (*e).min(r.ts);
        }
        if it.stops {
            let e = stop.entry(r.state).or_insert(r.ts);
            *e = (*e).max(r.ts);
        }
    }
    // the states' observed intervals (4.1): a residence the HDSS observed is current only within
    // one (the observed database's residences have no starts or stops, the truth's no observation)
    let mut seen_at: IdMap<Vec<(Ts, Ts)>> = IdMap::default();
    for iv in observed {
        seen_at
            .entry(iv.state)
            .or_default()
            .push((iv.start, iv.stop));
    }
    // a state current at s: its life covers s, and if observed, an observed interval does;
    // with when it began (its start, else its covering interval's), for ties
    let current = |state: i64, s: Ts| -> Option<Option<Ts>> {
        let life =
            start.get(&state).is_none_or(|&b| b <= s) && stop.get(&state).is_none_or(|&e| e > s);
        let cover = seen_at
            .get(&state)
            .map(|v| v.iter().find(|&&(a, b)| a <= s && s < b));
        let begun = match cover {
            None => start.get(&state).copied(),
            Some(None) => return None, // observed, but not at s
            Some(Some(&(a, _))) => start.get(&state).copied().or(Some(a)),
        };
        life.then_some(begun)
    };
    // each person's marriages: unions in which they are a wife or a husband, distinct
    let mut marriages: IdMap<Vec<i64>> = IdMap::default();
    // each person's residences: memberships of household states, distinct
    let states = IdIndex::new(&db.states.id);
    let m = &db.memberships;
    let mut seen: HashSet<(i64, i64, i64)> = HashSet::new();
    let mut residences: IdMap<Vec<(i64, i64)>> = IdMap::default(); // person -> (residence, household)
    for k in 0..m.collection.len() {
        let household = states
            .get(m.collection[k])
            .is_some_and(|i| db.states.type_id[i] == ST_HOUSEHOLD);
        if household
            && persons.get(m.member[k]).is_some()
            && seen.insert((m.collection[k], m.membership[k], m.member[k]))
        {
            residences
                .entry(m.member[k])
                .or_default()
                .push((m.membership[k], m.collection[k]));
        }
        let union = states
            .get(m.collection[k])
            .is_some_and(|i| db.states.type_id[i] == ST_UNION);
        if union && MARRIED.contains(&m.type_id[k]) && persons.get(m.member[k]).is_some() {
            marriages
                .entry(m.member[k])
                .or_default()
                .push(m.collection[k]);
        }
    }
    for v in marriages.values_mut() {
        v.sort_unstable();
        v.dedup();
    }
    let n_ages = params.ages.len();
    let mut out = Structure {
        population: Cells::new(grid),
        households: vec![BTreeMap::new(); params.periods.len()],
        mothers: vec![vec![[0; 5]; n_ages]; params.periods.len()],
        marital: (0..MARITAL.len()).map(|_| Cells::new(grid)).collect(),
    };
    for (p, period) in params.periods.iter().enumerate() {
        let s = period.start;
        // the persons counted at s, and the household each lives in then: of their residences
        // current at s (begun by s, or before the record, and not stopped; and, if observed,
        // within an observed interval, Start <= s < Stop), the latest begun (its start, else
        // its observed interval's), then the smallest
        let mut here: IdMap<Option<i64>> = IdMap::default();
        for row in persons.rows.iter().filter(|r| counted(r, pint, s)) {
            let household = residences
                .get(&row.id)
                .into_iter()
                .flatten()
                .filter_map(|&(res, h)| {
                    current(res, s).map(|begun| (begun.unwrap_or(i64::MIN), -res, h))
                })
                .max()
                .map(|(_, _, h)| h);
            here.insert(row.id, household);
            // 4.18: married to 2+ or to 1 now; formerly (a marriage begun by s); never
            let own = marriages.get(&row.id).map_or(&[][..], |v| &v[..]);
            let now = own.iter().filter(|&&u| current(u, s).is_some()).count();
            let ever = own.iter().any(|u| start.get(u).is_none_or(|&b| b <= s));
            let status = match (now, ever) {
                (2.., _) => 2,
                (1, _) => 1,
                (0, true) => 0,
                (0, false) => 3,
            };
            grid.place(s, row.dob, |q, a| {
                if q == p {
                    *out.population.get_mut(p, row.sex_ix, a) += 1;
                    *out.marital[status].get_mut(p, row.sex_ix, a) += 1;
                }
            });
        }
        // 4.15: households by size
        let mut size: IdMap<i64> = IdMap::default();
        for h in here.values().flatten() {
            *size.entry(*h).or_insert(0) += 1;
        }
        for &n in size.values() {
            *out.households[p].entry(n).or_insert(0) += 1;
        }
        // 4.16: the counted, by their mother
        for row in persons.rows.iter() {
            let Some(&household) = here.get(&row.id) else {
                continue;
            };
            let mother = match mothers
                .get(row.id)
                .and_then(|m| persons.get(m).map(|i| (m, i)))
            {
                None => match lost.get(&row.id) {
                    None => Mother::Unknown,
                    Some(&d) if d <= s => Mother::Dead,
                    Some(_) => Mother::Elsewhere,
                },
                Some((_, i)) if persons.rows[i].dod.is_some_and(|d| d <= s) => Mother::Dead,
                Some((m, _)) => match (here.get(&m), household) {
                    (Some(Some(hm)), Some(hc)) if *hm == hc => Mother::Here,
                    _ => Mother::Elsewhere,
                },
            };
            grid.place(s, row.dob, |q, a| {
                if q == p {
                    let c = &mut out.mothers[p][a];
                    c[0] += 1;
                    c[1 + mother as usize] += 1;
                }
            });
        }
    }
    out
}
