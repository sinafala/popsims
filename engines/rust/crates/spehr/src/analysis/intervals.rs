//! Observed intervals (spec 2.6, 4.1–4.3): the observation of every state, the persons'
//! intervals, the in-migrations each interval begins with, and how each interval began and
//! ended.

use super::Sym;
use super::db::{Codes, Database, IdMap, Inf, Role};
use super::events::OtherPersons;
use super::persons::Persons;
use super::time::{Ts, year_one, years_between};
use crate::schema::{ET_END, ET_INITIATE, O_START, O_STOP, O_STOPSTART};

// ---------------------------------------------------------------------------------- timelines

/// The influence rows by state, and within a state in the order observation reads them (spec
/// 2.6) [Q11]: by time, then `Event_ID`, then `Observation_Action_ID`, then table order.
#[derive(Clone, Debug, Default)]
pub struct Timelines {
    order: Vec<u32>,
    ts: Vec<Ts>,
    ranges: IdMap<(usize, usize)>,
}

impl Timelines {
    /// The timelines of `inf`.
    pub fn new(db: &Database, inf: &[Inf]) -> Timelines {
        let mut order: Vec<u32> = (0..inf.len() as u32).collect();
        order.sort_by_key(|&k| {
            let r = &inf[k as usize];
            (r.state, r.ts, db.events.id[r.event as usize], r.action, k)
        });
        let ts: Vec<Ts> = order.iter().map(|&k| inf[k as usize].ts).collect();
        let mut ranges = IdMap::default();
        let mut a = 0;
        while a < order.len() {
            let s = inf[order[a] as usize].state;
            let mut b = a + 1;
            while b < order.len() && inf[order[b] as usize].state == s {
                b += 1;
            }
            ranges.insert(s, (a, b));
            a = b;
        }
        Timelines { order, ts, ranges }
    }

    /// The rows on `state` with `lo ≤ ts ≤ hi`, in order (indices into the rows).
    pub fn between(&self, state: i64, lo: Ts, hi: Ts) -> &[u32] {
        let Some(&(a, b)) = self.ranges.get(&state) else {
            return &[];
        };
        let ts = &self.ts[a..b];
        let i = ts.partition_point(|&t| t < lo);
        let j = ts.partition_point(|&t| t <= hi);
        if i >= j {
            &[]
        } else {
            &self.order[a + i..a + j]
        }
    }

    /// The rows on `state` at instant `t`.
    pub fn at(&self, state: i64, t: Ts) -> &[u32] {
        self.between(state, t, t)
    }

    /// Every row on `state`, in order.
    pub fn of(&self, state: i64) -> &[u32] {
        match self.ranges.get(&state) {
            Some(&(a, b)) => &self.order[a..b],
            None => &[],
        }
    }
}

// ---------------------------------------------------------------------------------- 4.1

/// An observed interval of a state (`A_State_Coalesced_Observed_Intervals`), [`start`, `stop`]
/// with `start ≤ stop`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Interval {
    /// `State_ID`.
    pub state: i64,
    /// `Start`.
    pub start: Ts,
    /// `Stop`.
    pub stop: Ts,
}

/// The observed intervals of every state (spec 2.6) [Q10, Q11], by `State_ID`, `Start` and
/// `Stop`. A state's rows with observation action Start, Stop-Start or Stop are read one by one
/// in their order (time, event, action; [`Timelines`]), so actions at the same instant keep
/// their order:
///
/// - **Start** opens an interval at its time; if one is open, that one first ends at its last
///   observation (the time between is not observed);
/// - **Stop-Start** continues an open interval to its time, or opens one if none is open;
/// - **Stop** ends an open interval at its time (a Stop with none open does nothing);
/// - an interval still open after the last row ends at its last observation, so a lone
///   observation is the zero-length interval [t, t] [Q10].
///
/// Intervals are not merged: a return at the instant of leaving starts a new interval [Q11].
pub fn observe(inf: &[Inf], timelines: &Timelines) -> Vec<Interval> {
    let mut out = Vec::new();
    for (&state, &(a, b)) in &timelines.ranges {
        let mut open: Option<(Ts, Ts)> = None; // (start, last observation)
        for (&k, &t) in timelines.order[a..b].iter().zip(&timelines.ts[a..b]) {
            let action = inf[k as usize].action;
            if action == O_START {
                if let Some((s, last)) = open {
                    out.push(Interval {
                        state,
                        start: s,
                        stop: last,
                    });
                }
                open = Some((t, t));
            } else if action == O_STOPSTART {
                open = Some((open.map_or(t, |(s, _)| s), t));
            } else if action == O_STOP {
                if let Some((s, _)) = open.take() {
                    out.push(Interval {
                        state,
                        start: s,
                        stop: t,
                    });
                }
            }
        }
        if let Some((s, last)) = open {
            out.push(Interval {
                state,
                start: s,
                stop: last,
            });
        }
    }
    out.sort_unstable_by_key(|i| (i.state, i.start, i.stop));
    out
}

// ---------------------------------------------------------------------------------- 4.2

/// A row of `A_Person_Name_Sex_Observed_Intervals`: an observed interval of a person in P.
#[derive(Clone, Copy, Debug)]
pub struct PersonInterval {
    /// The person's position in [`Persons::rows`].
    pub p: usize,
    /// `Person_ID`.
    pub id: i64,
    /// `Start`.
    pub start: Ts,
    /// `Stop`.
    pub stop: Ts,
}

/// The persons' observed intervals, by `Person_ID`, `Start` and `Stop`.
#[derive(Clone, Debug, Default)]
pub struct PersonIntervals {
    /// The rows.
    pub rows: Vec<PersonInterval>,
    ranges: IdMap<(usize, usize)>,
}

impl PersonIntervals {
    /// The intervals of the states in P (spec 4.2).
    pub fn new(intervals: &[Interval], persons: &Persons) -> PersonIntervals {
        let mut rows = Vec::new();
        let mut ranges = IdMap::default();
        for g in intervals.chunk_by(|a, b| a.state == b.state) {
            let Some(p) = persons.get(g[0].state) else {
                continue;
            };
            let first = rows.len();
            rows.extend(g.iter().map(|iv| PersonInterval {
                p,
                id: iv.state,
                start: iv.start,
                stop: iv.stop,
            }));
            ranges.insert(g[0].state, (first, rows.len()));
        }
        PersonIntervals { rows, ranges }
    }

    /// The positions in [`PersonIntervals::rows`] of `person`'s intervals.
    pub fn range(&self, person: i64) -> std::ops::Range<usize> {
        match self.ranges.get(&person) {
            Some(&(a, b)) => a..b,
            None => 0..0,
        }
    }

    /// The intervals of `person`, by `Start`.
    pub fn of(&self, person: i64) -> &[PersonInterval] {
        &self.rows[self.range(person)]
    }

    /// Whether `t` lies in one of `person`'s intervals, ends included (Start ≤ t ≤ Stop): the
    /// rule for counting an event (spec 2.8) [Q10, Q21].
    pub fn covers(&self, person: i64, t: Ts) -> bool {
        let iv = self.of(person);
        // intervals do not overlap, so the last one starting by t reaches furthest
        let k = iv.partition_point(|r| r.start <= t);
        k > 0 && t <= iv[k - 1].stop
    }
}

// ---------------------------------------------------------------------------------- in-migrations

/// An in-migration attached to the observed interval it leads into (spec 2.6) [Q1, Q23].
#[derive(Clone, Copy, Debug)]
pub struct InMigration {
    /// The interval: its position in [`PersonIntervals::rows`].
    pub interval: usize,
    /// The influence row.
    pub inf: u32,
    /// When it is observed: the move's time if it falls in the interval, else the interval's
    /// start (the first observation after the move) [Q1].
    pub observed: Ts,
}

/// The in-migrations (concept "In-migration") on persons in P, each attached to the person's
/// first interval that it precedes or falls in other than at its end: the first interval with
/// t ≤ Start or t < Stop. So a move between two intervals, or exactly at the end of the
/// earlier one, belongs to the later one [Q23]. A move after a person's last observation is
/// attached to nothing (never observed). In the influence rows' order.
pub fn attach_in_migrations(
    codes: &Codes,
    inf: &[Inf],
    persons: &Persons,
    pint: &PersonIntervals,
) -> Vec<InMigration> {
    let mut out = Vec::new();
    for (k, r) in inf.iter().enumerate() {
        if codes.itypes[r.itype as usize].role != Role::MoveIn || persons.get(r.state).is_none() {
            continue;
        }
        let range = pint.range(r.state);
        let iv = &pint.rows[range.clone()];
        let j = iv.partition_point(|x| !(r.ts <= x.start || r.ts < x.stop));
        if let Some(x) = iv.get(j) {
            out.push(InMigration {
                interval: range.start + j,
                inf: k as u32,
                observed: r.ts.max(x.start),
            });
        }
    }
    out
}

// ---------------------------------------------------------------------------------- 4.3

/// How an interval began (spec 4.3).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum StartType {
    /// "birth".
    Birth,
    /// "in-migration".
    InMigration,
    /// "first observation after in-migration".
    AfterInMigration,
    /// "enrollment".
    Enrollment,
    /// "first observation".
    FirstObservation,
}

impl StartType {
    /// The label.
    pub fn label(self) -> &'static str {
        match self {
            StartType::Birth => "birth",
            StartType::InMigration => "in-migration",
            StartType::AfterInMigration => "first observation after in-migration",
            StartType::Enrollment => "enrollment",
            StartType::FirstObservation => "first observation",
        }
    }
}

/// How an interval ended (spec 4.3).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum StopType {
    /// "death".
    Death,
    /// "out-migration".
    OutMigration,
    /// "end of record".
    EndOfRecord,
    /// "last observation".
    LastObservation,
}

impl StopType {
    /// The label.
    pub fn label(self) -> &'static str {
        match self {
            StopType::Death => "death",
            StopType::OutMigration => "out-migration",
            StopType::EndOfRecord => "end of record",
            StopType::LastObservation => "last observation",
        }
    }
}

/// What the interval typing reads.
pub struct Context<'a> {
    /// The database.
    pub db: &'a Database,
    /// Its codes.
    pub codes: &'a Codes,
    /// The influence rows.
    pub inf: &'a [Inf],
    /// Their timelines.
    pub timelines: &'a Timelines,
    /// The in-migrations, attached to their intervals.
    pub moves: &'a [InMigration],
    /// The other person of each influence (for `Mother_ID`).
    pub others: &'a OtherPersons,
}

impl Context<'_> {
    fn any(&self, rows: &[u32], f: impl Fn(&Inf) -> bool) -> bool {
        rows.iter().any(|&k| f(&self.inf[k as usize]))
    }

    fn role(&self, r: &Inf) -> Role {
        self.codes.itypes[r.itype as usize].role
    }

    fn event_type(&self, r: &Inf) -> i64 {
        self.db.events.type_id[r.event as usize]
    }
}

/// A row of `A_Observed_Intervals`.
#[derive(Clone, Copy, Debug)]
pub struct ObservedInterval {
    /// The row of `A_Person_Name_Sex_Observed_Intervals`.
    pub pi: usize,
    /// `Interval`: 1, 2, … by `Start` within the person.
    pub number: i64,
    /// The previous interval's `Stop`, 0001-01-01 for the first.
    pub prev_stop: Ts,
    /// `Start_Type`.
    pub start_type: StartType,
    /// `Stop_Type`.
    pub stop_type: StopType,
    /// `Mother_ID` (interval 1 only).
    pub mother: Option<i64>,
    /// `Years`.
    pub years: f64,
}

/// The persons' intervals numbered and typed (spec 4.3), one per row of `pint`, in its order.
///
/// - **Start_Type**, the first that holds: "birth" (a "Born" influence at Start); "in-migration"
///   (an in-migration attached to the interval, at Start); "first observation after
///   in-migration" (one attached before Start) [Q23]; "enrollment" (an influence from an
///   Initiate event at Start); "first observation".
/// - **Stop_Type**, the first that holds: "death" (Stop is DOD); "out-migration" (an
///   "Out-migration" influence at Stop); "end of record" (an influence from an End of record
///   event at Stop) [Q17]; "last observation".
/// - **Mother_ID**, on interval 1: the other person of the "Born" influence at its Start (the
///   counterpart, the mother) [Q5].
pub fn observed(cx: &Context, persons: &Persons, pint: &PersonIntervals) -> Vec<ObservedInterval> {
    let n = pint.rows.len();
    let (mut moved_at, mut moved_before) = (vec![false; n], vec![false; n]);
    for m in cx.moves {
        let t = cx.inf[m.inf as usize].ts;
        let s = pint.rows[m.interval].start;
        moved_at[m.interval] |= t == s;
        moved_before[m.interval] |= t < s;
    }
    let mut out = Vec::with_capacity(n);
    for (k, r) in pint.rows.iter().enumerate() {
        let first = k == 0 || pint.rows[k - 1].id != r.id;
        let (number, prev_stop) = match out.last() {
            Some(o) if !first => {
                let o: &ObservedInterval = o;
                (o.number + 1, pint.rows[k - 1].stop)
            }
            _ => (1, year_one()),
        };
        let at_start = cx.timelines.at(r.id, r.start);
        let born = |f: &Inf| cx.role(f) == Role::BirthStarts;
        let start_type = if cx.any(at_start, born) {
            StartType::Birth
        } else if moved_at[k] {
            StartType::InMigration
        } else if moved_before[k] {
            StartType::AfterInMigration
        } else if cx.any(at_start, |f| cx.event_type(f) == ET_INITIATE) {
            StartType::Enrollment
        } else {
            StartType::FirstObservation
        };
        let at_stop = cx.timelines.at(r.id, r.stop);
        let stop_type = if persons.rows[r.p].dod == Some(r.stop) {
            StopType::Death
        } else if cx.any(at_stop, |f| cx.role(f) == Role::MoveOut) {
            StopType::OutMigration
        } else if cx.any(at_stop, |f| cx.event_type(f) == ET_END) {
            StopType::EndOfRecord
        } else {
            StopType::LastObservation
        };
        let mother = if number == 1 {
            at_start
                .iter()
                .map(|&i| &cx.inf[i as usize])
                .filter(|f| born(f))
                .filter_map(|f| cx.others.of(f.event as usize, r.id, f.itype))
                .min()
        } else {
            None
        };
        out.push(ObservedInterval {
            pi: k,
            number,
            prev_stop,
            start_type,
            stop_type,
            mother,
            years: years_between(r.start, r.stop),
        });
    }
    out
}

/// Interns the labels of the start and stop types.
pub fn type_labels(strings: &mut super::Strings) -> (Vec<Sym>, Vec<Sym>) {
    use StartType::*;
    use StopType::*;
    let starts = [
        Birth,
        InMigration,
        AfterInMigration,
        Enrollment,
        FirstObservation,
    ]
    .map(|t| strings.intern(t.label()));
    let stops =
        [Death, OutMigration, EndOfRecord, LastObservation].map(|t| strings.intern(t.label()));
    (starts.to_vec(), stops.to_vec())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::analysis::db::Database;

    #[test]
    fn observation_in_action_order() {
        let (start, stop_start, stop, none) = (1, 2, 3, 4);
        let mut db = Database::from_tables(&crate::Tables::default());
        // one event per row, IDs in table order
        let rows: Vec<(i64, Ts, i64)> = vec![
            // state 1: Start, Stop-Start, (No change), Stop-Start, Stop → one interval
            (1, 10, start),
            (1, 20, stop_start),
            (1, 25, none),
            (1, 30, stop_start),
            (1, 40, stop),
            // state 2: Start, Start, Stop → [10, 10] and [20, 30] [Q10]; then Stop-Start after
            // a Stop opens a new interval
            (2, 10, start),
            (2, 20, start),
            (2, 30, stop),
            (2, 50, stop_start),
            (2, 60, stop),
            // state 3: one point only → [10, 10] [Q10]; state 4: Start and Stop at one instant
            (3, 10, start),
            (4, 10, start),
            (4, 10, stop),
            (4, 20, stop),
            // state 5: Stop then Start at one instant: two intervals [Q11]
            (5, 10, start),
            (5, 20, stop),
            (5, 20, start),
            (5, 30, stop),
            // state 6: a Stop with nothing open; open-ended after a Stop-Start
            (6, 5, stop),
            (6, 10, start),
            (6, 20, stop_start),
        ];
        let mut inf = Vec::new();
        for (k, &(state, ts, action)) in rows.iter().enumerate() {
            db.events.id.push(k as i64 + 1);
            inf.push(Inf {
                event: k as u32,
                state,
                itype: 0,
                action,
                ts,
            });
        }
        let iv: Vec<(i64, Ts, Ts)> = observe(&inf, &Timelines::new(&db, &inf))
            .iter()
            .map(|i| (i.state, i.start, i.stop))
            .collect();
        assert_eq!(
            iv,
            vec![
                (1, 10, 40),
                (2, 10, 10),
                (2, 20, 30),
                (2, 50, 60),
                (3, 10, 10),
                (4, 10, 10),
                (5, 10, 20),
                (5, 20, 30),
                (6, 10, 20),
            ]
        );
    }
}
