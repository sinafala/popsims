//! The observed event history (spec 4.19; `docs/design/observed-episodes.md`, Sam, 2026-12-05):
//! each observed interval (4.3) cut at every event of interest inside it, so that each row, an
//! **episode**, runs from one event to the next. From a truth database it is each person's whole
//! life within the record; from an observed database, what the HDSS saw.
//!
//! - **Events of interest** are the influences with a kind (2.2, 2.8) that count (within one of
//!   the person's intervals, ends included), each once: an influence at the instant two
//!   intervals touch belongs to the earlier. A mother-to-child HIV infection keeps its own
//!   label, "HIV infection (mother-to-child)", as the event rates report it apart (4.6, 4.8).
//! - **The first episode** of an interval starts with the interval's start type (4.3), named
//!   as the events are: "Born" (the concept's name) for "birth", "In-migration" for
//!   "in-migration", and "first observation after in-migration", "enrollment" or "first
//!   observation". **The last** stops with its stop type: "Death", "Out-migration", "end of
//!   record" or "last observation". Every other boundary is an event of interest, named by its
//!   kind, and the next episode starts with it.
//! - The in-migration that begins an interval (its start type) and the death or out-migration
//!   that ends it (its stop type) are those boundaries, not cuts. Any other in-migration
//!   attached to the interval (2.6), a death or out-migration not at its stop, is a cut, at its
//!   time or at the interval's start if earlier, so that no event is lost (the audit reports
//!   them).
//! - **Events at one instant** are consecutive episodes, the later of length zero, in the
//!   order of 4.4's `Seq` (time, `Event_ID`, influence name, type, action); the event that
//!   stops the interval comes last.
//!
//! So every event of interest is a `Stop_Event` exactly once, except the in-migration and the
//! birth that begin an interval, which are its first `Start_Event`; and the episodes of an
//! interval join end to end from its Start to its Stop, so person-time is the intervals'.

use super::Strings;
use super::Sym;
use super::db::{Codes, Database, Inf, Role};
use super::events::{OtherPersons, name_ranks};
use super::hiv::Mothers;
use super::intervals::Timelines;
use super::intervals::{InMigration, ObservedInterval, PersonIntervals, StartType, StopType};
use super::time::Ts;
use crate::schema::{C_BORN, C_DEATH, C_IN_MIGRATION, C_OUT_MIGRATION};

/// The label of a mother-to-child HIV infection (the kind's name and this).
pub const MOTHER_TO_CHILD: &str = " (mother-to-child)";

/// A row of `A_Observed_Episodes`.
#[derive(Clone, Copy, Debug)]
pub struct EpisodeRow {
    /// The interval's row in the [`ObservedInterval`]s.
    pub interval: usize,
    /// `Episode`: 1, 2, … within the person.
    pub episode: i64,
    /// `Start`.
    pub start: Ts,
    /// `Start_Event`.
    pub start_event: Sym,
    /// `Stop`.
    pub stop: Ts,
    /// `Stop_Event`.
    pub stop_event: Sym,
    /// `Other_Person_ID`: the other person of the stop event (4.4).
    pub other: Option<i64>,
}

/// What the episodes read.
pub struct EpisodeInput<'a> {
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
    /// The other person of each influence.
    pub others: &'a OtherPersons,
    /// The persons' mothers (for mother-to-child infections).
    pub mothers: &'a Mothers,
}

/// The labels the episodes use.
struct Labels {
    /// Each kind's name, by concept ID.
    kinds: Vec<(i64, Sym)>,
    /// The same, for a mother-to-child infection.
    kinds_mtc: Vec<(i64, Sym)>,
    born: Sym,
    in_migration: Sym,
    after_in_migration: Sym,
    enrollment: Sym,
    first_observation: Sym,
    death: Sym,
    out_migration: Sym,
    end_of_record: Sym,
    last_observation: Sym,
}

impl Labels {
    fn new(db: &Database, codes: &Codes, strings: &mut Strings) -> Labels {
        // a concept's name from the database's own metadata, the interval type's label if none
        let concept = |id: i64, or: &str, strings: &mut Strings| {
            let name = db.analysis_concepts.iter().find(|c| c.id == id);
            strings.intern(name.map_or(or, |c| c.name.as_str()))
        };
        let mut kinds: Vec<(i64, Sym)> = Vec::new();
        let mut kinds_mtc: Vec<(i64, Sym)> = Vec::new();
        let mut ids: Vec<&i64> = codes.kind_names.keys().collect();
        ids.sort_unstable();
        for &id in ids {
            let name = &codes.kind_names[&id];
            kinds.push((id, strings.intern(name)));
            kinds_mtc.push((id, strings.intern(&format!("{name}{MOTHER_TO_CHILD}"))));
        }
        Labels {
            kinds,
            kinds_mtc,
            born: concept(C_BORN, StartType::Birth.label(), strings),
            in_migration: concept(C_IN_MIGRATION, StartType::InMigration.label(), strings),
            after_in_migration: strings.intern(StartType::AfterInMigration.label()),
            enrollment: strings.intern(StartType::Enrollment.label()),
            first_observation: strings.intern(StartType::FirstObservation.label()),
            death: concept(C_DEATH, StopType::Death.label(), strings),
            out_migration: concept(C_OUT_MIGRATION, StopType::OutMigration.label(), strings),
            end_of_record: strings.intern(StopType::EndOfRecord.label()),
            last_observation: strings.intern(StopType::LastObservation.label()),
        }
    }

    fn kind(&self, kind: i64, mother_to_child: bool) -> Sym {
        let list = if mother_to_child {
            &self.kinds_mtc
        } else {
            &self.kinds
        };
        list.iter()
            .find(|(k, _)| *k == kind)
            .map(|&(_, s)| s)
            .unwrap_or(self.first_observation)
    }

    fn start(&self, t: StartType) -> Sym {
        match t {
            StartType::Birth => self.born,
            StartType::InMigration => self.in_migration,
            StartType::AfterInMigration => self.after_in_migration,
            StartType::Enrollment => self.enrollment,
            StartType::FirstObservation => self.first_observation,
        }
    }

    fn stop(&self, t: StopType) -> Sym {
        match t {
            StopType::Death => self.death,
            StopType::OutMigration => self.out_migration,
            StopType::EndOfRecord => self.end_of_record,
            StopType::LastObservation => self.last_observation,
        }
    }
}

/// A cut: its time, its order key (4.4's `Seq`), the influence row and its label.
type Cut = ((Ts, i64, u32, i64, u32), Sym);

/// The episodes (spec 4.19), in order of person, interval and episode.
pub fn episodes(x: &EpisodeInput, strings: &mut Strings) -> Vec<EpisodeRow> {
    let labels = Labels::new(x.db, x.codes, strings);
    let rank = name_ranks(x.codes);
    let key = |i: u32, at: Ts| {
        let f = &x.inf[i as usize];
        (
            at,
            x.db.events.id[f.event as usize],
            rank[f.itype as usize],
            f.action,
            i,
        )
    };
    let mut moves: Vec<Vec<u32>> = vec![Vec::new(); x.pint.rows.len()];
    for m in x.moves {
        moves[m.interval].push(m.inf);
    }
    let mut used = vec![false; x.inf.len()];
    let mut out = Vec::new();
    let mut cuts: Vec<Cut> = Vec::new();
    let mut episode = 0i64;
    for (k, ob) in x.observed.iter().enumerate() {
        let r = x.pint.rows[ob.pi];
        let (id, s, e) = (r.id, r.start, r.stop);
        if ob.number == 1 {
            episode = 0;
        }
        cuts.clear();
        // the events of interest in [s, e], each once
        for &i in x.timelines.between(id, s, e) {
            let f = &x.inf[i as usize];
            let it = &x.codes.itypes[f.itype as usize];
            let Some(kind) = it.kind else { continue };
            if it.role == Role::MoveIn || used[i as usize] {
                continue;
            }
            used[i as usize] = true;
            let mtc = x.mothers.transmitted(x.codes, x.others, f);
            cuts.push((key(i, f.ts), labels.kind(kind, mtc)));
        }
        // the in-migrations attached to the interval: the latest at or before s begins it (if
        // that is its start type); any other is a cut, at its time or at s if earlier
        let mut mine: Vec<u32> = moves[ob.pi].clone();
        mine.sort_by_key(|&i| key(i, x.inf[i as usize].ts));
        let begins = matches!(
            ob.start_type,
            StartType::InMigration | StartType::AfterInMigration
        );
        let first_move = if begins {
            mine.iter().rposition(|&i| x.inf[i as usize].ts <= s)
        } else {
            None
        };
        for (j, &i) in mine.iter().enumerate() {
            if Some(j) == first_move {
                continue;
            }
            let f = &x.inf[i as usize];
            let kind = x.codes.itypes[f.itype as usize]
                .kind
                .unwrap_or(C_IN_MIGRATION);
            cuts.push((key(i, f.ts.max(s)), labels.kind(kind, false)));
        }
        cuts.sort_unstable_by_key(|c| c.0);
        // the death or out-migration that stops the interval: the last at e of that kind
        let stop_kind = match ob.stop_type {
            StopType::Death => Some(C_DEATH),
            StopType::OutMigration => Some(C_OUT_MIGRATION),
            _ => None,
        };
        let mut last_other = None;
        if let Some(sk) = stop_kind {
            let at = cuts.iter().rposition(|c| {
                let f = &x.inf[c.0.4 as usize];
                c.0.0 == e && x.codes.itypes[f.itype as usize].kind == Some(sk)
            });
            if let Some(at) = at {
                let (kk, _) = cuts.remove(at);
                let f = &x.inf[kk.4 as usize];
                last_other = x.others.of(f.event as usize, id, f.itype);
            }
        }
        // the episodes: from s through each cut to e
        let mut from = (s, labels.start(ob.start_type));
        for &(kk, label) in cuts.iter() {
            let f = &x.inf[kk.4 as usize];
            episode += 1;
            out.push(EpisodeRow {
                interval: k,
                episode,
                start: from.0,
                start_event: from.1,
                stop: kk.0,
                stop_event: label,
                other: x.others.of(f.event as usize, id, f.itype),
            });
            from = (kk.0, label);
        }
        episode += 1;
        out.push(EpisodeRow {
            interval: k,
            episode,
            start: from.0,
            start_event: from.1,
            stop: e,
            stop_event: labels.stop(ob.stop_type),
            other: last_other,
        });
    }
    out
}
