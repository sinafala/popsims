//! Events on persons (spec 2.8, 4.4): the events' texts, the death kinds, the other person in
//! an event, and the observed event histories.

use std::collections::HashMap;

use super::Strings;
use super::Sym;
use super::db::{Codes, Database, IdIndex, Inf, Role};
use super::intervals::{InMigration, ObservedInterval, PersonIntervals, Timelines};
use super::persons::Persons;
use super::time::Ts;
use crate::schema::{AT_CAUSE, AT_RESULT, AT_VA, O_START, O_STOP, O_STOPSTART};

// ---------------------------------------------------------------------------------- texts

/// What the analyses read from each event's `Event_Texts` rows (spec 2.8), by event row.
#[derive(Clone, Debug, Default)]
pub struct EventTexts {
    /// `Detail`: "⟨Attribute_Name⟩: ⟨Event_Text⟩" joined with "; ", by `Attribute_Type_ID`,
    /// then text [Q19]; missing if none.
    pub detail: Vec<Option<Sym>>,
    /// The greatest "Cause of death" text.
    pub cause: Vec<Option<String>>,
    /// The greatest "VA cause" text.
    pub va: Vec<Option<String>>,
    /// The greatest "HIV test result" text.
    pub result: Vec<Option<String>>,
}

fn greatest(slot: &mut Option<String>, v: &str) {
    if slot.as_deref().is_none_or(|s| v > s) {
        *slot = Some(v.to_string());
    }
}

impl EventTexts {
    /// The texts of every event in `db` (rows whose event is unknown are left out).
    pub fn build(db: &Database, codes: &Codes, events: &IdIndex, strings: &mut Strings) -> Self {
        let n = db.events.id.len();
        let x = &db.event_texts;
        let mut t = EventTexts {
            detail: vec![None; n],
            cause: vec![None; n],
            va: vec![None; n],
            result: vec![None; n],
        };
        let mut rows: Vec<(usize, i64, &str)> = (0..x.event.len())
            .filter_map(|k| {
                let e = events.get(x.event[k])?;
                Some((e, x.attribute[k], x.value[k].as_deref()?))
            })
            .collect();
        rows.sort_unstable();
        let mut buf = String::new();
        for g in rows.chunk_by(|a, b| a.0 == b.0) {
            let e = g[0].0;
            buf.clear();
            for &(_, attr, v) in g {
                match attr {
                    AT_CAUSE => greatest(&mut t.cause[e], v),
                    AT_VA => greatest(&mut t.va[e], v),
                    AT_RESULT => greatest(&mut t.result[e], v),
                    _ => {}
                }
                // the attribute's name, by an inner join
                if let Some(name) = codes.attribute_names.get(&attr) {
                    if !buf.is_empty() {
                        buf.push_str("; ");
                    }
                    buf.push_str(name);
                    buf.push_str(": ");
                    buf.push_str(v);
                }
            }
            if !buf.is_empty() {
                t.detail[e] = Some(strings.intern(&buf));
            }
        }
        t
    }
}

// ---------------------------------------------------------------------------------- kinds

// An influence's event kind is the analysis concept with `In_Event_Rates` its type belongs to
// (`Codes::itypes[..].kind`, the concept's ID; `Codes::kind_names`, its name): a birth counts
// for the mother and for the father, as both roles' types (70, 71) are in the concept "Birth",
// and a conception for the woman only (76).

/// The death kinds of a database (spec 4.6) [Q15, Q22], from the deaths of persons in P
/// (observed or not): "Death: ⟨Cause⟩" for each cause recorded; and, if any death has a "VA
/// cause", "Death (VA): ⟨VA⟩" for each one and "Death (VA): no VA".
#[derive(Clone, Debug, Default)]
pub struct DeathKinds {
    /// Whether the database records verbal autopsies.
    pub va: bool,
    /// The labels, distinct.
    pub labels: Vec<String>,
}

impl DeathKinds {
    /// From the influence rows.
    pub fn build(codes: &Codes, inf: &[Inf], persons: &Persons, texts: &EventTexts) -> Self {
        let deaths: Vec<usize> = inf
            .iter()
            .filter(|r| {
                codes.itypes[r.itype as usize].kind == Some(crate::schema::C_DEATH)
                    && persons.get(r.state).is_some()
            })
            .map(|r| r.event as usize)
            .collect();
        let va = deaths.iter().any(|&e| texts.va[e].is_some());
        let mut labels: Vec<String> = Vec::new();
        for &e in &deaths {
            labels.extend(Self::of(va, texts, e));
        }
        if va {
            labels.push("Death (VA): no VA".to_string());
        }
        labels.sort_unstable();
        labels.dedup();
        DeathKinds { va, labels }
    }

    /// The extra kinds a death in event row `event` gives.
    pub fn of(va: bool, texts: &EventTexts, event: usize) -> Vec<String> {
        let mut out = Vec::new();
        if let Some(c) = &texts.cause[event] {
            out.push(format!("Death: {c}"));
        }
        if va {
            out.push(format!(
                "Death (VA): {}",
                texts.va[event].as_deref().unwrap_or("no VA")
            ));
        }
        out
    }
}

// ---------------------------------------------------------------------------------- others

/// The other person of each influence (spec 4.4) [Q9]: the person with the counterpart
/// influence in the same event (`Counterpart_Influence_Type_ID`), the smallest `State_ID` if
/// there are several (twins); none where the influence type has no counterpart.
#[derive(Clone, Debug)]
pub struct OtherPersons {
    /// The two smallest states of each (event row, influence type ID).
    two: HashMap<(u32, i64), (i64, i64)>,
    /// The counterpart type of each influence type, by its index in `Codes::itypes`.
    counterpart: Vec<Option<i64>>,
}

const NOBODY: i64 = i64::MAX;

impl OtherPersons {
    /// From the influence rows.
    pub fn build(codes: &Codes, inf: &[Inf]) -> Self {
        let mut two: HashMap<(u32, i64), (i64, i64)> = HashMap::new();
        for r in inf {
            let t = two
                .entry((r.event, codes.itypes[r.itype as usize].id))
                .or_insert((NOBODY, NOBODY));
            let s = r.state;
            if s < t.0 {
                *t = (s, t.0);
            } else if s > t.0 && s < t.1 {
                t.1 = s;
            }
        }
        let counterpart = codes.itypes.iter().map(|t| t.counterpart).collect();
        OtherPersons { two, counterpart }
    }

    /// `Other_Person_ID` of `person`'s influence of type `itype` (its index in
    /// `Codes::itypes`) in the event in row `event`.
    pub fn of(&self, event: usize, person: i64, itype: u32) -> Option<i64> {
        let c = self.counterpart[itype as usize]?;
        let &(a, b) = self.two.get(&(event as u32, c))?;
        let o = if a != person { a } else { b };
        (o != NOBODY).then_some(o)
    }
}

// ---------------------------------------------------------------------------------- 4.4

/// A row of `A_Observed_Event_Histories`.
#[derive(Clone, Copy, Debug)]
pub struct HistoryRow {
    /// The interval's row in [`ObservedInterval`]s.
    pub interval: usize,
    /// The influence row.
    pub inf: u32,
    /// `Seq`.
    pub seq: i64,
    /// `In_Interval`.
    pub in_interval: bool,
    /// `Starts_Interval`.
    pub starts: bool,
    /// `Stops_Interval`.
    pub stops: bool,
}

/// What the histories read.
pub struct HistoryInput<'a> {
    /// The database.
    pub db: &'a Database,
    /// Its codes.
    pub codes: &'a Codes,
    /// The influence rows.
    pub inf: &'a [Inf],
    /// Their timelines.
    pub timelines: &'a Timelines,
    /// The persons' intervals (4.2).
    pub pint: &'a PersonIntervals,
    /// The typed intervals (4.3), one per row of 4.2.
    pub observed: &'a [ObservedInterval],
    /// The in-migrations, attached to their intervals.
    pub moves: &'a [InMigration],
}

/// Each influence type's rank among the influence names in byte order (then ID), by its index
/// in `Codes::itypes`, so that `Seq`'s order (4.4) [Q19] compares integers.
pub fn name_ranks(codes: &Codes) -> Vec<u32> {
    let mut by_name: Vec<usize> = (0..codes.itypes.len()).collect();
    by_name.sort_by(|&a, &b| {
        let (a, b) = (&codes.itypes[a], &codes.itypes[b]);
        (a.name.as_bytes(), a.id).cmp(&(b.name.as_bytes(), b.id))
    });
    let mut rank = vec![0u32; by_name.len()];
    for (r, &k) in by_name.iter().enumerate() {
        rank[k] = r as u32;
    }
    rank
}

/// `Starts_Interval` (spec 4.4) [Q24]: at the interval's start, with observation action Start
/// or Stop-Start.
pub fn starts_interval(t: Ts, start: Ts, action: i64) -> bool {
    t == start && (action == O_START || action == O_STOPSTART)
}

/// `Stops_Interval`: at the interval's stop, with observation action Stop-Start or Stop.
pub fn stops_interval(t: Ts, stop: Ts, action: i64) -> bool {
    t == stop && (action == O_STOPSTART || action == O_STOP)
}

/// The histories (spec 4.4): for each interval [S, E] of a person, each influence on that
/// person with S ≤ t ≤ E other than an in-migration, and the in-migrations attached to the
/// interval [Q1, Q23]; numbered by time, event ID, influence name in byte order, influence
/// type ID and observation action ID [Q19]; in order of person, interval and Seq.
pub fn histories(x: &HistoryInput) -> Vec<HistoryRow> {
    let rank = name_ranks(x.codes);
    let mut moves: Vec<Vec<u32>> = vec![Vec::new(); x.pint.rows.len()];
    for m in x.moves {
        moves[m.interval].push(m.inf);
    }
    let mut out = Vec::new();
    let mut rows: Vec<(Ts, i64, u32, i64, u32)> = Vec::new();
    for (k, ob) in x.observed.iter().enumerate() {
        let r = x.pint.rows[ob.pi];
        let (id, s, e) = (r.id, r.start, r.stop);
        rows.clear();
        let key = |i: u32| {
            let f = &x.inf[i as usize];
            (
                f.ts,
                x.db.events.id[f.event as usize],
                rank[f.itype as usize],
                f.action,
                i,
            )
        };
        for &i in x.timelines.between(id, s, e) {
            if x.codes.itypes[x.inf[i as usize].itype as usize].role != Role::MoveIn {
                rows.push(key(i));
            }
        }
        rows.extend(moves[ob.pi].iter().map(|&i| key(i)));
        rows.sort_unstable();
        for (seq, &(ts, .., action, i)) in rows.iter().enumerate() {
            out.push(HistoryRow {
                interval: k,
                inf: i,
                seq: seq as i64 + 1,
                in_interval: ts >= s,
                starts: starts_interval(ts, s, action),
                stops: stops_interval(ts, e, action),
            });
        }
    }
    out
}
