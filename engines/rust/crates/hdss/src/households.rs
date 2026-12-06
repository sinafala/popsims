//! The household HDSS of the SPEHS tab: fieldwork that visits households on a route, with an HIV
//! serosurvey and verbal autopsy, observing one run's record.
//!
//! **This is the reference implementation** (Sam's decision, 2026-12-03, `docs/decisions.md`).
//! It began as an exact port of the app's `spehs/hdss.py` (`observe`, `serosurvey`,
//! `verbal_autopsy`, `observed_rates`, `rounds_summary`) and the parts of `spehs/history.py` it
//! reads (`record_households`, `moves`, `residences`, `area_episodes`, `rates_from_periods`,
//! `exposure`, `true_rates`). It now fixes the Python's oddities (below), so it no longer
//! matches the Python, which stays as it was.
//!
//! # Fixes to the Python
//!
//! 1. **Babies observed from birth** (the fixed point below): iterated until a pass changes
//!    nothing, with [`MAX_BABY_PASSES`] as a guard (an error if it is ever reached). The Python
//!    stops after 6 passes, and then mixes two passes' outputs.
//! 2. **Times are compared exactly**, by (person or household, time). The Python searched
//!    double keys `id · BIG + t`, which merge times closer than about 1e-10 years (the keys'
//!    rounding) and can order them wrongly.
//! 3. **The serosurvey and verbal autopsy draw only the uniforms they use:** nothing when off;
//!    a test's result only for a test accepted; a cause only for an interview done. The Python
//!    drew a result for every test offered and a cause for every recorded death, VA on or off.
//! 4. **True rates count births per baby** (a period in the area that begins with a birth),
//!    as the observed rates do. The Python counted the mothers' roles at those births.
//! 5. **The household a period ends in**, when a person's residences end at the same instant
//!    as the period, is the earliest of them (a stable order): the household lived in before
//!    a move at that same instant. The Python's unstable `np.argsort` chose arbitrarily.
//! 6. **A birth at the instant the mother's observed period ends** is inside it (Sam,
//!    2026-12-06), as in the Projection tab's HDSS (`fieldwork`): a baby born as its mother dies
//!    would be observed from birth, reported with her death. The Python required the birth to
//!    fall strictly before the period's end. No run seen has such a birth (every event has its
//!    own exact time: none in 45,000 births of v0.0, v0.1 and v0.3), so no result moves.
//!
//! # The fieldwork (from the Python's docstring)
//!
//! - Rounds start every 1 / rounds-per-year years from time 0 (round 0 is the initial census);
//!   their fieldwork lasts a set number of months. Each household has a fixed place on the
//!   route and is visited on the same day of every round. A new household takes the place of
//!   the one it split from. Each round gets a found rate, drawn uniformly between two limits;
//!   a household is found or missed as a whole. An emptied household is still visited for up to
//!   [`DEATH_ROUNDS`] rounds, so the neighbours can report a death.
//! - At a visit that finds a household: everyone living there is observed; a person seen for the
//!   first time is enrolled; deaths, departures and births since the last visit are recorded
//!   with their dates.
//! - Observed periods begin at birth (a baby born inside one of its mother's observed periods)
//!   or at the first observation, and end at a recorded death, a recorded out-migration (its
//!   date), or the last observation. A short absence that no visit noticed does not break a
//!   period. Deaths and departures after the household's last visit are not recorded.
//!
//! # How it works
//!
//! - **Searches.** Visits, observations, periods in the area and residences are each sorted by
//!   (household or person, time), and found by binary search on that pair, compared exactly
//!   (fix 2). Where both sides are sorted (each observation's period) one walk through both
//!   replaces the searches.
//! - **Sorts** are stable, with numpy's order of doubles (NaN last).
//! - **Sums.** Exposures are summed pairwise, as numpy does ([`np_sum`]): more accurate than a
//!   running sum.
//! - **Babies from birth.** Whether a baby is observed from birth depends on its mother's
//!   observed period, which depends on whether *she* was observed from birth, and so on up the
//!   line. The rules run as a Jacobi iteration: every pass recomputes every period from the
//!   previous pass's `from_birth` and `report_v` (the period-level rules over every period, the
//!   baby rules over the babies only, as only their entries can change), until a pass changes
//!   nothing (fix 1). A baby's status depends only on its mother's, so each pass settles one
//!   more generation of a chain of babies whose status hangs on their mothers': it converges
//!   in one pass more than the longest such chain (two passes in the app's settings).
//!   [`HouseholdObservation::passes`] says how many it took.
//!
//! # Randomness
//!
//! The draws, in order: the rounds' found rates (one per round); one per visit, in the order
//! the visits are built (households ascending, then rounds); the serosurvey's acceptances (one
//! per test offered), then one per test accepted, for its result (none if it is off); the
//! verbal autopsy's completions (one per recorded death), then one per interview done, for its
//! cause (none if it is off). A [`Uniforms`] gives them: the app's [`prng::Rng`], or [`Given`]
//! numbers (in the tests).
//!
//! Times are in years since the record's start. Indices are 0-based, -1 for none.

use std::cmp::Ordering;

use prng::Rng;

use crate::analysis::{Rates, group};
use crate::fieldwork::{DEATH_ROUNDS, Fieldwork};

/// Status at the record's start: resident (`population.RES`).
pub const RES: i64 = 0;
/// Event type: the record's start (`population.EV_INITIATE`).
pub const EV_INITIATE: i64 = 1;
/// Event type: a birth (`population.EV_BIRTH`).
pub const EV_BIRTH: i64 = 2;
/// Event type: a death (`population.EV_DEATH`).
pub const EV_DEATH: i64 = 3;
/// Event type: out-migration (`population.EV_OUT`).
pub const EV_OUT: i64 = 6;
/// An observed period's stop at the last observation (`population.EV_OBS`).
pub const EV_OBS: i64 = 8;
/// Cause of death: AIDS (`population.C_AIDS`).
pub const C_AIDS: i64 = 2;
/// A person's role in an event: the mother of a birth (`population.R_MOTHER`).
pub const R_MOTHER: i64 = 1;
/// A test result: positive (`hdss.T_POS`).
pub const T_POS: i8 = 1;
/// A test result: negative (`hdss.T_NEG`).
pub const T_NEG: i8 = 0;
/// A test offered and refused (`hdss.T_REFUSED`).
pub const T_REFUSED: i8 = -1;
/// A verbal autopsy's cause: no VA (the Python's `""`).
pub const VA_NONE: u8 = 0;
/// A verbal autopsy's cause: AIDS.
pub const VA_AIDS: u8 = 1;
/// A verbal autopsy's cause: other.
pub const VA_OTHER: u8 = 2;
/// A guard on the passes of the babies' fixed point: [`observe`] returns an error if it has not
/// converged after this many. It converges in one pass more than the longest chain of
/// generations born under observation, so this is never reached by a real record. (The Python
/// stopped after 6.)
pub const MAX_BABY_PASSES: usize = 1000;

const NONE: i64 = -1;

// ---------------------------------------------------------------------------------- input

/// A run's record as plain arrays: what the Python reads from a simulation object `sim`.
#[derive(Clone, Copy, Debug)]
pub struct Record<'a> {
    /// Years recorded (`sim.horizon`).
    pub horizon: f64,
    /// Each person's mother, -1 if none (`P.mother`).
    pub mother: &'a [i64],
    /// Date of birth (`P.dob`).
    pub dob: &'a [f64],
    /// Sex: 0 female, 1 male (`P.sex`).
    pub sex: &'a [i64],
    /// Ever infected by the end (`P.hiv`).
    pub hiv: &'a [bool],
    /// Date of infection, NaN if none (`P.doi`).
    pub doi: &'a [f64],
    /// Cause of death; [`C_AIDS`] for AIDS (`P.cause`).
    pub cause: &'a [i64],
    /// Each household's place on the route, in [0, 1) (`H.pos`).
    pub h_pos: &'a [f64],
    /// When each household began (`H.start`).
    pub h_start: &'a [f64],
    /// When it emptied, NaN if it had not (`H.end`).
    pub h_end: &'a [f64],
    /// The event that began it, -1 if before the record (`H.start_ev`).
    pub h_start_ev: &'a [i64],
    /// People alive at the record's start (`rec0["persons"]`).
    pub persons0: &'a [i64],
    /// Household at the start, by person (`rec0["hh"]`).
    pub hh0: &'a [i64],
    /// Status at the start, by person; [`RES`] resident (`rec0["status"]`).
    pub status0: &'a [i64],
    /// Households at the start (`rec0["households"]`).
    pub households0: &'a [i64],
    /// Each event's type (`sim.ev_type`); event 0 is the record's start.
    pub ev_type: &'a [i64],
    /// Each event's time (`sim.ev_time`).
    pub ev_time: &'a [f64],
    /// Moves `(event, person, from household, to household)`, -1 for none (`sim.moves`).
    pub moves: &'a [[i64; 4]],
    /// Roles `(event, person, role)` (`sim.roles`). Not read here (the HDSS and the rates
    /// need none); the SPEHR tables read them through this record, and [`Record::check`]
    /// checks them.
    pub roles: &'a [[i64; 3]],
}

impl Record<'_> {
    /// Checks that the arrays agree in length and every index is in range.
    pub fn check(&self) -> Result<(), String> {
        let n = self.mother.len();
        let same = |l: usize| l == n;
        if !(same(self.dob.len())
            && same(self.sex.len())
            && same(self.hiv.len())
            && same(self.doi.len())
            && same(self.cause.len()))
        {
            return Err("the person columns differ in length".into());
        }
        let h = self.h_pos.len();
        if self.h_start.len() != h || self.h_end.len() != h || self.h_start_ev.len() != h {
            return Err("the household columns differ in length".into());
        }
        let e = self.ev_type.len();
        if self.ev_time.len() != e || e == 0 {
            return Err("the event log is empty, or its columns differ in length".into());
        }
        let person = |p: i64| p >= 0 && (p as usize) < n;
        let household = |x: i64| x >= -1 && x < h as i64;
        let event = |x: i64| x >= 0 && (x as usize) < e;
        if self.mother.iter().any(|&m| m != NONE && !person(m)) {
            return Err("a mother is not a person".into());
        }
        let n0 = self.status0.len().min(self.hh0.len());
        for &p in self.persons0 {
            if !person(p) || p as usize >= n0 {
                return Err(format!("person {p} at the start is out of range"));
            }
            if self.status0[p as usize] == RES && !household(self.hh0[p as usize]) {
                return Err(format!(
                    "person {p}'s household at the start is out of range"
                ));
            }
        }
        if self.households0.iter().any(|&x| x < 0 || !household(x)) {
            return Err("a household at the start is out of range".into());
        }
        for m in self.moves {
            if !event(m[0]) || !person(m[1]) || !household(m[2]) || !household(m[3]) {
                return Err(format!("move {m:?} is out of range"));
            }
        }
        for r in self.roles {
            if !event(r[0]) || !person(r[1]) {
                return Err(format!("role {r:?} is out of range"));
            }
        }
        Ok(())
    }
}

/// HIV testing at found visits (`hdss.Serosurvey`): in rounds where round % every == offset,
/// every resident aged min_age to max_age who is found is offered a test and accepts with
/// probability consent; results have the given sensitivity and specificity.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Serosurvey {
    /// Test in every `every`-th round (at least 1).
    pub every: i64,
    /// … the rounds with this remainder.
    pub offset: f64,
    /// Youngest age tested.
    pub min_age: f64,
    /// Age from which no one is tested.
    pub max_age: f64,
    /// Probability of accepting the test.
    pub consent: f64,
    /// Probability a positive tests positive.
    pub sensitivity: f64,
    /// Probability a negative tests negative.
    pub specificity: f64,
    /// Whether there is a serosurvey.
    pub enabled: bool,
}

impl Default for Serosurvey {
    fn default() -> Self {
        Serosurvey {
            every: 2,
            offset: 0.0,
            min_age: 15.0,
            max_age: 50.0,
            consent: 0.8,
            sensitivity: 1.0,
            specificity: 1.0,
            enabled: true,
        }
    }
}

/// A VA interview for a recorded death (`hdss.VerbalAutopsy`), done with probability
/// completion at the visit that recorded it. It assigns AIDS to a true AIDS death with
/// probability sensitivity, and other to a true other death with probability specificity.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct VerbalAutopsy {
    /// Probability the interview is done.
    pub completion: f64,
    /// Probability an AIDS death is classed AIDS.
    pub sensitivity: f64,
    /// Probability another death is classed other.
    pub specificity: f64,
    /// Whether there are verbal autopsies.
    pub enabled: bool,
}

impl Default for VerbalAutopsy {
    fn default() -> Self {
        VerbalAutopsy {
            completion: 0.9,
            sensitivity: 0.8,
            specificity: 0.9,
            enabled: true,
        }
    }
}

/// A source of uniform doubles in [0, 1).
pub trait Uniforms {
    /// The next uniform.
    fn uniform(&mut self) -> f64;
}

impl Uniforms for Rng {
    fn uniform(&mut self) -> f64 {
        Rng::uniform(self)
    }
}

/// Given uniforms, consumed in order: NaN once they run out ([`Given::short`] then says so).
#[derive(Clone, Debug)]
pub struct Given<'a> {
    u: &'a [f64],
    used: usize,
}

impl<'a> Given<'a> {
    /// The numbers `u`, from the first.
    pub fn new(u: &'a [f64]) -> Self {
        Given { u, used: 0 }
    }

    /// How many were asked for.
    pub fn used(&self) -> usize {
        self.used
    }

    /// Whether more were asked for than given.
    pub fn short(&self) -> bool {
        self.used > self.u.len()
    }
}

impl Uniforms for Given<'_> {
    fn uniform(&mut self) -> f64 {
        let x = self.u.get(self.used).copied().unwrap_or(f64::NAN);
        self.used += 1;
        x
    }
}

// ---------------------------------------------------------------------------------- helpers

/// `<` for sorting and searching doubles, as numpy's: NaN after every number.
fn lt(a: f64, b: f64) -> bool {
    a < b || (b.is_nan() && !a.is_nan())
}

/// The order of doubles of [`lt`].
fn order(a: f64, b: f64) -> Ordering {
    if lt(a, b) {
        Ordering::Less
    } else if lt(b, a) {
        Ordering::Greater
    } else {
        Ordering::Equal
    }
}

/// Whether `(id, time)` pair `a` comes before `b`: by the id, then exactly by the time ([`lt`]).
/// Every search here is on such pairs (fix 2).
fn before(a: (i64, f64), b: (i64, f64)) -> bool {
    a.0 < b.0 || (a.0 == b.0 && lt(a.1, b.1))
}

/// The number of rows `i` in `rows` (sorted by [`before`] of `key(i)`) that come before `x`:
/// the first at or after `x`.
fn first_at_or_after(rows: &[usize], key: impl Fn(usize) -> (i64, f64), x: (i64, f64)) -> usize {
    rows.partition_point(|&i| before(key(i), x))
}

/// The number of rows `i` that are at or before `x`: the first after `x`.
fn first_after(rows: &[usize], key: impl Fn(usize) -> (i64, f64), x: (i64, f64)) -> usize {
    rows.partition_point(|&i| !before(x, key(i)))
}

/// `np.maximum`: NaN if either is.
fn maximum(a: f64, b: f64) -> f64 {
    if a >= b || a.is_nan() { a } else { b }
}

/// `np.minimum`: NaN if either is.
fn minimum(a: f64, b: f64) -> f64 {
    if a <= b || a.is_nan() { a } else { b }
}

/// numpy's sum of a contiguous array of doubles, to the bit: pairwise summation, with blocks of
/// up to 128 summed by eight accumulators (`pairwise_sum_DOUBLE` in numpy's loops).
pub fn np_sum(a: &[f64]) -> f64 {
    let n = a.len();
    if n < 8 {
        let mut res = 0.0;
        for &x in a {
            res += x;
        }
        res
    } else if n <= 128 {
        let mut r = [0.0; 8];
        r.copy_from_slice(&a[..8]);
        let whole = n - n % 8;
        let mut i = 8;
        while i < whole {
            for (j, rj) in r.iter_mut().enumerate() {
                *rj += a[i + j];
            }
            i += 8;
        }
        let mut res = ((r[0] + r[1]) + (r[2] + r[3])) + ((r[4] + r[5]) + (r[6] + r[7]));
        for &x in &a[whole..] {
            res += x;
        }
        res
    } else {
        let mut n2 = n / 2;
        n2 -= n2 % 8;
        np_sum(&a[..n2]) + np_sum(&a[n2..])
    }
}

/// The permutation that sorts `0..n` stably by `cmp`.
fn sorted_by(n: usize, cmp: impl Fn(usize, usize) -> Ordering) -> Vec<usize> {
    let mut idx: Vec<usize> = (0..n).collect();
    idx.sort_by(|&a, &b| cmp(a, b));
    idx
}

fn take<T: Copy>(v: &[T], idx: &[usize]) -> Vec<T> {
    idx.iter().map(|&i| v[i]).collect()
}

fn at<T: Copy>(v: &[T], i: i64) -> T {
    v[i as usize]
}

// ---------------------------------------------------------------------------------- history

/// Households in the record: those at its start and those begun in it, ascending
/// (`history.record_households`).
pub fn record_households(rec: &Record) -> Vec<i64> {
    let mut h: Vec<i64> = rec.households0.to_vec();
    h.extend(
        rec.h_start_ev
            .iter()
            .enumerate()
            .filter(|(_, e)| **e >= 0)
            .map(|(i, _)| i as i64),
    );
    h.sort_unstable();
    h.dedup();
    h
}

/// Moves in the record, plus a move into their household at event 0 for everyone resident at
/// the start; sorted by person, then by order in the log (`history.moves`).
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Moves {
    /// The event.
    pub ev: Vec<i64>,
    /// The person.
    pub pid: Vec<i64>,
    /// From household (-1: from outside the area).
    pub frm: Vec<i64>,
    /// To household (-1: out of the area, or death).
    pub to: Vec<i64>,
    /// The event's time.
    pub t: Vec<f64>,
    /// Whether it is the start's pseudo-move (event 0).
    pub init: Vec<bool>,
}

/// The record's moves (`history.moves`).
pub fn moves(rec: &Record) -> Moves {
    // (person, order in the log (-1 for the start), event, from, to)
    let mut rows: Vec<(i64, i64, i64, i64, i64)> = rec
        .persons0
        .iter()
        .filter(|&&p| rec.status0[p as usize] == RES)
        .map(|&p| (p, NONE, 0, NONE, rec.hh0[p as usize]))
        .collect();
    rows.extend(
        rec.moves
            .iter()
            .enumerate()
            .map(|(i, m)| (m[1], i as i64, m[0], m[2], m[3])),
    );
    rows.sort_by_key(|r| (r.0, r.1));
    Moves {
        ev: rows.iter().map(|r| r.2).collect(),
        pid: rows.iter().map(|r| r.0).collect(),
        frm: rows.iter().map(|r| r.3).collect(),
        to: rows.iter().map(|r| r.4).collect(),
        t: rows.iter().map(|r| at(rec.ev_time, r.2)).collect(),
        init: rows.iter().map(|r| r.2 == 0).collect(),
    }
}

/// Household residence intervals (`history.residences`); `end` NaN and `end_ev` -1 if still
/// there at the end of the record.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Residences {
    /// The person.
    pub pid: Vec<i64>,
    /// The household.
    pub hh: Vec<i64>,
    /// Moved in.
    pub start: Vec<f64>,
    /// The event of moving in.
    pub start_ev: Vec<i64>,
    /// Moved out.
    pub end: Vec<f64>,
    /// The event of moving out.
    pub end_ev: Vec<i64>,
    /// Whether it began at the record's start.
    pub start_init: Vec<bool>,
}

impl Residences {
    /// The number of residences.
    pub fn len(&self) -> usize {
        self.pid.len()
    }

    /// Whether there are none.
    pub fn is_empty(&self) -> bool {
        self.pid.is_empty()
    }
}

/// Residences from the moves (`history.residences`).
pub fn residences(mv: &Moves) -> Residences {
    let n = mv.pid.len();
    let mut rs = Residences::default();
    for k in (0..n).filter(|&k| mv.to[k] >= 0) {
        let has_end = k + 1 < n && mv.pid[k + 1] == mv.pid[k];
        rs.pid.push(mv.pid[k]);
        rs.hh.push(mv.to[k]);
        rs.start.push(mv.t[k]);
        rs.start_ev.push(mv.ev[k]);
        rs.end.push(if has_end { mv.t[k + 1] } else { f64::NAN });
        rs.end_ev.push(if has_end { mv.ev[k + 1] } else { NONE });
        rs.start_init.push(mv.init[k]);
    }
    rs
}

/// Periods living in the area (`history.area_episodes`): from birth, arrival or the record's
/// start until death or departure; `end` NaN, `end_ev` and `end_kind` -1 if still there.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Episodes {
    /// The person.
    pub pid: Vec<i64>,
    /// Entered the area.
    pub start: Vec<f64>,
    /// The event of entering.
    pub start_ev: Vec<i64>,
    /// Left the area.
    pub end: Vec<f64>,
    /// The event of leaving.
    pub end_ev: Vec<i64>,
    /// That event's type.
    pub end_kind: Vec<i64>,
    /// Whether it began at the record's start.
    pub start_init: Vec<bool>,
}

impl Episodes {
    /// The number of periods.
    pub fn len(&self) -> usize {
        self.pid.len()
    }

    /// Whether there are none.
    pub fn is_empty(&self) -> bool {
        self.pid.is_empty()
    }

    fn permuted(&self, idx: &[usize]) -> Episodes {
        Episodes {
            pid: take(&self.pid, idx),
            start: take(&self.start, idx),
            start_ev: take(&self.start_ev, idx),
            end: take(&self.end, idx),
            end_ev: take(&self.end_ev, idx),
            end_kind: take(&self.end_kind, idx),
            start_init: take(&self.start_init, idx),
        }
    }
}

/// Periods in the area from the moves (`history.area_episodes`), in the moves' order.
pub fn area_episodes(mv: &Moves, ev_type: &[i64]) -> Episodes {
    let n = mv.pid.len();
    // the matching exit is the next row of the same person that leaves the area (the rows are
    // sorted by person, so the first exit at or after the entry's row, if it is the person's)
    let exits: Vec<usize> = (0..n).filter(|&i| mv.to[i] < 0).collect();
    let mut ep = Episodes::default();
    for k in (0..n).filter(|&k| mv.frm[k] < 0) {
        let j = exits.partition_point(|&i| i < k);
        let row = (j < exits.len() && mv.pid[exits[j]] == mv.pid[k]).then(|| exits[j]);
        ep.pid.push(mv.pid[k]);
        ep.start.push(mv.t[k]);
        ep.start_ev.push(mv.ev[k]);
        ep.start_init.push(mv.init[k]);
        match row {
            Some(r) => {
                ep.end.push(mv.t[r]);
                ep.end_ev.push(mv.ev[r]);
                ep.end_kind.push(at(ev_type, mv.ev[r].max(0)));
            }
            None => {
                ep.end.push(f64::NAN);
                ep.end_ev.push(NONE);
                ep.end_kind.push(NONE);
            }
        }
    }
    ep
}

// ---------------------------------------------------------------------------------- output

/// Household visits, sorted by household and time.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Visits {
    /// The household.
    pub hh: Vec<i64>,
    /// The round.
    pub round: Vec<i64>,
    /// The time.
    pub t: Vec<f64>,
    /// Whether the team found the household.
    pub found: Vec<bool>,
}

/// People observed at found visits, sorted by person and time.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Observations {
    /// The person.
    pub pid: Vec<i64>,
    /// The visit (index into [`Visits`]).
    pub visit: Vec<i64>,
    /// The time.
    pub t: Vec<f64>,
    /// The period in the area (index into [`HouseholdObservation::episodes`]).
    pub ep: Vec<i64>,
    /// The residence (index into [`Residences`]).
    pub res: Vec<i64>,
}

/// What the fieldwork made of each period in the area (the extra columns of the Python's
/// `episodes`; same order as [`HouseholdObservation::episodes`]).
#[derive(Clone, Debug, Default, PartialEq)]
pub struct EpisodeObs {
    /// Observations in the period.
    pub n_obs: Vec<i64>,
    /// First observation (∞ if none).
    pub first_o: Vec<f64>,
    /// Last observation (−∞ if none).
    pub last_o: Vec<f64>,
    /// Visit of the first observation.
    pub first_v: Vec<i64>,
    /// Visit of the last observation.
    pub last_v: Vec<i64>,
    /// Observed from birth.
    pub from_birth: Vec<bool>,
    /// Death recorded.
    pub death_rec: Vec<bool>,
    /// The visit that recorded the death.
    pub death_v: Vec<i64>,
    /// Out-migration recorded.
    pub out_rec: Vec<bool>,
    /// The visit that recorded it.
    pub out_v: Vec<i64>,
    /// The first found visit to the household after the person left.
    pub notice_v: Vec<i64>,
    /// The visit that reported the birth (babies observed from birth).
    pub report_v: Vec<i64>,
    /// The observed period it belongs to.
    pub period: Vec<i64>,
    /// Ever observed (seen, or observed from birth).
    pub registered: Vec<bool>,
    /// The household the period ends in.
    pub end_hh: Vec<i64>,
    /// How the period began: the start event's type, [`EV_INITIATE`] at the record's start.
    pub start_kind: Vec<i64>,
}

/// Observed periods (the observed intervals of the SPEHR analyses).
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Periods {
    /// The person.
    pub pid: Vec<i64>,
    /// Start: birth, or the first observation.
    pub start: Vec<f64>,
    /// End: a recorded death or departure, or the last observation.
    pub end: Vec<f64>,
    /// Ends in a recorded death.
    pub death: Vec<bool>,
    /// Ends in a recorded out-migration.
    pub out: Vec<bool>,
    /// [`EV_DEATH`], [`EV_OUT`] or [`EV_OBS`].
    pub stop_kind: Vec<i64>,
    /// The visit that recorded the end.
    pub stop_v: Vec<i64>,
    /// Observed from birth.
    pub from_birth: Vec<bool>,
    /// How its first period in the area began.
    pub start_kind: Vec<i64>,
    /// Its first period in the area.
    pub first_ep: Vec<i64>,
    /// Its last period in the area.
    pub last_ep: Vec<i64>,
}

/// Tests offered by the serosurvey.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Tests {
    /// The person.
    pub pid: Vec<i64>,
    /// The visit.
    pub visit: Vec<i64>,
    /// The time.
    pub t: Vec<f64>,
    /// [`T_POS`], [`T_NEG`] or [`T_REFUSED`].
    pub result: Vec<i8>,
    /// The true status.
    pub truth: Vec<bool>,
}

/// Verbal autopsies, one per observed period that ends in a recorded death.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Autopsies {
    /// The observed period.
    pub period: Vec<i64>,
    /// Whether the interview was done.
    pub done: Vec<bool>,
    /// [`VA_NONE`], [`VA_AIDS`] or [`VA_OTHER`].
    pub cause: Vec<u8>,
    /// Whether the death was truly from AIDS.
    pub true_aids: Vec<bool>,
}

/// What the household HDSS observed (`hdss.observe`).
#[derive(Clone, Debug, PartialEq)]
pub struct HouseholdObservation {
    /// Years between rounds.
    pub cycle: f64,
    /// Years of fieldwork per round.
    pub fieldwork: f64,
    /// Years recorded.
    pub horizon: f64,
    /// Each round's found rate.
    pub p_round: Vec<f64>,
    /// Household visits.
    pub visits: Visits,
    /// People observed.
    pub obs: Observations,
    /// Periods in the area, sorted by person and start.
    pub episodes: Episodes,
    /// What the fieldwork made of them.
    pub episode_obs: EpisodeObs,
    /// Observed periods.
    pub periods: Periods,
    /// Household residences.
    pub residences: Residences,
    /// Tests.
    pub tests: Tests,
    /// Verbal autopsies.
    pub va: Autopsies,
    /// Babies the HDSS heard of but never saw, and whose death or departure it never heard of.
    pub silent_babies: usize,
    /// Passes of the babies' fixed point, the last of which changed nothing.
    pub passes: usize,
}

// ---------------------------------------------------------------------------------- observe

/// A baby born in the area to a mother in the record, and what is fixed about her.
struct Baby {
    e: usize,
    birth: f64,
    mother_ok: bool,
    period: usize,
    next_obs_ok: bool,
    next_obs_v: i64,
}

/// Simulates the fieldwork over the record (`hdss.observe`, with `serosurvey` and
/// `verbal_autopsy`). Errors for an inconsistent record.
pub fn observe<U: Uniforms + ?Sized>(
    rec: &Record,
    how: &Fieldwork,
    sero: &Serosurvey,
    va: &VerbalAutopsy,
    u: &mut U,
) -> Result<HouseholdObservation, String> {
    rec.check()?;
    let hz = rec.horizon;
    let c = 1.0 / how.rounds_per_year;
    let months = how.round_months / 12.0;
    let l = if c < months { c } else { months };
    let r_count = ((hz / c).ceil() as i64).max(1) as usize;
    let (lo, hi) = if how.found.1 < how.found.0 {
        (how.found.1, how.found.0)
    } else {
        how.found
    };
    let p_round: Vec<f64> = (0..r_count).map(|_| lo + u.uniform() * (hi - lo)).collect();
    let death_c = DEATH_ROUNDS as f64 * c;

    // ------------------------------------------------------------ household visits
    let mut built: Vec<(i64, i64, f64, bool)> = Vec::new();
    for h in record_households(rec) {
        let pos = at(rec.h_pos, h) * l;
        let h_start = maximum(at(rec.h_start, h), 0.0);
        let h_end = at(rec.h_end, h);
        let h_end = if h_end.is_finite() {
            h_end
        } else {
            f64::INFINITY
        };
        let r0 = maximum(0.0, ((h_start - pos) / c).ceil());
        let r1 = minimum(
            ((hz - pos) / c).ceil(),
            ((h_end + death_c - pos) / c).ceil(),
        );
        let cnt = maximum(r1 - r0, 0.0);
        if cnt.is_nan() {
            return Err(format!("household {h}: its start or place is not a number"));
        }
        for i in 0..cnt as i64 {
            let r = r0 as i64 + i;
            if r as usize >= r_count {
                return Err(format!("household {h}: a visit after the last round"));
            }
            let t = r as f64 * c + pos;
            built.push((h, r, t, u.uniform() < p_round[r as usize]));
        }
    }
    built.sort_by(|a, b| a.0.cmp(&b.0).then(order(a.2, b.2)));
    let visits = Visits {
        hh: built.iter().map(|v| v.0).collect(),
        round: built.iter().map(|v| v.1).collect(),
        t: built.iter().map(|v| v.2).collect(),
        found: built.iter().map(|v| v.3).collect(),
    };
    drop(built);
    let (v_hh, v_t) = (&visits.hh, &visits.t);
    // found visits, sorted by (household, time)
    let fi: Vec<usize> = (0..v_hh.len()).filter(|&i| visits.found[i]).collect();
    let f_key = |i: usize| (v_hh[i], v_t[i]);
    // the first found visit of household hh at or after t
    let next_found = |hh: i64, t: f64| -> i64 {
        let j = first_at_or_after(&fi, f_key, (hh, t));
        if j < fi.len() && v_hh[fi[j]] == hh {
            fi[j] as i64
        } else {
            NONE
        }
    };

    // ------------------------------------------------------------ people observed
    let mv = moves(rec);
    let rs = residences(&mv);
    // each residence's found visits: from moving in until moving out (or the horizon)
    let spans: Vec<(usize, usize)> = (0..rs.len())
        .map(|r| {
            let r_end = if rs.end[r].is_finite() { rs.end[r] } else { hz };
            let a = first_at_or_after(&fi, f_key, (rs.hh[r], rs.start[r]));
            (a, first_at_or_after(&fi, f_key, (rs.hh[r], r_end)).max(a))
        })
        .collect();
    let total: usize = spans.iter().map(|(a, b)| b - a).sum();
    let mut o_pid = Vec::with_capacity(total);
    let mut o_vis = Vec::with_capacity(total);
    let mut o_t = Vec::with_capacity(total);
    let mut o_res = Vec::with_capacity(total);
    for (r, &(a, b)) in spans.iter().enumerate() {
        for &v in &fi[a..b] {
            o_pid.push(rs.pid[r]);
            o_vis.push(v as i64);
            o_t.push(v_t[v]);
            o_res.push(r as i64);
        }
    }
    // by person and time, stably; a person's residences come in order, so they usually
    // already are
    let by = |a: usize, b: usize| o_pid[a].cmp(&o_pid[b]).then(order(o_t[a], o_t[b]));
    if (1..o_pid.len()).any(|i| by(i - 1, i) == Ordering::Greater) {
        let idx = sorted_by(o_pid.len(), by);
        (o_pid, o_vis, o_t, o_res) = (
            take(&o_pid, &idx),
            take(&o_vis, &idx),
            take(&o_t, &idx),
            take(&o_res, &idx),
        );
    }
    let all_o: Vec<usize> = (0..o_pid.len()).collect();
    let o_key = |i: usize| (o_pid[i], o_t[i]);

    // ------------------------------------------------------------ periods in the area
    let ep = area_episodes(&mv, rec.ev_type);
    let ep = ep.permuted(&sorted_by(ep.len(), |a, b| {
        ep.pid[a]
            .cmp(&ep.pid[b])
            .then(order(ep.start[a], ep.start[b]))
    }));
    let e_n = ep.len();
    let all_e: Vec<usize> = (0..e_n).collect();
    let e_key = |e: usize| (ep.pid[e], ep.start[e]);
    // each observation's period: the person's last to start at or before it; both are sorted
    // by (person, time), so by one walk through both
    let mut o_ep = Vec::with_capacity(o_pid.len());
    let mut j = 0;
    for (i, &p) in o_pid.iter().enumerate() {
        while j < e_n && !before(o_key(i), e_key(j)) {
            j += 1;
        }
        if j == 0 || ep.pid[j - 1] != p {
            return Err("an observation precedes the person's first period in the area".into());
        }
        o_ep.push(j as i64 - 1);
    }
    let mut n_obs = vec![0i64; e_n];
    let mut first_idx = vec![usize::MAX; e_n];
    for (i, &e) in o_ep.iter().enumerate() {
        let e = e as usize;
        if first_idx[e] == usize::MAX {
            first_idx[e] = i;
        }
        n_obs[e] += 1;
    }
    let mut first_o = vec![f64::INFINITY; e_n];
    let mut last_o = vec![f64::NEG_INFINITY; e_n];
    let mut first_v = vec![NONE; e_n];
    let mut last_v = vec![NONE; e_n];
    for e in (0..e_n).filter(|&e| n_obs[e] > 0) {
        // as `np.unique(…, return_index, return_counts)`: the first occurrence and the count
        let (a, b) = (first_idx[e], first_idx[e] + n_obs[e] as usize - 1);
        (first_o[e], first_v[e]) = (o_t[a], o_vis[a]);
        (last_o[e], last_v[e]) = (o_t[b], o_vis[b]);
    }
    let start_kind: Vec<i64> = (0..e_n)
        .map(|e| {
            if ep.start_init[e] {
                EV_INITIATE
            } else {
                at(rec.ev_type, ep.start_ev[e])
            }
        })
        .collect();

    // the household each period ends in (for death reports and noticing departures): the
    // person's first residence to end at or after the period's end. Residences sorted stably
    // by (person, end), an open one last: where several end at the same instant as the period
    // (a move and a departure or death at the same time), the earliest is taken, the household
    // lived in before that instant (fix 5; the Python's unstable sort chose arbitrarily)
    let r_key = |r: usize| {
        let end = if rs.end[r].is_finite() {
            rs.end[r]
        } else {
            f64::INFINITY
        };
        (rs.pid[r], end)
    };
    let rorder = sorted_by(rs.len(), |a, b| {
        let (ka, kb) = (r_key(a), r_key(b));
        ka.0.cmp(&kb.0).then(order(ka.1, kb.1))
    });
    let end_hh: Vec<i64> = (0..e_n)
        .map(|e| {
            if ep.end_ev[e] < 0 {
                return NONE;
            }
            let j = first_at_or_after(&rorder, r_key, (ep.pid[e], ep.end[e]));
            match rorder.get(j) {
                Some(&r) if rs.pid[r] == ep.pid[e] => rs.hh[r],
                _ => NONE,
            }
        })
        .collect();

    // deaths and departures: reported at the first visit after the event that finds the
    // household the person last lived in
    let died: Vec<bool> = ep.end_kind.iter().map(|&k| k == EV_DEATH).collect();
    let left: Vec<bool> = ep.end_kind.iter().map(|&k| k == EV_OUT).collect();
    let report_at = |which: &[bool], e: usize| {
        if which[e] && end_hh[e] >= 0 {
            next_found(end_hh[e], ep.end[e])
        } else {
            NONE
        }
    };
    let rep_v: Vec<i64> = (0..e_n).map(|e| report_at(&died, e)).collect();
    let notice_v: Vec<i64> = (0..e_n).map(|e| report_at(&left, e)).collect();

    // a period continues across an absence nobody noticed: the person was seen back before
    // any visit found them gone
    let merge: Vec<bool> = (0..e_n)
        .map(|e| {
            let notice_t = if notice_v[e] >= 0 {
                at(v_t, notice_v[e])
            } else {
                f64::INFINITY
            };
            e + 1 < e_n
                && ep.pid[e + 1] == ep.pid[e]
                && left[e]
                && n_obs[e] > 0
                && n_obs[e + 1] > 0
                && notice_t >= first_o[e + 1]
        })
        .collect();
    let mut period = vec![0i64; e_n];
    let mut p_first: Vec<usize> = Vec::new();
    for e in 0..e_n {
        if e == 0 || !merge[e - 1] {
            p_first.push(e);
        }
        period[e] = p_first.len() as i64 - 1;
    }
    let p_last: Vec<usize> = (0..p_first.len())
        .map(|p| p_first.get(p + 1).copied().unwrap_or(e_n) - 1)
        .collect();

    // babies: observed from birth if the birth falls inside one of the mother's observed
    // periods; the birth is reported at the first visit after it that records something about
    // the mother (an observation, her death, her departure)
    let babies: Vec<Baby> = (0..e_n)
        .filter_map(|e| {
            let born = start_kind[e] == EV_BIRTH && !ep.start_init[e];
            let m = at(rec.mother, ep.pid[e]);
            if !born || m < 0 {
                return None;
            }
            let bt = ep.start[e];
            // the mother's last period in the area to start at or before the birth
            let jm = first_after(&all_e, e_key, (m, bt)) as i64 - 1;
            let jm0 = jm.max(0) as usize;
            let mother_ok = jm >= 0 && ep.pid[jm0] == m;
            let pm = period[jm0];
            // her first observation at or after the birth, in the same observed period
            let jn = first_at_or_after(&all_o, o_key, (m, bt));
            let next_obs_ok = jn < o_pid.len() && o_pid[jn] == m && at(&period, o_ep[jn]) == pm;
            Some(Baby {
                e,
                birth: bt,
                mother_ok,
                period: pm as usize,
                next_obs_ok,
                next_obs_v: if next_obs_ok { o_vis[jn] } else { NONE },
            })
        })
        .collect();

    let t_of = |v: i64, none: f64| if v >= 0 { at(v_t, v) } else { none };
    let mut from_birth = vec![false; e_n];
    let mut report_v = vec![NONE; e_n];
    let mut reg = vec![false; e_n];
    let mut death_rec = vec![false; e_n];
    let mut death_v = vec![NONE; e_n];
    let mut out_rec = vec![false; e_n];
    let mut out_v = vec![NONE; e_n];
    let mut start_e = vec![0.0; e_n];
    let mut end_e = vec![0.0; e_n];
    // the fixed point (fix 1): each pass recomputes every period from the last pass's
    // `from_birth` and `report_v`, until a pass changes nothing; then every array was computed
    // from the final values
    let mut passes = 0;
    let silent_babies = loop {
        passes += 1;
        for e in 0..e_n {
            let fb = from_birth[e];
            reg[e] = n_obs[e] > 0 || fb;
            let rep_t = t_of(report_v[e], f64::NEG_INFINITY);
            let end = ep.end[e];
            let dr = died[e] && rep_v[e] >= 0 && reg[e] && (first_o[e] < end || fb);
            // a baby who died before the birth was reported: reported together with the birth
            let early_d = fb && died[e] && !dr && end <= rep_t;
            death_v[e] = if early_d { report_v[e] } else { rep_v[e] };
            death_rec[e] = dr || early_d;
            let or = left[e] && notice_v[e] >= 0 && reg[e] && !merge[e];
            let early_o = fb && left[e] && !or && end <= rep_t;
            out_v[e] = if early_o { report_v[e] } else { notice_v[e] };
            out_rec[e] = or || early_o;
            start_e[e] = if fb { ep.start[e] } else { first_o[e] };
            end_e[e] = if death_rec[e] || out_rec[e] {
                end
            } else if n_obs[e] > 0 {
                last_o[e]
            } else {
                start_e[e]
            };
        }
        let mut new_fb = vec![false; e_n];
        let mut new_rv = vec![NONE; e_n];
        let mut silent = 0;
        for b in &babies {
            let (fp, lp) = (p_first[b.period], p_last[b.period]);
            let cover = b.mother_ok && reg[fp] && start_e[fp] <= b.birth && b.birth <= end_e[lp];
            let end_rep = if death_rec[lp] {
                death_v[lp]
            } else if out_rec[lp] {
                out_v[lp]
            } else {
                NONE
            };
            let rv = if b.next_obs_ok { b.next_obs_v } else { end_rep };
            let fb = cover && rv >= 0;
            let rv = if fb { rv } else { NONE };
            // a baby the HDSS heard of but never saw, and whose death or departure it never
            // heard of, has no observed time: not counted as observed from birth
            let e = b.e;
            let rt_new = t_of(rv, f64::NEG_INFINITY);
            let d_ok = died[e] && (rep_v[e] >= 0 || ep.end[e] <= rt_new);
            let o_ok = left[e] && !merge[e] && (notice_v[e] >= 0 || ep.end[e] <= rt_new);
            if fb && n_obs[e] == 0 && !d_ok && !o_ok {
                silent += 1;
            } else {
                new_fb[e] = fb;
                new_rv[e] = rv;
            }
        }
        if new_fb == from_birth && new_rv == report_v {
            break silent;
        }
        if passes == MAX_BABY_PASSES {
            return Err(format!(
                "babies observed from birth: no fixed point after {MAX_BABY_PASSES} passes"
            ));
        }
        from_birth = new_fb;
        report_v = new_rv;
    };
    let registered = reg;

    // ------------------------------------------------------------ observed periods
    let mut per = Periods::default();
    for (p, &f) in p_first.iter().enumerate() {
        if !registered[f] {
            continue;
        }
        let l_ = p_last[p];
        per.pid.push(ep.pid[f]);
        per.start.push(start_e[f]);
        per.end.push(maximum(end_e[l_], start_e[f]));
        per.death.push(death_rec[l_]);
        per.out.push(out_rec[l_]);
        let (kind, v) = if death_rec[l_] {
            (EV_DEATH, death_v[l_])
        } else if out_rec[l_] {
            (EV_OUT, out_v[l_])
        } else {
            (EV_OBS, last_v[l_])
        };
        per.stop_kind.push(kind);
        per.stop_v.push(v);
        per.from_birth.push(from_birth[f]);
        per.start_kind.push(start_kind[f]);
        per.first_ep.push(f as i64);
        per.last_ep.push(l_ as i64);
    }

    let tests = serosurvey(rec, &visits.round, &o_pid, &o_vis, &o_t, sero, u);
    let autopsies = verbal_autopsy(rec, &per, va, u);

    Ok(HouseholdObservation {
        cycle: c,
        fieldwork: l,
        horizon: hz,
        p_round,
        obs: Observations {
            pid: o_pid,
            visit: o_vis,
            t: o_t,
            ep: o_ep,
            res: o_res,
        },
        visits,
        episodes: ep,
        episode_obs: EpisodeObs {
            n_obs,
            first_o,
            last_o,
            first_v,
            last_v,
            from_birth,
            death_rec,
            death_v,
            out_rec,
            out_v,
            notice_v,
            report_v,
            period,
            registered,
            end_hh,
            start_kind,
        },
        periods: per,
        residences: rs,
        tests,
        va: autopsies,
        silent_babies,
        passes,
    })
}

/// The serosurvey's tests at the observations (`hdss.serosurvey`). Draws one uniform per test
/// offered (accepted or not), then one per test accepted (its result), in order (fix 3); none
/// when it is off.
fn serosurvey<U: Uniforms + ?Sized>(
    rec: &Record,
    v_round: &[i64],
    o_pid: &[i64],
    o_vis: &[i64],
    o_t: &[f64],
    s: &Serosurvey,
    u: &mut U,
) -> Tests {
    let mut ts = Tests::default();
    if !s.enabled {
        return ts;
    }
    let every = s.every.max(1);
    for i in 0..o_pid.len() {
        let age = o_t[i] - at(rec.dob, o_pid[i]);
        let r = at(v_round, o_vis[i]).rem_euclid(every);
        if r as f64 == s.offset && age >= s.min_age && age < s.max_age {
            let p = o_pid[i];
            ts.pid.push(p);
            ts.visit.push(o_vis[i]);
            ts.t.push(o_t[i]);
            ts.truth.push(at(rec.hiv, p) && at(rec.doi, p) <= o_t[i]);
        }
    }
    let accept: Vec<bool> = ts.pid.iter().map(|_| u.uniform() < s.consent).collect();
    ts.result = (0..ts.pid.len())
        .map(|i| {
            if !accept[i] {
                return T_REFUSED;
            }
            let x = u.uniform();
            let pos = if ts.truth[i] {
                x < s.sensitivity
            } else {
                x >= s.specificity
            };
            if pos { T_POS } else { T_NEG }
        })
        .collect();
    ts
}

/// Verbal autopsies of the recorded deaths (`hdss.verbal_autopsy`). Draws one uniform per
/// recorded death (whether the interview is done), then one per interview done (its cause),
/// in order (fix 3); none when it is off.
fn verbal_autopsy<U: Uniforms + ?Sized>(
    rec: &Record,
    per: &Periods,
    v: &VerbalAutopsy,
    u: &mut U,
) -> Autopsies {
    let period: Vec<i64> = (0..per.pid.len())
        .filter(|&p| per.death[p])
        .map(|p| p as i64)
        .collect();
    let true_aids: Vec<bool> = period
        .iter()
        .map(|&p| at(rec.cause, at(&per.pid, p)) == C_AIDS)
        .collect();
    let done: Vec<bool> = period
        .iter()
        .map(|_| v.enabled && u.uniform() < v.completion)
        .collect();
    let cause = (0..period.len())
        .map(|i| {
            if !done[i] {
                return VA_NONE;
            }
            let x = u.uniform();
            let aids = if true_aids[i] {
                x < v.sensitivity
            } else {
                x >= v.specificity
            };
            if aids { VA_AIDS } else { VA_OTHER }
        })
        .collect();
    Autopsies {
        period,
        done,
        cause,
        true_aids,
    }
}

// ---------------------------------------------------------------------------------- rates

/// Intervals of exposure: persons, their start and end, and the time of a death that ends the
/// interval (NaN if none).
#[derive(Clone, Copy, Debug)]
pub struct Spans<'a> {
    /// The person.
    pub pid: &'a [i64],
    /// Start.
    pub start: &'a [f64],
    /// End.
    pub end: &'a [f64],
    /// Time of death, NaN if the interval does not end in a (counted) death.
    pub died_at: &'a [f64],
}

/// Person-years by age group of intervals of ages `[a0, a1]` (`history.exposure`), summed as
/// numpy does.
fn exposure(a0: &[f64], a1: &[f64], n: f64, g_count: usize) -> Vec<f64> {
    let mut x = vec![0.0; a0.len()];
    (0..g_count)
        .map(|g| {
            let lo = g as f64 * n;
            let hi = if g + 1 < g_count {
                (g + 1) as f64 * n
            } else {
                f64::INFINITY
            };
            for (i, xi) in x.iter_mut().enumerate() {
                *xi = maximum(minimum(a1[i], hi) - maximum(a0[i], lo), 0.0);
            }
            np_sum(&x)
        })
        .collect()
}

/// Death rates by sex and fertility rates by the mother's age group of width `n`, `g_count`
/// groups, from intervals and births `(mother, time)` (`history.rates_from_periods`).
pub fn rates_from_periods(
    rec: &Record,
    s: &Spans,
    births: (&[i64], &[f64]),
    n: f64,
    g_count: usize,
) -> Rates {
    let mut e = [vec![0.0; g_count], vec![0.0; g_count]];
    let mut d = [vec![0.0; g_count], vec![0.0; g_count]];
    for sex in 0..2 {
        let k: Vec<usize> = (0..s.pid.len())
            .filter(|&i| at(rec.sex, s.pid[i]) == sex as i64)
            .collect();
        let dob = |i: usize| at(rec.dob, s.pid[i]);
        let a0: Vec<f64> = k.iter().map(|&i| s.start[i] - dob(i)).collect();
        let a1: Vec<f64> = k.iter().map(|&i| s.end[i] - dob(i)).collect();
        e[sex] = exposure(&a0, &a1, n, g_count);
        for &i in k.iter().filter(|&&i| s.died_at[i].is_finite()) {
            d[sex][group(s.died_at[i] - dob(i), n, g_count)] += 1.0;
        }
    }
    let mut b = vec![0.0; g_count];
    for (&m, &t) in births.0.iter().zip(births.1) {
        b[group(t - at(rec.dob, m), n, g_count)] += 1.0;
    }
    let rate = |num: f64, den: f64| if den > 0.0 { num / den } else { f64::NAN };
    let mx = [0, 1].map(|s| (0..g_count).map(|g| rate(d[s][g], e[s][g])).collect());
    let fx = (0..g_count).map(|g| rate(b[g], e[0][g])).collect();
    Rates { e, d, b, mx, fx }
}

/// What [`observed_rates`] reads from an observation: its periods, and its periods in the area.
#[derive(Clone, Copy, Debug)]
pub struct ObservedPeriods<'a> {
    /// Observed periods: person.
    pub pid: &'a [i64],
    /// … start.
    pub start: &'a [f64],
    /// … end.
    pub end: &'a [f64],
    /// … whether it ends in a recorded death.
    pub death: &'a [bool],
    /// Periods in the area: person.
    pub ep_pid: &'a [i64],
    /// … start.
    pub ep_start: &'a [f64],
    /// … whether observed from birth.
    pub from_birth: &'a [bool],
}

impl HouseholdObservation {
    /// The parts [`observed_rates`] reads.
    pub fn observed_periods(&self) -> ObservedPeriods<'_> {
        ObservedPeriods {
            pid: &self.periods.pid,
            start: &self.periods.start,
            end: &self.periods.end,
            death: &self.periods.death,
            ep_pid: &self.episodes.pid,
            ep_start: &self.episodes.start,
            from_birth: &self.episode_obs.from_birth,
        }
    }
}

/// Rates from the observed periods: deaths recorded, births of babies observed from birth
/// (`hdss.observed_rates`).
pub fn observed_rates(rec: &Record, ob: &ObservedPeriods, n: f64, g_count: usize) -> Rates {
    let died_at: Vec<f64> = (0..ob.pid.len())
        .map(|p| if ob.death[p] { ob.end[p] } else { f64::NAN })
        .collect();
    let kb: Vec<usize> = (0..ob.from_birth.len())
        .filter(|&e| ob.from_birth[e])
        .collect();
    let mothers: Vec<i64> = kb.iter().map(|&e| at(rec.mother, ob.ep_pid[e])).collect();
    let times: Vec<f64> = kb.iter().map(|&e| ob.ep_start[e]).collect();
    let spans = Spans {
        pid: ob.pid,
        start: ob.start,
        end: ob.end,
        died_at: &died_at,
    };
    rates_from_periods(rec, &spans, (&mothers, &times), n, g_count)
}

/// Rates from the complete record: time lived in the area, deaths there, births there
/// (`history.true_rates`). A birth is counted per baby: a period in the area that begins with
/// a birth, at its start, to the baby's mother, as [`observed_rates`] counts the babies
/// observed from birth (fix 4; the Python counted the mothers' roles at those births).
pub fn true_rates(rec: &Record, n: f64, g_count: usize) -> Rates {
    let ep = area_episodes(&moves(rec), rec.ev_type);
    let end: Vec<f64> = ep
        .end
        .iter()
        .map(|&t| if t.is_finite() { t } else { rec.horizon })
        .collect();
    let died: Vec<f64> = (0..ep.len())
        .map(|e| {
            if ep.end_kind[e] == EV_DEATH {
                ep.end[e]
            } else {
                f64::NAN
            }
        })
        .collect();
    // births in the area: babies whose first period in the area starts at their birth
    let (mut mothers, mut times) = (Vec::new(), Vec::new());
    for e in 0..ep.len() {
        let m = at(rec.mother, ep.pid[e]);
        if !ep.start_init[e] && at(rec.ev_type, ep.start_ev[e]) == EV_BIRTH && m >= 0 {
            mothers.push(m);
            times.push(ep.start[e]);
        }
    }
    let spans = Spans {
        pid: &ep.pid,
        start: &ep.start,
        end: &end,
        died_at: &died,
    };
    rates_from_periods(rec, &spans, (&mothers, &times), n, g_count)
}

/// Per round (`hdss.rounds_summary`).
#[derive(Clone, Debug, Default, PartialEq)]
pub struct RoundsSummary {
    /// Start (years).
    pub start: Vec<f64>,
    /// End of fieldwork.
    pub end: Vec<f64>,
    /// Found rate.
    pub found_rate: Vec<f64>,
    /// Households visited.
    pub households_visited: Vec<i64>,
    /// Households found.
    pub households_found: Vec<i64>,
    /// People observed.
    pub people_observed: Vec<i64>,
}

/// The rounds of an observation, from its found rates `p_round`, its cycle and fieldwork, the
/// visits' rounds and results, and the observations' visits (`hdss.rounds_summary`).
pub fn rounds_summary(
    p_round: &[f64],
    cycle: f64,
    fieldwork: f64,
    v_round: &[i64],
    v_found: &[bool],
    o_visit: &[i64],
) -> RoundsSummary {
    let r_count = p_round.len();
    let count = |rounds: &mut dyn Iterator<Item = i64>| {
        let mut k = vec![0i64; r_count];
        for r in rounds {
            if r >= 0 && (r as usize) < r_count {
                k[r as usize] += 1;
            }
        }
        k
    };
    RoundsSummary {
        start: (0..r_count).map(|r| r as f64 * cycle).collect(),
        end: (0..r_count).map(|r| r as f64 * cycle + fieldwork).collect(),
        found_rate: p_round.to_vec(),
        households_visited: count(&mut v_round.iter().copied()),
        households_found: count(
            &mut v_round
                .iter()
                .zip(v_found)
                .filter(|(_, f)| **f)
                .map(|(r, _)| *r),
        ),
        people_observed: count(&mut o_visit.iter().map(|&v| at(v_round, v))),
    }
}

// ---------------------------------------------------------------------------------- tests

#[cfg(test)]
mod tests {
    use super::*;

    /// A mother (person 0, resident from the start in household 0, place 0.5) who has a baby
    /// (person 1) at 0.6 and dies at 1.3; a man (person 2, household 1, place 0.0) who leaves at
    /// 0.3, returns at 0.4 (unnoticed), and leaves for good at 0.9. Two years recorded.
    struct Fixture {
        mother: Vec<i64>,
        dob: Vec<f64>,
        sex: Vec<i64>,
        hiv: Vec<bool>,
        doi: Vec<f64>,
        cause: Vec<i64>,
        h_pos: Vec<f64>,
        h_start: Vec<f64>,
        h_end: Vec<f64>,
        h_start_ev: Vec<i64>,
        persons0: Vec<i64>,
        hh0: Vec<i64>,
        status0: Vec<i64>,
        households0: Vec<i64>,
        ev_type: Vec<i64>,
        ev_time: Vec<f64>,
        moves: Vec<[i64; 4]>,
        roles: Vec<[i64; 3]>,
    }

    fn fixture() -> Fixture {
        Fixture {
            mother: vec![-1, 0, -1],
            dob: vec![-25.0, 0.6, -30.0],
            sex: vec![0, 1, 1],
            hiv: vec![true, false, false],
            doi: vec![0.5, f64::NAN, f64::NAN],
            cause: vec![C_AIDS, 0, 0],
            h_pos: vec![0.5, 0.0],
            h_start: vec![-10.0, -5.0],
            h_end: vec![f64::NAN, 0.9],
            h_start_ev: vec![-1, -1],
            persons0: vec![0, 2],
            hh0: vec![0, -1, 1],
            status0: vec![RES, RES, RES],
            households0: vec![0, 1],
            // 0 start, 1 out (man), 2 in (man), 3 birth, 4 out (man), 5 death (mother)
            ev_type: vec![EV_INITIATE, EV_OUT, 7, EV_BIRTH, EV_OUT, EV_DEATH],
            ev_time: vec![0.0, 0.3, 0.4, 0.6, 0.9, 1.3],
            moves: vec![
                [1, 2, 1, -1],
                [2, 2, -1, 1],
                [3, 1, -1, 0],
                [4, 2, 1, -1],
                [5, 0, 0, -1],
            ],
            roles: vec![[3, 0, R_MOTHER], [3, 1, 0]],
        }
    }

    impl Fixture {
        fn record(&self) -> Record<'_> {
            Record {
                horizon: 2.0,
                mother: &self.mother,
                dob: &self.dob,
                sex: &self.sex,
                hiv: &self.hiv,
                doi: &self.doi,
                cause: &self.cause,
                h_pos: &self.h_pos,
                h_start: &self.h_start,
                h_end: &self.h_end,
                h_start_ev: &self.h_start_ev,
                persons0: &self.persons0,
                hh0: &self.hh0,
                status0: &self.status0,
                households0: &self.households0,
                ev_type: &self.ev_type,
                ev_time: &self.ev_time,
                moves: &self.moves,
                roles: &self.roles,
            }
        }
    }

    #[test]
    fn numpy_sum_is_pairwise() {
        for n in [0, 1, 7, 8, 9, 16, 127, 128, 129, 300, 1000] {
            let a: Vec<f64> = (0..n).map(|i| 1.0 / (i as f64 + 1.0)).collect();
            let s = np_sum(&a);
            let naive: f64 = a.iter().sum();
            assert!((s - naive).abs() <= 1e-12 * naive.max(1.0), "{n}");
        }
        // 8 to 128: eight accumulators summed in pairs, then the rest in order (numpy gives 1)
        let a = [1e16, 1.0, -1e16, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0];
        assert_eq!(np_sum(&a), 1.0);
        assert_eq!(a.iter().sum::<f64>(), 2.0);
    }

    #[test]
    fn searches_compare_pairs_exactly() {
        assert!(before((1, 5.0), (2, 0.0)) && !before((2, 0.0), (1, 5.0)));
        assert!(before((1, 0.5), (1, 0.5 + 1e-15)) && !before((1, 0.5), (1, 0.5)));
        assert!(before((1, 9.0), (1, f64::NAN)) && !before((1, f64::NAN), (1, 9.0)));
        // rows 0..5 with keys (1, 1), (1, 2), (1, 2), (2, 0), (2, NaN)
        let keys = [(1, 1.0), (1, 2.0), (1, 2.0), (2, 0.0), (2, f64::NAN)];
        let rows: Vec<usize> = (0..5).collect();
        let key = |i: usize| keys[i];
        assert_eq!(first_at_or_after(&rows, key, (1, 2.0)), 1);
        assert_eq!(first_after(&rows, key, (1, 2.0)), 3);
        assert_eq!(first_at_or_after(&rows, key, (1, 9.0)), 3);
        assert_eq!(first_at_or_after(&rows, key, (2, f64::NAN)), 4);
        assert_eq!(first_after(&rows, key, (2, f64::NAN)), 5);
        assert!(maximum(f64::NAN, 1.0).is_nan() && maximum(1.0, f64::NAN).is_nan());
        assert!(minimum(f64::NAN, 1.0).is_nan() && minimum(1.0, f64::NAN).is_nan());
    }

    #[test]
    fn history_of_the_fixture() {
        let f = fixture();
        let rec = f.record();
        rec.check().unwrap();
        assert_eq!(record_households(&rec), vec![0, 1]);
        let mv = moves(&rec);
        assert_eq!(mv.pid, vec![0, 0, 1, 2, 2, 2, 2]);
        assert_eq!(mv.ev, vec![0, 5, 3, 0, 1, 2, 4]);
        assert_eq!(mv.init, vec![true, false, false, true, false, false, false]);
        let rs = residences(&mv);
        assert_eq!(rs.pid, vec![0, 1, 2, 2]);
        assert_eq!(rs.hh, vec![0, 0, 1, 1]);
        assert_eq!(rs.start, vec![0.0, 0.6, 0.0, 0.4]);
        assert_eq!(rs.end[..1], [1.3]);
        assert!(rs.end[1].is_nan());
        assert_eq!(rs.end[2..], [0.3, 0.9]);
        let ep = area_episodes(&mv, rec.ev_type);
        assert_eq!(ep.pid, vec![0, 1, 2, 2]);
        assert_eq!(ep.start, vec![0.0, 0.6, 0.0, 0.4]);
        assert_eq!(ep.end_kind, vec![EV_DEATH, -1, EV_OUT, EV_OUT]);
        assert_eq!(ep.end_ev, vec![5, -1, 1, 4]);
    }

    #[test]
    fn observe_the_fixture() {
        let f = fixture();
        let rec = f.record();
        // every household found (u = 0); sero and VA uniforms 0 too
        let zeros = vec![0.0; 100];
        let mut u = Given::new(&zeros);
        let how = Fieldwork::default(); // 2 rounds a year, 3 months: c 0.5, l 0.25
        let ob = observe(
            &rec,
            &how,
            &Serosurvey::default(),
            &VerbalAutopsy::default(),
            &mut u,
        )
        .unwrap();
        assert_eq!((ob.cycle, ob.fieldwork, ob.p_round.len()), (0.5, 0.25, 4));
        // household 0 at 0.125 + 0.5 r, all four rounds; household 1 at 0 + 0.5 r, until 0.9
        // plus 24 rounds, so all four rounds
        assert_eq!(ob.visits.hh, vec![0, 0, 0, 0, 1, 1, 1, 1]);
        assert_eq!(
            ob.visits.t,
            vec![0.125, 0.625, 1.125, 1.625, 0.0, 0.5, 1.0, 1.5]
        );
        // mother at 0.125, 0.625, 1.125; baby at 0.625, 1.125, 1.625; the man at 0.0 and 0.5
        // (his absence, 0.3 to 0.4, falls between visits)
        assert_eq!(ob.obs.pid, vec![0, 0, 0, 1, 1, 1, 2, 2]);
        assert_eq!(ob.obs.visit, vec![0, 1, 2, 1, 2, 3, 4, 5]);
        // the man's absence (0.3 to 0.4) was not noticed: one period
        assert_eq!(ob.episode_obs.notice_v, vec![-1, -1, 5, 6]);
        assert_eq!(ob.episode_obs.period, vec![0, 1, 2, 2]);
        // the baby is observed from birth, reported at the mother's next observation (0.625);
        // the mother's death at 1.3 is recorded at 1.625
        assert_eq!(ob.episode_obs.from_birth, vec![false, true, false, false]);
        assert_eq!(ob.episode_obs.report_v, vec![-1, 1, -1, -1]);
        assert_eq!(ob.episode_obs.death_v[0], 3);
        assert_eq!(ob.periods.pid, vec![0, 1, 2]);
        assert_eq!(ob.periods.start, vec![0.125, 0.6, 0.0]);
        assert_eq!(ob.periods.end, vec![1.3, 1.625, 0.9]);
        assert_eq!(ob.periods.stop_kind, vec![EV_DEATH, EV_OBS, EV_OUT]);
        assert_eq!((ob.passes, ob.silent_babies), (2, 0));
        // tests in rounds 0 and 2, ages 15 to 50: the mother twice, the man once (round 0);
        // she was infected at 0.5
        assert_eq!(ob.tests.pid, vec![0, 0, 2]);
        assert_eq!(ob.tests.truth, vec![false, true, false]);
        assert_eq!(ob.tests.result, vec![T_NEG, T_POS, T_NEG]);
        assert_eq!(ob.va.cause, vec![VA_AIDS]);
        // 4 rounds + 8 visits + 2 × 3 tests + 2 × 1 VA
        assert_eq!(u.used(), 20);
        assert!(!u.short());

        let s = rounds_summary(
            &ob.p_round,
            ob.cycle,
            ob.fieldwork,
            &ob.visits.round,
            &ob.visits.found,
            &ob.obs.visit,
        );
        assert_eq!(s.households_visited, vec![2, 2, 2, 2]);
        assert_eq!(s.people_observed, vec![2, 3, 2, 1]);

        // true rates, in 5-year groups: the baby born to a 25-year-old
        let tr = true_rates(&rec, 5.0, 21);
        assert_eq!(tr.b[5], 1.0);
        assert_eq!(tr.d[0][5], 1.0);
        let or = observed_rates(&rec, &ob.observed_periods(), 5.0, 21);
        assert_eq!(or.b[5], 1.0);
        assert!((or.e[0][5] - (1.3 - 0.125)).abs() < 1e-12);
    }

    #[test]
    fn a_missed_visit_delays_reports() {
        let f = fixture();
        let rec = f.record();
        // round rates 0.9 to 0.98 (u = 0 gives 0.9); visit 3 (household 0 at 1.625) missed
        let mut u_in = vec![0.0; 100];
        u_in[4 + 3] = 0.95;
        let mut u = Given::new(&u_in);
        let off = Serosurvey {
            enabled: false,
            ..Serosurvey::default()
        };
        let va = VerbalAutopsy {
            enabled: false,
            ..VerbalAutopsy::default()
        };
        let ob = observe(&rec, &Fieldwork::default(), &off, &va, &mut u).unwrap();
        assert!(!ob.visits.found[3]);
        // the mother's death is not recorded: no later found visit to household 0
        assert!(!ob.episode_obs.death_rec[0]);
        assert_eq!(ob.periods.end[0], 1.125);
        assert_eq!(ob.periods.stop_kind[0], EV_OBS);
        // no tests and no VA: nothing drawn after the visits
        assert_eq!(u.used(), 4 + 8);
        assert!(ob.tests.pid.is_empty() && ob.va.period.is_empty());
    }

    #[test]
    fn short_uniforms_are_noticed_and_bad_records_refused() {
        let f = fixture();
        let rec = f.record();
        let few = [0.0; 5];
        let mut u = Given::new(&few);
        let how = Fieldwork::default();
        let (s, v) = (Serosurvey::default(), VerbalAutopsy::default());
        observe(&rec, &how, &s, &v, &mut u).unwrap();
        assert!(u.short());
        let bad_moves = [[1, 7, 1, -1]];
        let bad = Record {
            moves: &bad_moves,
            ..rec
        };
        assert!(observe(&bad, &how, &s, &v, &mut Rng::new(1)).is_err());
    }

    // ------------------------------------------------------------ the fixes, one by one

    fn off() -> (Serosurvey, VerbalAutopsy) {
        let s = Serosurvey {
            enabled: false,
            ..Serosurvey::default()
        };
        let v = VerbalAutopsy {
            enabled: false,
            ..VerbalAutopsy::default()
        };
        (s, v)
    }

    /// Everyone found (uniforms 0), serosurvey and VA off.
    fn observe_all(rec: &Record) -> Result<HouseholdObservation, String> {
        let zeros = vec![0.0; 100_000];
        let (s, v) = off();
        observe(rec, &Fieldwork::default(), &s, &v, &mut Given::new(&zeros))
    }

    /// A chain of `k` generations born under observation and never seen: G (person 0, household
    /// 0 at place 0, seen at 0.0 and 0.5) has M1 at 0.1001, M1 has M2 at 0.1002, …; each dies
    /// before the visit at 0.5 (M_i at 0.45 - i/10,000), which records the deaths. Whether M_i is
    /// observed from birth depends on whether M_(i-1) is, so the fixed point needs k + 1 passes.
    fn chain(k: usize) -> Fixture {
        let n = k + 1;
        let b = |i: usize| 0.1 + i as f64 * 1e-4;
        let d = |i: usize| 0.45 - i as f64 * 1e-4;
        let mut ev_type = vec![EV_INITIATE];
        let mut ev_time = vec![0.0];
        let mut moves = Vec::new();
        for i in 1..=k {
            moves.push([ev_type.len() as i64, i as i64, -1, 0]);
            ev_type.push(EV_BIRTH);
            ev_time.push(b(i));
        }
        for i in (1..=k).rev() {
            moves.push([ev_type.len() as i64, i as i64, 0, -1]);
            ev_type.push(EV_DEATH);
            ev_time.push(d(i));
        }
        let mut hh0 = vec![-1; n];
        hh0[0] = 0;
        Fixture {
            mother: (0..n as i64).map(|i| i - 1).collect(),
            dob: (0..n).map(|i| if i == 0 { -30.0 } else { b(i) }).collect(),
            sex: vec![0; n],
            hiv: vec![false; n],
            doi: vec![f64::NAN; n],
            cause: vec![1; n],
            h_pos: vec![0.0],
            h_start: vec![-10.0],
            h_end: vec![f64::NAN],
            h_start_ev: vec![-1],
            persons0: vec![0],
            hh0,
            status0: vec![RES; n],
            households0: vec![0],
            ev_type,
            ev_time,
            moves,
            roles: Vec::new(),
        }
    }

    #[test]
    fn fix1_the_fixed_point_runs_until_nothing_changes() {
        // 8 generations: 9 passes (the Python stopped at 6 and mixed two passes' outputs)
        let f = chain(8);
        let rec = Record {
            horizon: 1.0,
            ..f.record()
        };
        let ob = observe_all(&rec).unwrap();
        assert_eq!(ob.passes, 9);
        assert!(ob.episode_obs.from_birth[1..].iter().all(|&x| x));
        assert!(ob.episode_obs.death_rec[1..].iter().all(|&x| x));
        assert_eq!(ob.periods.pid, (0..9).collect::<Vec<i64>>());
        assert_eq!(ob.silent_babies, 0);
        // each period of M_i: from her birth to her recorded death, reported at the visit at 0.5
        for i in 1..9 {
            assert_eq!(ob.periods.start[i], f.dob[i]);
            assert_eq!(ob.periods.end[i], 0.45 - i as f64 * 1e-4);
            assert_eq!(ob.visits.t[ob.periods.stop_v[i] as usize], 0.5);
        }
        // the guard: 999 generations converge in its 1,000 passes, 1,000 would need 1,001
        let f = chain(999);
        let rec = Record {
            horizon: 1.0,
            ..f.record()
        };
        assert_eq!(observe_all(&rec).unwrap().passes, MAX_BABY_PASSES);
        let f = chain(1000);
        let rec = Record {
            horizon: 1.0,
            ..f.record()
        };
        let err = observe_all(&rec).unwrap_err();
        assert!(err.contains("no fixed point"), "{err}");
    }

    #[test]
    fn fix2_times_are_compared_exactly() {
        // the mother's household numbered 200,000, and her death 1e-10 years after the visit
        // at 1.125: she is seen at that visit, and her death is reported at the next one
        let h = 200_000usize;
        let mut f = fixture();
        for v in [&mut f.h_pos, &mut f.h_start, &mut f.h_end] {
            v.resize(h + 1, f64::NAN);
        }
        f.h_start_ev.resize(h + 1, -1);
        (f.h_pos[h], f.h_start[h], f.h_end[h]) = (0.5, -10.0, f64::NAN);
        f.h_pos[0] = f64::NAN; // household 0 is no longer in the record
        f.hh0[0] = h as i64;
        f.households0 = vec![1, h as i64];
        for m in &mut f.moves {
            for x in &mut m[2..] {
                if *x == 0 {
                    *x = h as i64;
                }
            }
        }
        let death = 1.125 + 1e-10;
        f.ev_time[5] = death;
        // the Python's keys, household · BIG + t with BIG = 2 + 28 · 0.5 + 10, merge them
        let big = 26.0;
        assert_eq!(h as f64 * big + 1.125, h as f64 * big + death);
        let ob = observe_all(&f.record()).unwrap();
        let seen: Vec<f64> = (0..ob.obs.pid.len())
            .filter(|&i| ob.obs.pid[i] == 0)
            .map(|i| ob.obs.t[i])
            .collect();
        assert_eq!(seen, vec![0.125, 0.625, 1.125]);
        let x = &ob.episode_obs;
        assert!(x.death_rec[0]);
        assert_eq!(ob.visits.t[x.death_v[0] as usize], 1.625);
        assert_eq!(
            (ob.periods.end[0], ob.periods.stop_kind[0]),
            (death, EV_DEATH)
        );
    }

    #[test]
    fn fix3_sero_and_va_draw_only_what_they_use() {
        let f = fixture();
        let rec = f.record();
        let how = Fieldwork::default();
        // 4 rounds, 8 visits (all found); 3 tests offered (the mother at 0.125 and 1.125, the
        // man at 0.0): accepted only the second (consent 0.8); 1 recorded death, interview
        // not done (completion 0.9)
        let mut u_in = vec![0.0; 12];
        u_in.extend([0.9, 0.0, 0.9]); // acceptances
        u_in.push(0.5); // the accepted test's result
        u_in.push(0.95); // the VA's completion
        u_in.push(0.0); // never used
        let (s, v) = (Serosurvey::default(), VerbalAutopsy::default());
        let mut u = Given::new(&u_in);
        let ob = observe(&rec, &how, &s, &v, &mut u).unwrap();
        assert_eq!(u.used(), 12 + 3 + 1 + 1);
        assert_eq!(ob.tests.result, vec![T_REFUSED, T_POS, T_REFUSED]);
        assert_eq!(
            (ob.va.done.clone(), ob.va.cause.clone()),
            (vec![false], vec![VA_NONE])
        );
        // VA off: nothing drawn for it; serosurvey off too: nothing after the visits
        let (s_off, v_off) = off();
        let mut u = Given::new(&u_in);
        observe(&rec, &how, &s, &v_off, &mut u).unwrap();
        assert_eq!(u.used(), 12 + 3 + 1);
        let mut u = Given::new(&u_in);
        observe(&rec, &how, &s_off, &v_off, &mut u).unwrap();
        assert_eq!(u.used(), 12);
        // an interview done draws its cause: AIDS (sensitivity 0.8)
        let mut u_in = vec![0.0; 12];
        u_in.extend([0.5, 0.5, 0.0]);
        let mut u = Given::new(&u_in);
        let ob = observe(&rec, &how, &s_off, &v, &mut u).unwrap();
        assert_eq!(u.used(), 12 + 2);
        assert_eq!(ob.va.cause, vec![VA_AIDS]);
    }

    #[test]
    fn fix4_true_births_are_counted_per_baby() {
        // twins: person 3 born with person 1 at event 3; the record's roles name one mother
        let mut f = fixture();
        f.mother.push(0);
        f.dob.push(0.6);
        f.sex.push(0);
        f.hiv.push(false);
        f.doi.push(f64::NAN);
        f.cause.push(0);
        f.hh0.push(-1);
        f.status0.push(RES);
        f.moves.insert(3, [3, 3, -1, 0]);
        f.roles.push([3, 3, 0]);
        let rec = f.record();
        let tr = true_rates(&rec, 5.0, 21);
        assert_eq!(tr.b.iter().sum::<f64>(), 2.0);
        assert_eq!(tr.b[5], 2.0);
        let ob = observe_all(&rec).unwrap();
        assert_eq!(
            observed_rates(&rec, &ob.observed_periods(), 5.0, 21).b[5],
            2.0
        );
        // the rates read no roles
        let no_roles = Record { roles: &[], ..rec };
        let tr0 = true_rates(&no_roles, 5.0, 21);
        assert_eq!((tr0.b, tr0.e, tr0.d), (tr.b, tr.e, tr.d));
    }

    #[test]
    fn fix5_the_end_household_among_ties_is_the_earliest() {
        // the man moves from household 1 to household 0 at 0.9 (event 4), and leaves the area
        // from household 0 at the same instant (event 5): his residences in both end at 0.9
        let mut f = fixture();
        f.ev_type = vec![EV_INITIATE, EV_OUT, 7, EV_BIRTH, 4, EV_OUT, EV_DEATH];
        f.ev_time = vec![0.0, 0.3, 0.4, 0.6, 0.9, 0.9, 1.3];
        f.moves = vec![
            [1, 2, 1, -1],
            [2, 2, -1, 1],
            [3, 1, -1, 0],
            [4, 2, 1, 0],
            [5, 2, 0, -1],
            [6, 0, 0, -1],
        ];
        let ob = observe_all(&f.record()).unwrap();
        let rs = &ob.residences;
        assert_eq!(
            (rs.pid[3..].to_vec(), rs.hh[3..].to_vec()),
            (vec![2, 2], vec![1, 0])
        );
        assert_eq!((rs.end[3], rs.end[4]), (0.9, 0.9));
        // his last period in the area ends in household 1, where he lived; his departure is
        // noticed at its next visit (1.0), not household 0's (1.125)
        let e = 3;
        assert_eq!((ob.episodes.pid[e], ob.episodes.end[e]), (2, 0.9));
        assert_eq!(ob.episode_obs.end_hh[e], 1);
        assert_eq!(ob.visits.t[ob.episode_obs.notice_v[e] as usize], 1.0);
    }

    #[test]
    fn fix6_a_baby_born_as_its_mother_dies_is_observed_from_birth() {
        // the mother dies in childbirth: her death (event 4) at the birth's instant, 0.6
        let mut f = fixture();
        f.ev_type = vec![EV_INITIATE, EV_OUT, 7, EV_BIRTH, EV_DEATH, EV_OUT];
        f.ev_time = vec![0.0, 0.3, 0.4, 0.6, 0.6, 0.9];
        f.moves = vec![
            [1, 2, 1, -1],
            [2, 2, -1, 1],
            [3, 1, -1, 0],
            [4, 0, 0, -1],
            [5, 2, 1, -1],
        ];
        let rec = f.record();
        let ob = observe_all(&rec).unwrap();
        // her observed period ends at her recorded death, 0.6, reported at household 0's
        // visit at 0.625; the baby is observed from birth and reported with her death
        assert_eq!((ob.episodes.pid[0], ob.episodes.pid[1]), (0, 1));
        assert!(ob.episode_obs.death_rec[0]);
        assert_eq!(ob.periods.end[0], 0.6);
        assert!(ob.episode_obs.from_birth[1]);
        assert_eq!(ob.episode_obs.report_v[1], ob.episode_obs.death_v[0]);
        assert_eq!(ob.visits.t[ob.episode_obs.report_v[1] as usize], 0.625);
        assert_eq!(ob.periods.start[1], 0.6);
        // so the birth counts in the observed rates, as in the true ones
        assert_eq!(true_rates(&rec, 5.0, 21).b[5], 1.0);
        assert_eq!(
            observed_rates(&rec, &ob.observed_periods(), 5.0, 21).b[5],
            1.0
        );
    }
}
