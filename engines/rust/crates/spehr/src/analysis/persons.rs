//! Persons and their vital dates (spec section 2.5): the set **P**, the sex labels, DOB, DOD and
//! the simulation key.
//!
//! **One value per attribute** [Q16]: a state may have several rows of one attribute (SPEHR
//! records each value with the event that observed it). The analyses use one, the latest by
//! observation: the row whose recording event (`Observation_Event_ID`) is latest, then the
//! greatest `Observation_Event_ID`, then the greatest value; a missing recording event or value
//! counts as earliest.

use super::db::{Codes, Database, IdIndex, IdMap, Inf};
use super::time::{Ts, to_second};
use super::{Strings, Sym};
use crate::schema::{AT_KEY, AT_NAME, AT_SEX, ST_PERSON};

/// The sex labels (spec 2.5).
pub const FEMALE: &str = "Female";
/// See [`FEMALE`].
pub const MALE: &str = "Male";
/// Any `State_Number` other than 0 or 1.
pub const OTHER_SEX: &str = "?";

/// The label of a "Person sex" value.
pub fn sex_label(v: i64) -> &'static str {
    match v {
        0 => FEMALE,
        1 => MALE,
        _ => OTHER_SEX,
    }
}

/// A person in P.
#[derive(Clone, Copy, Debug)]
pub struct PRow {
    /// `State_ID`.
    pub id: i64,
    /// `Person_Name`.
    pub name: Option<Sym>,
    /// `Person_Sex`.
    pub sex: Sym,
    /// The sex's position in [`Persons::sexes`] (the grids' order).
    pub sex_ix: usize,
    /// `DOB`.
    pub dob: Option<Ts>,
    /// `DOD`.
    pub dod: Option<Ts>,
    /// `Person_Key`: the "Person key" value.
    pub key: Option<i64>,
}

/// P and the sexes.
#[derive(Clone, Debug, Default)]
pub struct Persons {
    /// The persons of P, by `State_ID`.
    pub rows: Vec<PRow>,
    index: IdMap<usize>,
    /// The sex labels of every state with a "Person sex" row, distinct, in byte order (the
    /// grids' order, spec 2.9).
    pub sexes: Vec<Sym>,
}

/// The latest value of each state's rows of one attribute [Q16]: `rows` gives, for each row of
/// the attribute, (state, recording event, value).
fn latest<V: Ord + Clone>(
    rows: impl Iterator<Item = (i64, Option<i64>, V)>,
    recorded: impl Fn(Option<i64>) -> Option<Ts>,
) -> IdMap<V> {
    let mut best: IdMap<(Option<Ts>, Option<i64>, V)> = IdMap::default();
    for (state, oe, v) in rows {
        let key = (recorded(oe), oe, v);
        match best.get_mut(&state) {
            Some(b) if *b >= key => {}
            Some(b) => *b = key,
            None => {
                best.insert(state, key);
            }
        }
    }
    best.into_iter().map(|(s, (_, _, v))| (s, v)).collect()
}

impl Persons {
    /// P from the attribute rows and the influence rows (for DOB and DOD): the states with a
    /// "Person name" and a "Person sex" row (each matched on the row's own state type and
    /// attribute), one value each [Q16].
    pub fn build(
        db: &Database,
        codes: &Codes,
        events: &IdIndex,
        inf: &[Inf],
        strings: &mut Strings,
    ) -> Persons {
        let recorded = |oe: Option<i64>| {
            oe.and_then(|e| events.get(e))
                .and_then(|k| db.events.timestamp[k])
                .map(to_second)
        };
        let t = &db.state_texts;
        let names = latest(
            (0..t.state.len())
                .filter(|&k| (t.state_type[k], t.attribute[k]) == (ST_PERSON, AT_NAME))
                .map(|k| (t.state[k], t.obs_event[k], t.value[k].clone())),
            recorded,
        );
        let n = &db.state_numbers;
        let numbers = |attribute: i64| {
            latest(
                (0..n.state.len())
                    .filter(|&k| (n.state_type[k], n.attribute[k]) == (ST_PERSON, attribute))
                    .map(|k| (n.state[k], n.obs_event[k], n.value[k])),
                recorded,
            )
        };
        let sex_values = numbers(AT_SEX);
        let keys = numbers(AT_KEY);
        // the sex labels of every state with a sex row, in byte order
        let mut labels: Vec<&'static str> = sex_values.values().map(|&v| sex_label(v)).collect();
        labels.sort_unstable();
        labels.dedup();
        let sexes: Vec<Sym> = labels.iter().map(|l| strings.intern(l)).collect();
        // DOB: the earliest event starting the state; DOD: the latest stopping it
        let mut dob: IdMap<Ts> = IdMap::default();
        let mut dod: IdMap<Ts> = IdMap::default();
        for r in inf {
            let it = &codes.itypes[r.itype as usize];
            if it.starts {
                let e = dob.entry(r.state).or_insert(r.ts);
                *e = (*e).min(r.ts);
            }
            if it.stops {
                let e = dod.entry(r.state).or_insert(r.ts);
                *e = (*e).max(r.ts);
            }
        }
        let mut ids: Vec<i64> = names
            .keys()
            .filter(|s| sex_values.contains_key(s))
            .copied()
            .collect();
        ids.sort_unstable();
        let mut rows = Vec::with_capacity(ids.len());
        let mut index = IdMap::with_capacity_and_hasher(ids.len(), Default::default());
        for id in ids {
            let label = sex_label(sex_values[&id]);
            index.insert(id, rows.len());
            rows.push(PRow {
                id,
                name: names[&id].as_deref().map(|v| strings.intern(v)),
                sex: strings.intern(label),
                sex_ix: labels.binary_search(&label).unwrap_or(0),
                dob: dob.get(&id).copied(),
                dod: dod.get(&id).copied(),
                key: keys.get(&id).copied(),
            });
        }
        Persons { rows, index, sexes }
    }

    /// The position in [`Persons::rows`] of `state`, if it is a person in P.
    pub fn get(&self, state: i64) -> Option<usize> {
        self.index.get(&state).copied()
    }
}
