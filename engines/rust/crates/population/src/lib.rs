//! # population
//!
//! A finished SPEHS run (the engine's six tables and the households add-on,
//! `engines/CONTRACT-households.md`) as the record of the Python engine's `Population` after
//! `start_record` (`spehs/population.py`): the people, unions, households and pregnancies
//! tables; the event log with its roles, union events, moves, causes of death and pregnancy
//! events; and the record's start. Everything is in the Python's codes, with 0-based indices and
//! -1 for none.
//!
//! One table is not the Python engine's (Sam, 2026-12-07): [`Earlier`], the marriages that ended
//! before the record began of which one partner had died before the run. The unions table
//! holds only unions between two people of the run, so a widow of the start population would
//! otherwise have no marriage at all. The complete history reads it (`spehr::truth`).
//!
//! This is the computation of the teaching app's adapter (`apps/teaching/app/popsims/spehs_rust.py`,
//! whose module docstring states the mapping and how it differs from the Python engine),
//! ported exactly from its numpy `_build`. Every array equals the Python's, value for value
//! (`apps/teaching/tests/test_spehs_adapter_rust.py`, against the Python kept in
//! `apps/teaching/tests/reference/spehs_rust_build.py`).
//!
//! # How it is ported
//!
//! - The steps are the Python's, in its order, each vectorised step a loop in array order.
//! - Months become years since the record's start as the Python computes them:
//!   `(m − rs) / 12` for an event's exact time, `(m + 0.5 − rs) / 12` for a date without one.
//! - numpy's idioms: `_rows` (an ID's row in an ascending ID column: a lookup table, or binary
//!   search), `_first` (each key's value at its first occurrence), `_at` (`a[i]` where `i ≥ 0`,
//!   else a fill), stable `np.lexsort` and `argsort` as stable sorts (the roles' and union
//!   events' by a counting sort on the event), `np.unique(..., return_index=True)` as the first
//!   occurrence, fancy assignment with repeated indices as "the last write wins", and
//!   `np.maximum` with its NaN rule. Dicts become hash maps that are only looked up, so their
//!   hash changes nothing.
//! - Speed (scale 4, 15 years: about 12 ms here, against about 100 ms for the numpy). The
//!   binding hands the event log to Python as numpy arrays; `spehs_rust` makes the Python's
//!   lists of tuples from them only for a caller that asks for one.
//! - Where the Python indexes an array directly with an index that could be -1, numpy counts
//!   from the end; so does [`build`]. An index numpy would refuse is an [`Error`] here (the
//!   Python raises `IndexError`). Neither happens in a run of the engine: its lives, unions and
//!   pregnancies are in ascending ID, every event's life exists, and every move has an event.
//!   [`build`] checks the records it indexes by (the event log's numbers and months, event
//!   kinds, moves' events and households, households' events) and returns an [`Error`] where
//!   they are not as the engine writes them.

#![forbid(unsafe_code)]

use std::collections::HashMap;
use std::hash::{BuildHasherDefault, Hasher};

use spehs::addon::{AddOn, Move};
use spehs::state::{Sex, Tables};

// ----------------------------------------------------------------------------- codes
// The Python engine's (spehs/population.py), as spehs_rust.py defines them.

const DEAD: i64 = 2;
const INITIAL: i64 = 0;
const BORN: i64 = 1;
const MARRIAGE: i64 = 0;
const AFFAIR: i64 = 1;
const SEPARATED: i8 = 0;
const FEMALE_DIED: i8 = 1;
const MALE_DIED: i8 = 2;
const BECAME_MARRIAGE: i8 = 3;
const F_CONC_BIRTH: i64 = 2;
const F_CONC_MISC: i64 = 3;
const F_INIT: i8 = 7;

const EV_INITIATE: i64 = 1;
const EV_BIRTH: i64 = 2;
const EV_DEATH: i64 = 3;
const EV_WEDDING: i64 = 4;
const EV_SEPARATION: i64 = 5;
const EV_OUT: i64 = 6;
const EV_IN: i64 = 7;
const EV_AFFAIR_START: i64 = 9;
const EV_AFFAIR_END: i64 = 10;
const EV_CONCEPTION: i64 = 11;
const EV_LOSS: i64 = 12;
const EV_INFECTION: i64 = 13;

const R_CHILD: i64 = 0;
const R_MOTHER: i64 = 1;
const R_FATHER: i64 = 2;
const R_DECEASED: i64 = 3;
const R_WIFE: i64 = 4;
const R_HUSBAND: i64 = 5;
const R_MIGRANT: i64 = 6;
const R_RETURNER: i64 = 7;
const R_NEWCOMER: i64 = 8;
const R_SPOUSE_SURVIVES: i64 = 9;
const R_MOVER: i64 = 10;
const R_PARTNER: i64 = 11;
const R_PARTNER_SURVIVES: i64 = 12;
const R_PREGNANT: i64 = 13;
const R_INFECTED: i64 = 14;
const R_SOURCE: i64 = 15;

// The engine's event kinds (CONTRACT-households.md section 7) and union end codes (tblAUnions).
const K_OUT: i64 = 1;
const K_RETURN: i64 = 2;
const K_NEWCOMER: i64 = 3;
const K_DEATH: i64 = 4;
const K_WEDDING: i64 = 5;
const K_AFFAIR: i64 = 6;
const K_SEPARATION: i64 = 7;
const K_CONCEPTION: i64 = 8;
const K_MISCARRIAGE: i64 = 9;
const K_BIRTH: i64 = 10;
const K_TRANSMISSION: i64 = 11;
const K_RANDOM: i64 = 12;
const RU_PARTNER_DIED: i64 = 1;
const RU_AFFAIR_ENDED: i64 = 2;

/// `KIND_EV`: the Python event type of each engine event kind (0 unused).
const KIND_EV: [i64; 13] = [
    0,
    EV_OUT,
    EV_IN,
    EV_IN,
    EV_DEATH,
    EV_WEDDING,
    EV_AFFAIR_START,
    EV_SEPARATION,
    EV_CONCEPTION,
    EV_LOSS,
    EV_BIRTH,
    EV_INFECTION,
    EV_INFECTION,
];

// ----------------------------------------------------------------------------- input and output

/// What stops the build: a run whose records are not as the engine writes them.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Error(pub String);

impl std::fmt::Display for Error {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.0)
    }
}

impl std::error::Error for Error {}

/// The run's months and the record's start as the run kept it (`spehs_rs.spehs.Run`: `t0`,
/// `record_start`, `rec0()`).
#[derive(Clone, Copy, Debug)]
pub struct Start<'a> {
    /// The run's first month.
    pub t0: i64,
    /// The record's first month (after the burn-in).
    pub record_start: i64,
    /// Lives at the record's start: the first rows of the lives table.
    pub lives: usize,
    /// Their households then (the add-on's numbers, 0 for none), one per life.
    pub hh: &'a [u32],
    /// Their status then (0 resident, 1 away), one per life.
    pub status: &'a [u8],
}

/// `pop.P`: one row per person, the Python's fields and dtypes (indices -1 for none).
#[derive(Clone, Debug, Default, PartialEq)]
pub struct People {
    /// 0 female, 1 male.
    pub sex: Vec<i8>,
    /// Birth, years since the record's start.
    pub dob: Vec<f64>,
    /// Sex-drive class.
    pub sex_drive: Vec<i8>,
    /// Circumcised: always 0 (not modelled).
    pub circ: Vec<i8>,
    /// Mother (person index).
    pub mother: Vec<i64>,
    /// Father (person index).
    pub father: Vec<i64>,
    /// The union the person was conceived in (union index).
    pub parent_union: Vec<i64>,
    /// 0 resident, 1 away, 2 dead, at the end.
    pub status: Vec<i8>,
    /// Household at the end (index).
    pub hh: Vec<i64>,
    /// The household left at the last out-migration or death (index).
    pub home: Vec<i64>,
    /// 0 initial, 1 born, 2 newcomer.
    pub entry: Vec<i8>,
    /// Death, years since the record's start; NaN if living.
    pub dod: Vec<f64>,
    /// Cause of death: 0 none, 1 other, 2 AIDS.
    pub cause: Vec<i8>,
    /// Ever infected with HIV.
    pub hiv: Vec<bool>,
    /// Infection, years since the record's start; NaN if never.
    pub doi: Vec<f64>,
    /// Infected with no event (seeded at the record's start, or before the run).
    pub seed_inf: Vec<bool>,
    /// The infector (person index).
    pub infected_by: Vec<i64>,
    /// The woman's last fertility event code (7, initial, if none).
    pub fert: Vec<i8>,
    /// Its date (mid-month), NaN if none.
    pub fert_t: Vec<f64>,
    /// Its union (index).
    pub fert_union: Vec<i64>,
    /// The pregnancy under way at the end (index).
    pub preg: Vec<i64>,
    /// Current marriages at the end.
    pub n_marr: Vec<i16>,
    /// Current affairs at the end.
    pub n_aff: Vec<i16>,
    /// The person's last event in the run; -inf if none.
    pub last_t: Vec<f64>,
}

/// `pop.U`: one row per union between people kept.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Unions {
    /// The woman (person index).
    pub female: Vec<i64>,
    /// The man (person index).
    pub male: Vec<i64>,
    /// 0 marriage, 1 affair.
    pub kind: Vec<i8>,
    /// Start, years since the record's start.
    pub start: Vec<f64>,
    /// End; NaN if current.
    pub end: Vec<f64>,
    /// 0 separated, 1 the woman died, 2 the man died, 3 became a marriage; -1 if current.
    pub end_type: Vec<i8>,
    /// Children born of the union.
    pub nkids: Vec<i16>,
    /// The event that started it (log index), -1 if before the record.
    pub start_ev: Vec<i64>,
    /// The event that ended it, -1 if none in the record.
    pub end_ev: Vec<i64>,
    /// Coital acts: always 0 (not output by the engine).
    pub acts: Vec<f64>,
}

/// `pop.earlier`: the marriages that ended before the record began and are not rows of
/// [`Unions`], because one partner died before the run began and so is not among the people
/// (Sam, 2026-12-07: the complete history carries a person's earlier marriages). One row per
/// such marriage, in the engine's order of unions. A marriage that ended before the record
/// between two people kept is a row of [`Unions`], as before.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Earlier {
    /// The partner kept (person index).
    pub person: Vec<i64>,
    /// The engine's life ID of the other partner, who is not among the people.
    pub partner_id: Vec<i64>,
    /// Start, years since the record's start (mid-month).
    pub start: Vec<f64>,
    /// End (mid-month).
    pub end: Vec<f64>,
    /// 0 separated, 1 the woman died, 2 the man died.
    pub end_type: Vec<i8>,
}

/// `pop.lost_mothers`: the mothers who died before the record began, one row per child kept
/// (2026-12-23: the complete history says that they are dead, not that they are unknown), in
/// the people's order.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct LostMothers {
    /// The child (person index).
    pub child: Vec<i64>,
    /// The mother's person index; -1 if she died before the run, and so is not among the people.
    pub mother: Vec<i64>,
    /// The engine's life ID of the mother.
    pub mother_id: Vec<i64>,
    /// Her death, years since the record's start (negative).
    pub died: Vec<f64>,
}

/// `pop.H`: one row per household of the add-on, in order.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Households {
    /// Start, years since the record's start.
    pub start: Vec<f64>,
    /// End; NaN if it has members.
    pub end: Vec<f64>,
    /// Place on the HDSS route, in [0, 1).
    pub pos: Vec<f64>,
    /// Living residents at the end.
    pub size: Vec<i32>,
    /// The event that created it (log index), -1 if none in the record.
    pub start_ev: Vec<i64>,
    /// The event that emptied it, -1 if none in the record.
    pub end_ev: Vec<i64>,
    /// Its last move in or out (or its start).
    pub last_t: Vec<f64>,
}

/// `pop.G`: one row per pregnancy (under way at the run's start, or conceived in it).
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Pregnancies {
    /// The woman (person index).
    pub woman: Vec<i64>,
    /// The union (index), -1 if none kept.
    pub union: Vec<i64>,
    /// Conception, years since the record's start.
    pub start: Vec<f64>,
    /// End; NaN if under way.
    pub end: Vec<f64>,
    /// 0 birth, 1 miscarriage, 2 the woman's death; -1 if under way.
    pub outcome: Vec<i8>,
    /// The conception (log index), -1 if none in the record.
    pub start_ev: Vec<i64>,
    /// The end (log index), -1 if none in the record.
    pub end_ev: Vec<i64>,
}

/// `pop.rec0`: the record's start.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Rec0 {
    /// People in the simulation at the record's start, dead or alive.
    pub n_persons: usize,
    /// Those alive then.
    pub persons: Vec<i64>,
    /// Their household then (index, -1 for none), one per person of `n_persons`.
    pub hh: Vec<i64>,
    /// Their status then (2 if dead), one per person of `n_persons`.
    pub status: Vec<i8>,
    /// Households with members then.
    pub households: Vec<i64>,
    /// Unions current then.
    pub unions: Vec<i64>,
    /// Pregnancies under way then.
    pub pregnancies: Vec<i64>,
    /// People alive and infected then.
    pub hiv: Vec<i64>,
}

/// A run as the Python engine's record (the attributes of `spehs_rust.RustPopulation` that
/// `_build` sets, except `series` and the run's times).
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Population {
    /// `P`.
    pub people: People,
    /// `U`.
    pub unions: Unions,
    /// `H`.
    pub households: Households,
    /// `G`.
    pub pregnancies: Pregnancies,
    /// `ev_type`: the log's event types (event 0 the initiation).
    pub ev_type: Vec<i64>,
    /// `ev_time`: their times, years since the record's start.
    pub ev_time: Vec<f64>,
    /// `roles`: `(event, person, role)`.
    pub roles: Vec<[i64; 3]>,
    /// `uevents`: `(event, union, 0 start / 1 during / 2 stop)`.
    pub uevents: Vec<[i64; 3]>,
    /// `moves`: `(event, person, from household, to household)`, -1 for none.
    pub moves: Vec<[i64; 4]>,
    /// `ev_cause`: `(death event, cause)`, in the order of the deaths.
    pub ev_cause: Vec<[i64; 2]>,
    /// `ev_pregnancy`: `(event, pregnancy, 0 start / 2 stop)`.
    pub ev_pregnancy: Vec<[i64; 3]>,
    /// `omitted["transmissions to the infected"]`: the record's transmission events to people
    /// already infected, left out of the log.
    pub omitted_transmissions: usize,
    /// `omitted["conceptions after death"]`: the record's phantom conceptions, left out.
    pub omitted_conceptions: usize,
    /// `unmatched_pregnancy_ends`: births and miscarriages with no pregnancy, plus pregnancies
    /// ended twice.
    pub unmatched_pregnancy_ends: usize,
    /// `life_id`: the engine's life ID of each person.
    pub life_id: Vec<i64>,
    /// `union_id`: the engine's union ID of each union.
    pub union_id: Vec<i64>,
    /// `rec0`.
    pub rec0: Rec0,
    /// `earlier`.
    pub earlier: Earlier,
    /// `lost_mothers`.
    pub lost_mothers: LostMothers,
}

// ----------------------------------------------------------------------------- numpy's idioms

/// `_rows`: the row of `id` in the ascending `ids`; -1 if absent or `id ≤ 0`.
fn row(ids: &[i64], id: i64) -> i64 {
    if ids.is_empty() {
        return -1;
    }
    let j = ids.partition_point(|&x| x < id).min(ids.len() - 1);
    if id > 0 && ids[j] == id { j as i64 } else { -1 }
}

/// [`row`] over one ID column, as a lookup table: when the IDs ascend over a range not much
/// wider than their number (as the engine's do), each ID's first row by its offset; else the
/// binary search. The answers are [`row`]'s.
struct Rows<'a> {
    ids: &'a [i64],
    base: i64,
    dense: Vec<i64>,
}

impl<'a> Rows<'a> {
    fn new(ids: &'a [i64]) -> Rows<'a> {
        let (lo, hi) = match (ids.first(), ids.last()) {
            (Some(&lo), Some(&hi)) => (lo, hi),
            _ => (0, -1),
        };
        let ascending = ids.windows(2).all(|w| w[0] <= w[1]);
        let span = hi.saturating_sub(lo);
        if !ascending || ids.is_empty() || span >= 4 * ids.len() as i64 + 1024 {
            return Rows {
                ids,
                base: 0,
                dense: Vec::new(),
            };
        }
        let mut dense = vec![-1i64; span as usize + 1];
        for (j, &id) in ids.iter().enumerate().rev() {
            dense[(id - lo) as usize] = j as i64; // the first row of a repeated ID
        }
        Rows {
            ids,
            base: lo,
            dense,
        }
    }

    fn get(&self, id: i64) -> i64 {
        if self.dense.is_empty() {
            return row(self.ids, id);
        }
        let off = id.wrapping_sub(self.base);
        if id <= 0 || off < 0 || off as usize >= self.dense.len() {
            -1
        } else {
            self.dense[off as usize]
        }
    }
}

/// A fast hash for integer keys (the multiply-rotate of rustc's `FxHasher`); the maps here are
/// only looked up, never iterated in hash order, so the hash changes no result.
#[derive(Clone, Copy, Debug, Default)]
pub struct Fx(u64);

impl Hasher for Fx {
    fn write(&mut self, bytes: &[u8]) {
        for &b in bytes {
            self.add(b as u64);
        }
    }
    fn write_i64(&mut self, x: i64) {
        self.add(x as u64);
    }
    fn write_u64(&mut self, x: u64) {
        self.add(x);
    }
    fn write_usize(&mut self, x: usize) {
        self.add(x as u64);
    }
    fn finish(&self) -> u64 {
        self.0
    }
}

impl Fx {
    fn add(&mut self, x: u64) {
        self.0 = (self.0.rotate_left(5) ^ x).wrapping_mul(0x51_7c_c1_b7_27_22_0a_95);
    }
}

/// A map with integer keys, hashed by [`Fx`].
pub type IdMap<K, V> = HashMap<K, V, BuildHasherDefault<Fx>>;

/// A stable sort of rows by `(event, seq)` (`np.lexsort((seq, event))`): a counting sort by
/// event (rows in their order within each), then a stable sort of each event's few rows by seq.
fn sort_by_event(rows: Vec<[i64; 4]>) -> Vec<[i64; 4]> {
    let (lo, hi) = rows.iter().fold((i64::MAX, i64::MIN), |(lo, hi), r| {
        (lo.min(r[0]), hi.max(r[0]))
    });
    if rows.is_empty() || hi.saturating_sub(lo) >= 4 * rows.len() as i64 + 1024 {
        let mut rows = rows;
        rows.sort_by_key(|r| (r[0], r[1]));
        return rows;
    }
    let mut start = vec![0usize; (hi - lo) as usize + 2];
    for r in &rows {
        start[(r[0] - lo) as usize + 1] += 1;
    }
    for i in 1..start.len() {
        start[i] += start[i - 1];
    }
    let mut out = vec![[0i64; 4]; rows.len()];
    let mut next = start.clone();
    for r in rows {
        let b = (r[0] - lo) as usize;
        out[next[b]] = r;
        next[b] += 1;
    }
    for w in start.windows(2) {
        out[w[0]..w[1]].sort_by_key(|r| r[1]);
    }
    out
}

/// `_at`: `a[i]` where `i ≥ 0`, else `fill` (`i` is always below `a.len()` here).
fn at<T: Copy>(a: &[T], i: i64, fill: T) -> T {
    if i >= 0 { a[i as usize] } else { fill }
}

/// numpy's index `i` into an array of length `n`: a negative index counts from the end.
fn ix(i: i64, n: usize) -> Result<usize, Error> {
    let j = if i < 0 { i + n as i64 } else { i };
    if j >= 0 && (j as usize) < n {
        Ok(j as usize)
    } else {
        Err(Error(format!(
            "index {i} is out of bounds for an array of {n}"
        )))
    }
}

/// `_first`: for each key in `0..n`, the value at its first occurrence (keys < 0 ignored); -1.
fn first(n: usize, pairs: impl Iterator<Item = (i64, i64)>) -> Vec<i64> {
    let mut out = vec![-1; n];
    let mut seen = vec![false; n];
    for (key, val) in pairs {
        if key >= 0 && !seen[key as usize] {
            seen[key as usize] = true;
            out[key as usize] = val;
        }
    }
    out
}

/// `np.maximum(a, b)` for doubles: NaN if either is NaN.
fn maximum(a: f64, b: f64) -> f64 {
    if a.is_nan() || a >= b { a } else { b }
}

/// `(key[k], k)` for the events `k` of the given kinds, in order: the pairs `_first(key[kk],
/// kk, n)` reads, with `kk = np.flatnonzero(np.isin(kind, kinds))`.
fn keyed<'a>(
    kind: &'a [i64],
    key: &'a [i64],
    kinds: &'a [i64],
) -> impl Iterator<Item = (i64, i64)> + 'a {
    (0..kind.len())
        .filter(move |&k| kinds.contains(&kind[k]))
        .map(move |k| (key[k], k as i64))
}

/// For each woman (a row in `0..n` of `woman`), her row of `rows` with the greatest
/// `(doe, id)`: `o = rows[np.lexsort((id, doe, woman))][::-1];
/// o[np.unique(woman[o], return_index=True)[1]]`. In ascending woman.
fn last_per_woman(n: usize, rows: &[usize], woman: &[i64], doe: &[f64], id: &[i64]) -> Vec<usize> {
    let mut best: Vec<Option<usize>> = vec![None; n];
    for &i in rows {
        let b = &mut best[woman[i] as usize];
        match *b {
            Some(j) if (doe[i], id[i]) <= (doe[j], id[j]) => {}
            _ => *b = Some(i),
        }
    }
    best.into_iter().flatten().collect()
}

// ----------------------------------------------------------------------------- relatives

/// Each union's partners `(male, female)` (life IDs, 0 for none), from the links in order (the
/// last link of each sex), as `spehs_rs.spehs.Run.tables()` gives `unions.male`, `female`.
pub fn partners(t: &Tables) -> IdMap<i64, (i64, i64)> {
    let mut out: IdMap<i64, (i64, i64)> = IdMap::default();
    let lid: Vec<i64> = t.lives.iter().map(|l| l.id).collect();
    let lives = Rows::new(&lid);
    for l in &t.links {
        let e = out.entry(l.union).or_insert((0, 0));
        match lives.get(l.life) {
            r if r < 0 => {}
            r => match t.lives[r as usize].sex {
                Sex::Male => e.0 = l.life,
                Sex::Female => e.1 = l.life,
            },
        }
    }
    out
}

/// Each life's `(mother, father)` (IDs, 0 for none): the partners of its pregnancy's union, as
/// `spehs_rs.spehs.Run.tables()` gives `lives.mother`, `father`.
pub fn parents(t: &Tables, partners: &IdMap<i64, (i64, i64)>) -> (Vec<i64>, Vec<i64>) {
    let pid: Vec<i64> = t.pregnancies.iter().map(|p| p.id).collect();
    let pregnancies = Rows::new(&pid);
    let union_of = |id: i64| match pregnancies.get(id) {
        r if r < 0 => None,
        r => t.pregnancies[r as usize].union,
    };
    t.lives
        .iter()
        .map(|l| {
            l.pregnancy
                .and_then(union_of)
                .and_then(|u| partners.get(&u).copied())
                .map_or((0, 0), |(m, f)| (f, m))
        })
        .unzip()
}

// ----------------------------------------------------------------------------- the build

/// The run's record in the Python engine's shape: `spehs_rust._build`, exactly.
pub fn build(t: &Tables, a: &AddOn, s: Start<'_>) -> Result<Population, Error> {
    let (t0, rs) = (s.t0, s.record_start);
    let (t0f, rsf) = (t0 as f64, rs as f64);
    let yr = |m: f64| (m - rsf) / 12.0;
    let mid = |m: f64| (m + 0.5 - rsf) / 12.0;
    let opt = |v: Option<i64>| v.map_or(f64::NAN, |x| x as f64);

    // ------------------------------------------------------------ the tables, as `tables()`
    let lives = &t.lives;
    let n_l = lives.len();
    let lid: Vec<i64> = lives.iter().map(|l| l.id).collect();
    let l_dob: Vec<f64> = lives.iter().map(|l| l.dob as f64).collect();
    let l_dod: Vec<f64> = lives.iter().map(|l| opt(l.dod)).collect();
    let l_doi: Vec<f64> = lives.iter().map(|l| opt(l.doi)).collect();
    let l_inf_by: Vec<i64> = lives.iter().map(|l| l.infected_by.unwrap_or(0)).collect();
    let per = |v: &[u8]| -> Vec<i64> {
        (0..n_l)
            .map(|i| v.get(i).copied().unwrap_or(0) as i64)
            .collect()
    };
    let per32 = |v: &[u32]| -> Vec<i64> {
        (0..n_l)
            .map(|i| v.get(i).copied().unwrap_or(0) as i64)
            .collect()
    };
    let (l_status, l_hh, l_home) = (per(&a.status), per32(&a.hh), per32(&a.home));
    let (l_entry, l_cause) = (per(&a.entry), per(&a.cause));
    let pt = partners(t);
    let (l_mother, l_father) = parents(t, &pt);

    let un = &t.unions;
    let n_u = un.len();
    let uid: Vec<i64> = un.iter().map(|u| u.id).collect();
    let u_kind: Vec<i64> = un.iter().map(|u| u.kind.code()).collect();
    let dou: Vec<f64> = un.iter().map(|u| u.dou as f64).collect();
    let dos: Vec<f64> = un.iter().map(|u| opt(u.dos)).collect();
    let u_end_event: Vec<i64> = un.iter().map(|u| u.end_event.unwrap_or(-1)).collect();
    let u_male: Vec<i64> = uid.iter().map(|i| pt.get(i).map_or(0, |p| p.0)).collect();
    let u_female: Vec<i64> = uid.iter().map(|i| pt.get(i).map_or(0, |p| p.1)).collect();

    let pg_id: Vec<i64> = t.pregnancies.iter().map(|p| p.id).collect();
    let pg_union: Vec<i64> = t.pregnancies.iter().map(|p| p.union.unwrap_or(0)).collect();

    let fe = &t.events;
    let fe_id: Vec<i64> = fe.iter().map(|e| e.id).collect();
    let fe_union: Vec<i64> = fe.iter().map(|e| e.union.unwrap_or(0)).collect();
    let fe_code: Vec<i64> = fe.iter().map(|e| e.code).collect();
    let fe_doe: Vec<f64> = fe.iter().map(|e| e.doe as f64).collect();

    let hh = &a.households;
    let n_h = hh.len();
    let mv = &a.moves;

    // ------------------------------------------------------------ events (Rust rows)
    let ev = &a.events;
    let n_e = ev.len();
    if ev.iter().enumerate().any(|(i, x)| x.id != i as u64 + 1)
        || ev.windows(2).any(|w| w[1].month < w[0].month)
    {
        return Err(Error(
            "the Rust event log is not numbered 1.. in month order".into(),
        ));
    }
    if let Some(x) = ev.iter().find(|x| x.kind == 0 || x.kind > 12) {
        return Err(Error(format!("event {} has kind {}", x.id, x.kind)));
    }
    if let Some(m) = mv.iter().find(|m| m.event == 0 || m.event > n_e as u64) {
        return Err(Error(format!("a move has event {}", m.event)));
    }
    if let Some(m) = mv
        .iter()
        .find(|m| m.from as usize > n_h || m.to as usize > n_h)
    {
        return Err(Error(format!(
            "a move of event {} names a household beyond {n_h}",
            m.event
        )));
    }
    if hh
        .iter()
        .any(|h| h.start_event > n_e as u64 || h.end_event > n_e as u64)
    {
        return Err(Error("a household names an event beyond the log".into()));
    }
    let kind: Vec<i64> = ev.iter().map(|x| x.kind as i64).collect();
    let month: Vec<i64> = ev.iter().map(|x| x.month).collect();
    let etime: Vec<f64> = ev.iter().map(|x| yr(x.time)).collect();
    let first_rec = month.partition_point(|&m| m < rs); // rows >= first_rec are in the record

    // ------------------------------------------------------------ lives
    let keep: Vec<bool> = (0..n_l)
        .map(|i| l_entry[i] != INITIAL || l_dod[i].is_nan() || l_dod[i] >= t0f)
        .collect();
    let kept: Vec<usize> = (0..n_l).filter(|&i| keep[i]).collect();
    let mut row2p = vec![-1i64; n_l];
    for (p, &i) in kept.iter().enumerate() {
        row2p[i] = p as i64;
    }
    let lrows = Rows::new(&lid);
    let person = |id: i64| at(&row2p, lrows.get(id), -1);

    let life_row: Vec<i64> = ev.iter().map(|x| lrows.get(x.life)).collect();
    let other_row: Vec<i64> = ev.iter().map(|x| lrows.get(x.other)).collect();
    let birth_k = first(n_l, keyed(&kind, &life_row, &[K_BIRTH]));
    let death_k = first(n_l, keyed(&kind, &life_row, &[K_DEATH]));

    // each infected life's infection: its event in the month of its doi from its infector
    // (`o` sorts the candidates by life, matching first, then event: the first is the best)
    let mut inf_k = vec![-1i64; n_l];
    let mut inf_match = vec![false; n_l];
    for k in 0..n_e {
        if kind[k] != K_TRANSMISSION && kind[k] != K_RANDOM {
            continue;
        }
        let r = life_row[k];
        if r < 0 || month[k] as f64 != l_doi[r as usize] {
            continue;
        }
        let by = l_inf_by[r as usize];
        let m = if kind[k] == K_TRANSMISSION {
            ev[k].other == by
        } else {
            by == 0
        };
        let r = r as usize;
        if inf_k[r] < 0 || (m && !inf_match[r]) {
            inf_k[r] = k as i64;
            inf_match[r] = m;
        }
    }
    let mut real_inf = vec![false; n_e];
    for &k in inf_k.iter().filter(|&&k| k >= 0) {
        real_inf[k as usize] = true;
    }
    let has_doi: Vec<bool> = l_doi.iter().map(|d| !d.is_nan()).collect();
    let vertical: Vec<bool> = (0..n_l)
        .map(|i| {
            has_doi[i]
                && inf_k[i] < 0
                && l_entry[i] == BORN
                && l_doi[i] == l_dob[i]
                && birth_k[i] >= 0
        })
        .collect();
    let mut vert_birth = vec![false; n_e];
    for i in (0..n_l).filter(|&i| vertical[i]) {
        vert_birth[birth_k[i] as usize] = true;
    }
    // phantom conceptions (Access, v0.0-v0.1): by a woman after her death that month
    let mut phantom = vec![false; n_e];
    for k in (0..n_e).filter(|&k| kind[k] == K_CONCEPTION) {
        let dk = at(&death_k, life_row[k], -1);
        if dk >= 0 && dk < k as i64 {
            phantom[k] = true;
        }
    }
    let kc: Vec<usize> = (0..n_e)
        .filter(|&k| kind[k] == K_CONCEPTION && !phantom[k])
        .collect();

    // ------------------------------------------------------------ the Python log
    let mut cnt: Vec<i64> = (0..n_e).map(|k| (k >= first_rec) as i64).collect();
    let dup_inf: Vec<bool> = (0..n_e)
        .map(|k| (kind[k] == K_TRANSMISSION || kind[k] == K_RANDOM) && !real_inf[k])
        .collect();
    let omitted_transmissions = (0..n_e).filter(|&k| cnt[k] > 0 && dup_inf[k]).count();
    let omitted_conceptions = (0..n_e).filter(|&k| cnt[k] > 0 && phantom[k]).count();
    for k in 0..n_e {
        if dup_inf[k] || phantom[k] {
            cnt[k] = 0;
        }
        if cnt[k] > 0 && (kind[k] == K_NEWCOMER || vert_birth[k]) {
            cnt[k] = 2;
        }
    }
    let mut py_first = vec![0i64; n_e];
    let mut sum = 0i64;
    for k in 0..n_e {
        py_first[k] = 1 + sum;
        sum += cnt[k];
    }
    let py: Vec<i64> = (0..n_e)
        .map(|k| {
            if cnt[k] > 0 {
                py_first[k] + (kind[k] == K_NEWCOMER) as i64
            } else {
                -1
            }
        })
        .collect();
    let n_p = 1 + sum as usize;

    // lives' dates
    let mut dob: Vec<f64> = l_dob.iter().map(|&m| mid(m)).collect();
    let mut dod: Vec<f64> = l_dod.iter().map(|&m| mid(m)).collect();
    let mut doi = vec![f64::NAN; n_l];
    let mut noev = vec![false; n_l];
    for i in 0..n_l {
        if birth_k[i] >= 0 {
            dob[i] = etime[birth_k[i] as usize];
        }
        if death_k[i] >= 0 {
            dod[i] = etime[death_k[i] as usize];
        }
        if inf_k[i] >= 0 {
            doi[i] = etime[inf_k[i] as usize];
        }
        if vertical[i] {
            doi[i] = etime[birth_k[i] as usize];
        }
        noev[i] = has_doi[i] && inf_k[i] < 0 && !vertical[i];
        if noev[i] {
            doi[i] = if l_doi[i] >= rsf { 0.0 } else { mid(l_doi[i]) };
        }
    }

    // unions
    let fr: Vec<i64> = u_female.iter().map(|&id| lrows.get(id)).collect();
    let mr: Vec<i64> = u_male.iter().map(|&id| lrows.get(id)).collect();
    let fem: Vec<i64> = fr.iter().map(|&r| at(&row2p, r, -1)).collect();
    let mal: Vec<i64> = mr.iter().map(|&r| at(&row2p, r, -1)).collect();
    let ukept: Vec<usize> = (0..n_u).filter(|&j| fem[j] >= 0 && mal[j] >= 0).collect();
    let mut urow2u = vec![-1i64; n_u];
    for (u, &j) in ukept.iter().enumerate() {
        urow2u[j] = u as i64;
    }
    let urows = Rows::new(&uid);
    let union_row: Vec<i64> = ev.iter().map(|x| urows.get(x.union)).collect();

    let mut ev_type = vec![0i64; n_p];
    let mut ev_time = vec![0.0f64; n_p];
    ev_type[0] = EV_INITIATE;
    let k1: Vec<usize> = (0..n_e).filter(|&k| cnt[k] > 0).collect();
    for &k in &k1 {
        let mut et = KIND_EV[kind[k] as usize];
        if kind[k] == K_SEPARATION {
            et = if at(&u_kind, union_row[k], -1) == AFFAIR {
                EV_AFFAIR_END
            } else {
                EV_SEPARATION
            };
        }
        ev_type[py[k] as usize] = et;
        ev_time[py[k] as usize] = etime[k];
    }
    let kn: Vec<usize> = k1
        .iter()
        .copied()
        .filter(|&k| kind[k] == K_NEWCOMER)
        .collect(); // born elsewhere, before arriving
    for &k in &kn {
        ev_type[py_first[k] as usize] = EV_BIRTH;
        ev_time[py_first[k] as usize] = dob[ix(life_row[k], n_l)?];
    }
    let kv: Vec<usize> = k1.iter().copied().filter(|&k| vert_birth[k]).collect(); // infected at birth
    for &k in &kv {
        ev_type[py_first[k] as usize + 1] = EV_INFECTION;
        ev_time[py_first[k] as usize + 1] = etime[k];
    }

    // ------------------------------------------------------------ unions
    let ustart_k = first(n_u, keyed(&kind, &union_row, &[K_WEDDING, K_AFFAIR]));
    let usep_k = first(n_u, keyed(&kind, &union_row, &[K_SEPARATION]));
    // a death ends the union: the first death of the two partners in the month it ended
    let big = n_e as i64 + 1;
    let mut by_death = vec![false; n_u];
    let mut uend_k = vec![-1i64; n_u];
    let mut female_died = vec![false; n_u];
    for j in 0..n_u {
        let in_month = |dk: i64| dk >= 0 && at(&month, dk, -1) as f64 == dos[j];
        let dkf = at(&death_k, fr[j], -1);
        let dkm = at(&death_k, mr[j], -1);
        let cf = if in_month(dkf) { dkf } else { big };
        let cm = if in_month(dkm) { dkm } else { big };
        by_death[j] = u_end_event[j] == RU_PARTNER_DIED && cf.min(cm) < big;
        uend_k[j] = if usep_k[j] >= 0 {
            usep_k[j]
        } else if by_death[j] {
            cf.min(cm)
        } else {
            -1
        };
        female_died[j] = if by_death[j] {
            cf <= cm
        } else {
            at(&l_dod, fr[j], f64::NAN) == dos[j]
        };
    }
    // A2: an affair closed by the couple's wedding (no separation event)
    let a2: Vec<usize> = (0..n_u)
        .filter(|&j| {
            u_end_event[j] == RU_AFFAIR_ENDED && usep_k[j] < 0 && !dos[j].is_nan() && dos[j] >= t0f
        })
        .collect();
    let mut a2_k = vec![-1i64; n_u];
    if !a2.is_empty() {
        let mut wed: IdMap<(i64, i64, i64), i64> = IdMap::default();
        for k in (0..n_e).filter(|&k| kind[k] == K_WEDDING) {
            wed.insert((ev[k].life, ev[k].other, month[k]), k as i64);
        }
        for &j in &a2 {
            a2_k[j] = *wed
                .get(&(u_female[j], u_male[j], dos[j] as i64))
                .unwrap_or(&-1);
        }
        for j in 0..n_u {
            if a2_k[j] >= 0 {
                uend_k[j] = a2_k[j];
            }
        }
    }
    let mut end_type = vec![-1i8; n_u];
    let mut ustart = vec![0.0f64; n_u];
    let mut uend = vec![0.0f64; n_u];
    for j in 0..n_u {
        if !dos[j].is_nan() {
            end_type[j] = SEPARATED;
            if u_end_event[j] == RU_PARTNER_DIED {
                end_type[j] = if female_died[j] {
                    FEMALE_DIED
                } else {
                    MALE_DIED
                };
            }
        }
        if a2_k[j] >= 0 {
            end_type[j] = BECAME_MARRIAGE;
        }
        ustart[j] = if ustart_k[j] >= 0 {
            etime[ustart_k[j] as usize]
        } else {
            mid(dou[j])
        };
        uend[j] = if uend_k[j] >= 0 {
            etime[uend_k[j] as usize]
        } else {
            mid(dos[j])
        };
    }
    // children of each union, and each life's parents' union
    let grows = Rows::new(&pg_id);
    let pu_row: Vec<i64> = lives
        .iter()
        .map(|l| {
            let g = grows.get(l.pregnancy.unwrap_or(0));
            urows.get(at(&pg_union, g, 0))
        })
        .collect();
    let mut nkids = vec![0i64; n_u];
    for &r in pu_row.iter().filter(|&&r| r >= 0) {
        nkids[r as usize] += 1;
    }
    let unions = Unions {
        female: ukept.iter().map(|&j| fem[j]).collect(),
        male: ukept.iter().map(|&j| mal[j]).collect(),
        kind: ukept.iter().map(|&j| u_kind[j] as i8).collect(),
        start: ukept.iter().map(|&j| ustart[j]).collect(),
        end: ukept.iter().map(|&j| uend[j]).collect(),
        end_type: ukept.iter().map(|&j| end_type[j]).collect(),
        nkids: ukept.iter().map(|&j| nkids[j] as i16).collect(),
        start_ev: ukept.iter().map(|&j| at(&py, ustart_k[j], -1)).collect(),
        end_ev: ukept.iter().map(|&j| at(&py, uend_k[j], -1)).collect(),
        acts: vec![0.0; ukept.len()],
    };
    let union = |id: i64| at(&urow2u, urows.get(id), -1);
    // marriages that ended before the record with one partner kept: the other died before
    // the run, so the marriage is no row of `U` (dates at mid-month: no event of the run)
    let ej: Vec<usize> = (0..n_u)
        .filter(|&j| u_kind[j] == MARRIAGE && (fem[j] >= 0) != (mal[j] >= 0) && dos[j] < rsf)
        .collect();
    let earlier = Earlier {
        person: ej.iter().map(|&j| fem[j].max(mal[j])).collect(),
        partner_id: ej
            .iter()
            .map(|&j| if fem[j] >= 0 { u_male[j] } else { u_female[j] })
            .collect(),
        start: ej.iter().map(|&j| ustart[j]).collect(),
        end: ej.iter().map(|&j| uend[j]).collect(),
        end_type: ej.iter().map(|&j| end_type[j]).collect(),
    };

    // ------------------------------------------------------------ roles, union events
    // rows of (event, seq, person, role) / (event, seq, union, act), sorted below
    let mut roles: Vec<[i64; 4]> = Vec::new();
    let mut uev: Vec<[i64; 4]> = Vec::new();
    let pl: Vec<i64> = life_row.iter().map(|&r| at(&row2p, r, -1)).collect();
    let po: Vec<i64> = other_row.iter().map(|&r| at(&row2p, r, -1)).collect();
    let ur: Vec<i64> = union_row.iter().map(|&r| at(&urow2u, r, -1)).collect();
    let k1_of = |k_: i64| -> Vec<usize> { k1.iter().copied().filter(|&k| kind[k] == k_).collect() };
    for (k_, r_) in [
        (K_OUT, R_MIGRANT),
        (K_RETURN, R_RETURNER),
        (K_DEATH, R_DECEASED),
        (K_MISCARRIAGE, R_PREGNANT),
    ] {
        for k in k1_of(k_) {
            roles.push([py[k], 0, pl[k], r_]);
        }
    }
    for &k in &kn {
        roles.push([py_first[k], 0, pl[k], R_CHILD]);
    }
    for &k in &kn {
        roles.push([py[k], 0, pl[k], R_NEWCOMER]);
    }
    let k = k1_of(K_WEDDING);
    roles.extend(k.iter().map(|&k| [py[k], 0, pl[k], R_WIFE]));
    roles.extend(k.iter().map(|&k| [py[k], 1, po[k], R_HUSBAND]));
    uev.extend(k.iter().map(|&k| [py[k], 1, ur[k], 0]));
    let k = k1_of(K_AFFAIR);
    roles.extend(k.iter().map(|&k| [py[k], 0, pl[k], R_PARTNER]));
    roles.extend(k.iter().map(|&k| [py[k], 1, po[k], R_PARTNER]));
    uev.extend(k.iter().map(|&k| [py[k], 0, ur[k], 0]));
    let k = k1_of(K_SEPARATION);
    let aff = |k: usize| ev_type[py[k] as usize] == EV_AFFAIR_END;
    roles.extend(
        k.iter()
            .map(|&k| [py[k], 0, pl[k], if aff(k) { R_PARTNER } else { R_WIFE }]),
    );
    roles.extend(
        k.iter()
            .map(|&k| [py[k], 1, po[k], if aff(k) { R_PARTNER } else { R_HUSBAND }]),
    );
    uev.extend(k.iter().map(|&k| [py[k], 0, ur[k], 2]));
    let k = k1_of(K_CONCEPTION);
    roles.extend(k.iter().map(|&k| [py[k], 0, pl[k], R_PREGNANT]));
    roles.extend(
        k.iter()
            .filter(|&&k| po[k] >= 0)
            .map(|&k| [py[k], 1, po[k], R_FATHER]),
    );
    uev.extend(
        k.iter()
            .filter(|&&k| ur[k] >= 0)
            .map(|&k| [py[k], 0, ur[k], 1]),
    );
    let k = k1_of(K_BIRTH);
    let mut dad = Vec::with_capacity(k.len());
    let mut cu = Vec::with_capacity(k.len());
    for &k in &k {
        let child = ix(life_row[k], n_l)?;
        dad.push(person(l_father[child]));
        cu.push(at(&urow2u, pu_row[child], -1));
    }
    roles.extend(k.iter().map(|&k| [py[k], 0, pl[k], R_CHILD]));
    roles.extend(
        k.iter()
            .filter(|&&k| po[k] >= 0)
            .map(|&k| [py[k], 1, po[k], R_MOTHER]),
    );
    roles.extend(
        k.iter()
            .zip(&dad)
            .filter(|(_, d)| **d >= 0)
            .map(|(&k, &d)| [py[k], 2, d, R_FATHER]),
    );
    uev.extend(
        k.iter()
            .zip(&cu)
            .filter(|(_, c)| **c >= 0)
            .map(|(&k, &c)| [py[k], 0, c, 1]),
    );
    roles.extend(kv.iter().map(|&k| [py_first[k] + 1, 0, pl[k], R_INFECTED]));
    roles.extend(kv.iter().map(|&k| [py_first[k] + 1, 1, po[k], R_SOURCE]));
    let k: Vec<usize> = k1
        .iter()
        .copied()
        .filter(|&k| kind[k] == K_TRANSMISSION || kind[k] == K_RANDOM)
        .collect();
    roles.extend(k.iter().map(|&k| [py[k], 0, pl[k], R_INFECTED]));
    roles.extend(
        k.iter()
            .filter(|&&k| po[k] >= 0)
            .map(|&k| [py[k], 1, po[k], R_SOURCE]),
    );
    let kt: Vec<usize> = k
        .iter()
        .copied()
        .filter(|&k| kind[k] == K_TRANSMISSION)
        .collect();
    if !kt.is_empty() {
        // the couple's union with the month's acts: formed before the month (as the engine's
        // coital acts, sim.rs `current`: an affair that becomes a marriage this month, not the
        // marriage; 2026-12-04), open in it (one not ending then first, then the lowest ID)
        // each couple's unions (kept), as a chain: its first, then `next` (usize::MAX ends it)
        let mut head: IdMap<(i64, i64), usize> = IdMap::default();
        let mut next = vec![usize::MAX; n_u];
        for &j in ukept.iter().rev() {
            if let Some(h) = head.insert((u_female[j], u_male[j]), j) {
                next[j] = h;
            }
        }
        let chain = |key: (i64, i64)| {
            std::iter::successors(head.get(&key).copied(), |&j| {
                Some(next[j]).filter(|&n| n != usize::MAX)
            })
        };
        for &kk in &kt {
            let (x, y, m) = (ev[kk].life, ev[kk].other, month[kk] as f64);
            let tu = chain((x, y))
                .chain(chain((y, x)))
                .filter(|&j| dou[j] < m && (dos[j].is_nan() || dos[j] >= m))
                .min_by_key(|&j| (dos[j] == m, uid[j]))
                .map_or(-1, |j| urow2u[j]);
            if tu >= 0 {
                uev.push([py[kk], 0, tu, 1]);
            }
        }
    }
    // children who move at a wedding or separation
    let mk: Vec<i64> = mv.iter().map(|m| m.event as i64 - 1).collect();
    let mrec: Vec<bool> = mk.iter().map(|&k| k >= first_rec as i64).collect();
    let mlife: Vec<i64> = mv.iter().map(|m| lrows.get(m.life)).collect();
    for i in 0..mv.len() {
        let k = mk[i];
        let mover = mrec[i]
            && matches!(kind[k.max(0) as usize], K_WEDDING | K_SEPARATION)
            && mlife[i] != at(&life_row, k, -1)
            && mlife[i] != at(&other_row, k, -1);
        if mover {
            let p = row2p[ix(mlife[i], n_l)?];
            roles.push([py[k as usize], 2 + i as i64, p, R_MOVER]);
        }
    }
    // unions ended by a death or by the couple's wedding (A2)
    for &j in &ukept {
        if uend_k[j] >= 0 && by_death[j] && py[uend_k[j] as usize] >= 0 {
            let survivor = if female_died[j] { mal[j] } else { fem[j] };
            let role = if u_kind[j] == MARRIAGE {
                R_SPOUSE_SURVIVES
            } else {
                R_PARTNER_SURVIVES
            };
            roles.push([py[uend_k[j] as usize], 1 + urow2u[j], survivor, role]);
        }
    }
    for &j in &ukept {
        if uend_k[j] >= 0 && by_death[j] && py[uend_k[j] as usize] >= 0 {
            uev.push([py[uend_k[j] as usize], 1 + urow2u[j], urow2u[j], 2]);
        }
    }
    for &j in &ukept {
        if a2_k[j] >= 0 && py[a2_k[j] as usize] >= 0 {
            uev.push([py[a2_k[j] as usize], 0, urow2u[j], 2]);
        }
    }

    // ------------------------------------------------------------ pregnancies
    let ffr: Vec<i64> = fe.iter().map(|e| lrows.get(e.female)).collect();
    let pre: Vec<usize> = (0..fe.len())
        .filter(|&i| fe_doe[i] < t0f && ffr[i] >= 0)
        .collect();
    let last0 = last_per_woman(n_l, &pre, &ffr, &fe_doe, &fe_id); // each woman's last event before the run
    let mut g0: Vec<usize> = last0
        .into_iter()
        .filter(|&i| {
            (fe_code[i] == F_CONC_BIRTH || fe_code[i] == F_CONC_MISC) && keep[ffr[i] as usize]
        })
        .collect();
    g0.sort_by_key(|&i| row2p[ffr[i] as usize]);
    let mut g_woman: Vec<i64> = g0.iter().map(|&i| row2p[ffr[i] as usize]).collect();
    g_woman.extend(kc.iter().map(|&k| pl[k]));
    let mut g_union: Vec<i64> = g0.iter().map(|&i| union(fe_union[i])).collect();
    g_union.extend(kc.iter().map(|&k| ur[k]));
    let mut g_start: Vec<f64> = g0.iter().map(|&i| mid(fe_doe[i])).collect();
    g_start.extend(kc.iter().map(|&k| etime[k]));
    let mut g_start_k: Vec<i64> = vec![-1; g0.len()];
    g_start_k.extend(kc.iter().map(|&k| k as i64));
    let n_g = g_woman.len();
    let mut g_end = vec![f64::NAN; n_g];
    let mut g_out = vec![-1i8; n_g];
    let mut g_end_k = vec![-1i64; n_g];
    // each miscarriage or birth ends the woman's latest pregnancy
    let w = n_e as i64 + 2;
    let gkey: Vec<i64> = (0..n_g)
        .map(|g| g_woman[g] * w + (g_start_k[g] + 1))
        .collect();
    let mut gord: Vec<usize> = (0..n_g).collect();
    gord.sort_by_key(|&g| gkey[g]);
    let sorted: Vec<i64> = gord.iter().map(|&g| gkey[g]).collect();
    let mut unmatched = 0usize;
    let mut gx: Vec<usize> = Vec::new();
    for k in 0..n_e {
        let miscarriage = kind[k] == K_MISCARRIAGE;
        if !(miscarriage || (kind[k] == K_BIRTH && ev[k].other > 0)) {
            continue;
        }
        let x_woman = if miscarriage { pl[k] } else { po[k] };
        let key = x_woman * w + (k as i64 + 1);
        let jx = sorted.partition_point(|&x| x < key) as i64 - 1;
        if n_g == 0 {
            return Err(Error(format!(
                "event {} ends a pregnancy, but there are none",
                k + 1
            )));
        }
        if jx >= 0 && g_woman[gord[jx as usize]] == x_woman {
            let g = gord[jx as usize];
            g_end_k[g] = k as i64;
            g_end[g] = etime[k];
            g_out[g] = if miscarriage { 1 } else { 0 };
            gx.push(g);
        } else {
            unmatched += 1;
        }
    }
    let mut seen = vec![false; n_g];
    let distinct = gx
        .iter()
        .filter(|&&g| !std::mem::replace(&mut seen[g], true))
        .count();
    let unmatched_pregnancy_ends = unmatched + gx.len() - distinct;
    // a pregnancy still under way when the woman died ends with her death
    let mut woman_death = Vec::with_capacity(n_g);
    for &x in &g_woman {
        woman_death.push(death_k[kept[ix(x, kept.len())?]]);
    }
    for g in 0..n_g {
        if g_end_k[g] < 0 && woman_death[g] >= 0 {
            g_end_k[g] = woman_death[g];
            g_end[g] = etime[g_end_k[g] as usize];
            g_out[g] = 2;
        }
    }
    let pregnancies = Pregnancies {
        start_ev: g_start_k.iter().map(|&k| at(&py, k, -1)).collect(),
        end_ev: g_end_k.iter().map(|&k| at(&py, k, -1)).collect(),
        woman: g_woman,
        union: g_union,
        start: g_start,
        end: g_end,
        outcome: g_out,
    };
    let mut epg: Vec<[i64; 3]> = Vec::new();
    for (g, &e) in pregnancies.start_ev.iter().enumerate() {
        if e >= 0 {
            epg.push([e, 0, g as i64]);
        }
    }
    for (g, &e) in pregnancies.end_ev.iter().enumerate() {
        if e >= 0 {
            epg.push([e, 2, g as i64]);
        }
    }
    epg.sort_by_key(|r| (r[0], r[1]));
    let ev_pregnancy = epg.into_iter().map(|[e, act, g]| [e, g, act]).collect();

    // ------------------------------------------------------------ people
    let mut fert = vec![F_INIT; n_l];
    let mut fert_t = vec![f64::NAN; n_l];
    let mut fert_union = vec![-1i64; n_l];
    let allf: Vec<usize> = (0..fe.len()).filter(|&i| ffr[i] >= 0).collect();
    for i in last_per_woman(n_l, &allf, &ffr, &fe_doe, &fe_id) {
        let r = ffr[i] as usize;
        fert[r] = fe_code[i] as i8;
        fert_t[r] = mid(fe_doe[i]);
        fert_union[r] = union(fe_union[i]);
    }
    let mut preg = vec![-1i64; n_l];
    for g in 0..n_g {
        if pregnancies.end[g].is_nan() {
            preg[kept[ix(pregnancies.woman[g], kept.len())?]] = g as i64;
        }
    }
    let mut n_marr = vec![0i16; n_l];
    let mut n_aff = vec![0i16; n_l];
    for (typ, arr) in [(MARRIAGE, &mut n_marr), (AFFAIR, &mut n_aff)] {
        for &j in ukept
            .iter()
            .filter(|&&j| dos[j].is_nan() && u_kind[j] == typ)
        {
            arr[fr[j] as usize] = arr[fr[j] as usize].wrapping_add(1);
            arr[mr[j] as usize] = arr[mr[j] as usize].wrapping_add(1);
        }
    }
    let mut last_t = vec![f64::NEG_INFINITY; n_l];
    for r in [&life_row, &other_row] {
        for k in (0..n_e).filter(|&k| r[k] >= 0) {
            let x = &mut last_t[r[k] as usize];
            *x = maximum(*x, etime[k]);
        }
    }
    for i in (0..mv.len()).filter(|&i| mlife[i] >= 0) {
        let x = &mut last_t[mlife[i] as usize];
        *x = maximum(*x, etime[mk[i] as usize]);
    }
    let mut lost_mothers = LostMothers::default();
    for (p, &i) in kept.iter().enumerate() {
        // (not an `if let … && …`: the browser build's compiler does not have it)
        let m = match usize::try_from(lrows.get(l_mother[i])) {
            Ok(m) if l_dod[m] < rsf => m,
            _ => continue,
        };
        lost_mothers.child.push(p as i64);
        lost_mothers.mother.push(row2p[m]);
        lost_mothers.mother_id.push(l_mother[i]);
        lost_mothers.died.push(dod[m]);
    }
    let people = People {
        sex: kept.iter().map(|&i| lives[i].sex.code() as i8).collect(),
        dob: kept.iter().map(|&i| dob[i]).collect(),
        sex_drive: kept.iter().map(|&i| lives[i].sex_drive as i8).collect(),
        circ: vec![0; kept.len()],
        mother: kept.iter().map(|&i| person(l_mother[i])).collect(),
        father: kept.iter().map(|&i| person(l_father[i])).collect(),
        parent_union: kept.iter().map(|&i| at(&urow2u, pu_row[i], -1)).collect(),
        status: kept
            .iter()
            .map(|&i| {
                if l_dod[i].is_nan() {
                    l_status[i] as i8
                } else {
                    DEAD as i8
                }
            })
            .collect(),
        hh: kept.iter().map(|&i| l_hh[i] - 1).collect(),
        home: kept.iter().map(|&i| l_home[i] - 1).collect(),
        entry: kept.iter().map(|&i| l_entry[i] as i8).collect(),
        dod: kept.iter().map(|&i| dod[i]).collect(),
        cause: kept.iter().map(|&i| l_cause[i] as i8).collect(),
        hiv: kept.iter().map(|&i| has_doi[i]).collect(),
        doi: kept.iter().map(|&i| doi[i]).collect(),
        seed_inf: kept.iter().map(|&i| noev[i]).collect(),
        infected_by: kept.iter().map(|&i| person(l_inf_by[i])).collect(),
        fert: kept.iter().map(|&i| fert[i]).collect(),
        fert_t: kept.iter().map(|&i| fert_t[i]).collect(),
        fert_union: kept.iter().map(|&i| fert_union[i]).collect(),
        preg: kept.iter().map(|&i| preg[i]).collect(),
        n_marr: kept.iter().map(|&i| n_marr[i]).collect(),
        n_aff: kept.iter().map(|&i| n_aff[i]).collect(),
        last_t: kept.iter().map(|&i| last_t[i]).collect(),
    };
    let life_id = kept.iter().map(|&i| lid[i]).collect();
    let union_id = ukept.iter().map(|&j| uid[j]).collect();

    // ------------------------------------------------------------ households
    let s_k: Vec<i64> = hh.iter().map(|h| h.start_event as i64 - 1).collect();
    let e_k: Vec<i64> = hh.iter().map(|h| h.end_event as i64 - 1).collect();
    let hstart: Vec<f64> = s_k
        .iter()
        .map(|&k| if k >= 0 { at(&etime, k, 0.0) } else { yr(t0f) })
        .collect();
    let hend: Vec<f64> = e_k
        .iter()
        .map(|&k| if k >= 0 { at(&etime, k, 0.0) } else { f64::NAN })
        .collect();
    let mut h_last = hstart.clone();
    let sides: [fn(&Move) -> u32; 2] = [|m| m.from, |m| m.to];
    for side in sides {
        for (i, m) in mv.iter().enumerate() {
            let h = side(m);
            if h > 0 {
                let x = &mut h_last[h as usize - 1];
                *x = maximum(*x, etime[mk[i] as usize]);
            }
        }
    }
    let households = Households {
        start: hstart,
        end: hend,
        pos: hh.iter().map(|h| h.place).collect(),
        size: hh.iter().map(|h| h.size as i32).collect(),
        start_ev: s_k.iter().map(|&k| at(&py, k, -1)).collect(),
        end_ev: e_k.iter().map(|&k| at(&py, k, -1)).collect(),
        last_t: h_last,
    };

    // ------------------------------------------------------------ the log's lists
    let roles = sort_by_event(roles)
        .into_iter()
        .map(|r| [r[0], r[2], r[3]])
        .collect();
    let uevents = sort_by_event(uev)
        .into_iter()
        .map(|r| [r[0], r[2], r[3]])
        .collect();
    let mut moves = Vec::new();
    for (i, m) in mv.iter().enumerate().filter(|(i, _)| mrec[*i]) {
        moves.push([
            py[mk[i] as usize],
            row2p[ix(mlife[i], n_l)?],
            m.from as i64 - 1,
            m.to as i64 - 1,
        ]);
    }
    let mut ev_cause = Vec::new();
    for k in k1_of(K_DEATH) {
        ev_cause.push([py[k], l_cause[ix(life_row[k], n_l)?]]);
    }

    // ------------------------------------------------------------ the record's start
    let n0 = s.lives;
    if n0 > n_l || s.hh.len() < n0 || s.status.len() < n0 {
        return Err(Error(format!(
            "the record's start has {n0} lives, of {n_l}, with {} households and {} statuses",
            s.hh.len(),
            s.status.len()
        )));
    }
    let n_persons = keep[..n0].iter().filter(|&&x| x).count();
    let k0 = &kept[..n_persons];
    let dead0: Vec<bool> = k0
        .iter()
        .map(|&i| !l_dod[i].is_nan() && l_dod[i] < rsf)
        .collect();
    let fr0 = first_rec as i64;
    let inf_rec = |i: usize| inf_k[i] >= fr0 || (vertical[i] && birth_k[i] >= fr0);
    let alive0: Vec<i64> = (0..n_persons)
        .filter(|&p| !dead0[p])
        .map(|p| p as i64)
        .collect();
    let rec0 = Rec0 {
        n_persons,
        hh: k0.iter().map(|&i| s.hh[i] as i64 - 1).collect(),
        status: k0
            .iter()
            .zip(&dead0)
            .map(|(&i, &d)| if d { DEAD as i8 } else { s.status[i] as i8 })
            .collect(),
        households: (0..n_h)
            .filter(|&h| s_k[h] < fr0 && (e_k[h] < 0 || e_k[h] >= fr0))
            .map(|h| h as i64)
            .collect(),
        unions: ukept
            .iter()
            .enumerate()
            .filter(|&(_, &j)| dou[j] < rsf && (dos[j].is_nan() || dos[j] >= rsf))
            .map(|(u, _)| u as i64)
            .collect(),
        pregnancies: (0..n_g)
            .filter(|&g| g_start_k[g] < fr0 && (g_end_k[g] < 0 || g_end_k[g] >= fr0))
            .map(|g| g as i64)
            .collect(),
        hiv: alive0
            .iter()
            .copied()
            .filter(|&p| {
                let i = k0[p as usize];
                has_doi[i] && !inf_rec(i)
            })
            .collect(),
        persons: alive0,
    };

    Ok(Population {
        people,
        unions,
        households,
        pregnancies,
        ev_type,
        ev_time,
        roles,
        uevents,
        moves,
        ev_cause,
        ev_pregnancy,
        omitted_transmissions,
        omitted_conceptions,
        unmatched_pregnancy_ends,
        life_id,
        union_id,
        rec0,
        earlier,
        lost_mothers,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rows_are_numpy_searchsorted_matches() {
        let ids = [3, 5, 9];
        assert_eq!(
            [0, 3, 4, 5, 9, 10, -2].map(|i| row(&ids, i)),
            [-1, 0, -1, 1, 2, -1, -1]
        );
        assert_eq!(row(&[], 3), -1);
    }

    #[test]
    fn indices_count_from_the_end_as_in_numpy() {
        assert_eq!(ix(-1, 4), Ok(3));
        assert_eq!(ix(2, 4), Ok(2));
        assert!(ix(4, 4).is_err() && ix(-5, 4).is_err() && ix(-1, 0).is_err());
    }

    #[test]
    fn first_occurrence_and_maximum() {
        let pairs = [(1, 10), (-1, 11), (1, 12), (0, 13)].into_iter();
        assert_eq!(first(3, pairs), vec![13, 10, -1]);
        assert!(maximum(f64::NAN, 1.0).is_nan() && maximum(1.0, f64::NAN).is_nan());
        assert_eq!(maximum(f64::NEG_INFINITY, -2.0), -2.0);
    }

    #[test]
    fn the_last_event_of_each_woman() {
        let woman = [2, 0, 2, 0, -1];
        let doe = [5.0, 7.0, 5.0, 6.0, 9.0];
        let id = [1, 2, 3, 4, 5];
        assert_eq!(
            last_per_woman(3, &[0, 1, 2, 3], &woman, &doe, &id),
            vec![1, 2]
        );
    }
}
