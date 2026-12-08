//! The Projection tab's stochastic simulator in SPEHR (Sam, 2026-12-05;
//! `docs/design/observed-episodes.md`, section 2): the truth and observed databases of a run of
//! the stochastic twin of the CCPM (`demog::stochastic`, with exact times from `hdss::dates`)
//! and of its HDSS (`hdss::fieldwork`), with the same metadata as the SPEHS tab's, so that
//! every analysis applies. Persons only: the twin has no households or unions.
//!
//! **Truth** (a perfect register): the record starts at 0 (Initiate, "Start of record"); every
//! person who lived in the area is a state; a person present at the start is enrolled then
//! (influence 2, Start) and has a birth before the record (7) with their mother's (70) where
//! the run knows her; a birth in the area starts observation (7, Start; the mother's 70); an
//! in-migrant arrives (10, Start; "first arrival"), born elsewhere (7, recorded at the arrival);
//! a death (9) and an out-migration (11) stop it; the end of the record (14, at the horizon)
//! stops everyone still there (79). Events are made in order of time.
//!
//! **Observed** (what the fieldwork recorded; `hdss::fieldwork`): the HDSS starts at 0
//! (Initiate, "Start of HDSS"); each observation date is an Observation event (2) with its
//! round and "found"; each registered person is a state, named at their first observation
//! date; a person found alive at a date is observed there (5): Start at the first (unless
//! registered from birth, when their birth, 7, starts it), Stop-Start after, Stop at the last
//! unless a death or departure was recorded; a recorded death (9) or departure (11) is an
//! event at its date, recorded by the visit that learnt of it, and stops observation; an
//! in-migrant's arrival (10) is an event at its date, recorded at enrollment; every registered
//! person's birth (7) is recorded at their first date, with their mother's (70) if she is
//! registered.
//!
//! Times are years since the start of the projection (the fieldwork's days ÷ 365.25); the
//! builder turns them into timestamps from `start` (seconds since 1970).

use crate::check::checked;
use crate::schema::*;
use crate::tables::{Builder, Tables, Text};

/// Days per year (`hdss::DAYS`).
const DAYS: f64 = 365.25;

/// Entry codes of `demog::stochastic` (`Micro::entry`).
pub const INITIAL: i64 = 0;
/// Born in the area.
pub const BORN: i64 = 1;
/// Arrived (in-migrated).
pub const IMMIGRATED: i64 = 2;
/// Exit codes (`Micro::exit`): still there.
pub const ALIVE: i64 = 0;
/// Died.
pub const DIED: i64 = 1;
/// Moved out.
pub const EMIGRATED: i64 = 2;

/// Visit results of `hdss::fieldwork` (`Visits::result`).
pub const ENROLLED: i64 = 0;
/// A birth registered.
pub const BIRTH_REG: i64 = 1;
/// Found alive.
pub const SEEN: i64 = 2;
/// A death recorded.
pub const DEATH_REC: i64 = 3;
/// A departure recorded.
pub const MOVE_REC: i64 = 4;

/// A run of the twin: its people (`Micro`) and their exact times (`Times`), in years since the
/// start of the projection.
pub struct TwinRecord<'a> {
    /// Sex: 0 female, 1 male.
    pub sex: &'a [i64],
    /// The mother's index, -1 if none.
    pub mother: &'a [i64],
    /// [`INITIAL`], [`BORN`] or [`IMMIGRATED`].
    pub entry: &'a [i64],
    /// [`ALIVE`], [`DIED`] or [`EMIGRATED`].
    pub exit: &'a [i64],
    /// Exact time of birth.
    pub birth: &'a [f64],
    /// Exact time of entry (0 for the initial population).
    pub entry_t: &'a [f64],
    /// Exact time of exit (not finite if none).
    pub exit_t: &'a [f64],
    /// Years simulated.
    pub horizon: f64,
}

/// What the twin's fieldwork recorded (`hdss::fieldwork::Observation`), in days.
pub struct TwinObserved<'a> {
    /// Days between rounds.
    pub cycle: f64,
    /// Whether each person was registered.
    pub registered: &'a [bool],
    /// Whether registered from birth.
    pub from_birth: &'a [bool],
    /// Whether the death was recorded.
    pub death_known: &'a [bool],
    /// Whether the departure was recorded.
    pub move_known: &'a [bool],
    /// The observation dates: person, day and result, sorted by person, day and result.
    pub visit_pid: &'a [i64],
    /// Their days.
    pub visit_day: &'a [f64],
    /// Their results ([`ENROLLED`], [`BIRTH_REG`], [`SEEN`], [`DEATH_REC`], [`MOVE_REC`]).
    pub visit_result: &'a [i64],
}

impl TwinRecord<'_> {
    fn len(&self) -> usize {
        self.sex.len()
    }

    /// Errors if the columns differ in length or name a mother out of range.
    pub fn check(&self) -> Result<(), String> {
        let n = self.len();
        let lens = [
            self.mother.len(),
            self.entry.len(),
            self.exit.len(),
            self.birth.len(),
            self.entry_t.len(),
            self.exit_t.len(),
        ];
        if lens.iter().any(|&l| l != n) {
            return Err("the twin's person columns differ in length".into());
        }
        if self.mother.iter().any(|&m| m >= n as i64) {
            return Err("a mother out of range".into());
        }
        if !self.horizon.is_finite() || self.horizon < 0.0 {
            return Err("the horizon must be finite and not negative".into());
        }
        Ok(())
    }
}

impl TwinObserved<'_> {
    /// Errors if the observation does not fit the record.
    pub fn check(&self, n: usize) -> Result<(), String> {
        let lens = [
            self.registered.len(),
            self.from_birth.len(),
            self.death_known.len(),
            self.move_known.len(),
        ];
        if lens.iter().any(|&l| l != n) {
            return Err("observation and person records differ in length".into());
        }
        let v = self.visit_pid.len();
        if self.visit_day.len() != v || self.visit_result.len() != v {
            return Err("the visit columns differ in length".into());
        }
        if self
            .visit_pid
            .iter()
            .any(|&p| p < 0 || p >= n as i64 || !self.registered[p as usize])
        {
            return Err("a visit to a person not registered".into());
        }
        if self.visit_pid.windows(2).any(|w| w[0] > w[1]) {
            return Err("the visits are not sorted by person".into());
        }
        if self.cycle.is_nan() || self.cycle <= 0.0 {
            return Err("the cycle must be positive".into());
        }
        Ok(())
    }
}

/// The entries and exits of the truth, in the order they are made at one instant.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
enum Truth {
    /// A birth before the record (the initial population).
    BirthBefore,
    /// An in-migrant's birth elsewhere.
    BirthElsewhere,
    /// An arrival.
    Arrive,
    /// A birth in the area.
    Born,
    /// A death.
    Death,
    /// A departure.
    Leave,
}

/// The SPEHR tables of the twin's complete history, with timestamps from `start`.
pub fn build_twin_truth(rec: &TwinRecord, start: i64) -> Result<Tables, String> {
    rec.check()?;
    let n = rec.len();
    let mut b = Builder::new();
    let init = b.event(ET_INITIATE, 0.0, None);
    b.event_text(
        init,
        ET_INITIATE,
        AT_NAME,
        Text::Fixed("Start of record"),
        init,
    );
    // The forecast has no HIV in its model, so this register does not say that it holds every
    // HIV infection (`AT_INFECTIONS`, which `truth` writes): its HIV tables stay missing, not 0.
    let place = b.state(ST_PLACE);
    b.influence(1, init, place, O_NONE, None);
    b.state_text(place, ST_PLACE, AT_NAME, Text::Fixed("Study area"), init);

    // the events, in order of time (then kind, then person)
    let mut evs: Vec<(f64, Truth, usize)> = Vec::new();
    for i in 0..n {
        match rec.entry[i] {
            INITIAL => evs.push((rec.birth[i], Truth::BirthBefore, i)),
            BORN => evs.push((rec.birth[i], Truth::Born, i)),
            _ => {
                evs.push((rec.birth[i], Truth::BirthElsewhere, i));
                evs.push((rec.entry_t[i], Truth::Arrive, i));
            }
        }
        if rec.exit_t[i].is_finite() {
            match rec.exit[i] {
                DIED => evs.push((rec.exit_t[i], Truth::Death, i)),
                EMIGRATED => evs.push((rec.exit_t[i], Truth::Leave, i)),
                _ => {}
            }
        }
    }
    evs.sort_by(|a, b| a.0.total_cmp(&b.0).then(a.1.cmp(&b.1)).then(a.2.cmp(&b.2)));
    // event IDs follow Initiate (1) in that order; a birth elsewhere is recorded at the arrival
    let first_ev = b.next_event();
    let mut arrival = vec![0i64; n];
    for (k, &(_, kind, i)) in evs.iter().enumerate() {
        if kind == Truth::Arrive {
            arrival[i] = first_ev + k as i64;
        }
    }
    let mut entry_ev = vec![init; n];
    for (k, &(t, kind, i)) in evs.iter().enumerate() {
        let id = first_ev + k as i64;
        let (et, obs) = match kind {
            Truth::BirthBefore => (ET_BIRTH, Some(init)),
            Truth::BirthElsewhere => (ET_BIRTH, Some(arrival[i])),
            Truth::Born => (ET_BIRTH, None),
            Truth::Arrive => (ET_MOVE, None),
            Truth::Death => (ET_DEATH, None),
            Truth::Leave => (ET_MOVE, None),
        };
        b.event(et, t, obs);
        if matches!(kind, Truth::Born | Truth::Arrive) {
            entry_ev[i] = id;
        }
    }

    // persons: everyone who lived in the area, in the run's order
    let first = b.states(ST_PERSON, n);
    let ps = |i: usize| first + i as i64;
    for (i, &oe) in entry_ev.iter().enumerate() {
        b.state_text(ps(i), ST_PERSON, AT_NAME, Text::Name('P', i as i64), oe);
    }
    for (i, &oe) in entry_ev.iter().enumerate() {
        b.state_number(ps(i), ST_PERSON, AT_SEX, rec.sex[i], oe);
    }
    for (i, &oe) in entry_ev.iter().enumerate() {
        b.state_number(ps(i), ST_PERSON, AT_KEY, i as i64, oe);
    }
    for (i, &oe) in entry_ev.iter().enumerate() {
        let how = match rec.entry[i] {
            INITIAL => "initial",
            BORN => "born",
            _ => "newcomer",
        };
        b.state_text(ps(i), ST_PERSON, AT_ENTRY, Text::Fixed(how), oe);
    }
    // enrolled at the start
    for i in (0..n).filter(|&i| rec.entry[i] == INITIAL) {
        b.influence(2, init, ps(i), O_START, None);
    }
    for (k, &(_, kind, i)) in evs.iter().enumerate() {
        let e = first_ev + k as i64;
        match kind {
            Truth::BirthBefore | Truth::BirthElsewhere | Truth::Born => {
                let action = if kind == Truth::Born { O_START } else { O_NONE };
                b.influence(7, e, ps(i), action, None);
                let m = rec.mother[i];
                if m >= 0 {
                    b.influence(70, e, ps(m as usize), O_NONE, None);
                }
            }
            Truth::Arrive => {
                b.influence(10, e, ps(i), O_START, None);
                b.event_text(e, ET_MOVE, AT_MOVE_KIND, Text::Fixed("first arrival"), e);
            }
            Truth::Death => b.influence(9, e, ps(i), O_STOP, None),
            Truth::Leave => b.influence(11, e, ps(i), O_STOP, None),
        }
    }
    // the end of the record
    let end = b.event(ET_END, rec.horizon, None);
    b.event_text(end, ET_END, AT_NAME, Text::Fixed("End of record"), end);
    for i in 0..n {
        let gone = rec.exit_t[i].is_finite() && rec.exit[i] != ALIVE;
        if !gone {
            b.influence(79, end, ps(i), O_STOP, None);
        }
    }
    let t = b.finish(start);
    checked(&t)?;
    Ok(t)
}

/// The SPEHR tables of what the twin's HDSS recorded, with timestamps from `start`.
pub fn build_twin_observed(
    rec: &TwinRecord,
    ob: &TwinObserved,
    start: i64,
) -> Result<Tables, String> {
    rec.check()?;
    let n = rec.len();
    ob.check(n)?;
    let mut b = Builder::new();
    let init = b.event(ET_INITIATE, 0.0, None);
    b.event_text(
        init,
        ET_INITIATE,
        AT_NAME,
        Text::Fixed("Start of HDSS"),
        init,
    );
    let place = b.state(ST_PLACE);
    b.influence(1, init, place, O_NONE, None);
    b.state_text(place, ST_PLACE, AT_NAME, Text::Fixed("Study area"), init);

    // the observation dates, one event each
    let nv = ob.visit_pid.len();
    let v0 = b.next_event();
    for &d in ob.visit_day {
        b.event(ET_OBSERVATION, d / DAYS, None);
    }
    for k in 0..nv {
        let e = v0 + k as i64;
        let round = (ob.visit_day[k] / ob.cycle).floor() as i64;
        b.event_number(e, ET_OBSERVATION, AT_ROUND, round, e);
    }
    for k in 0..nv {
        let e = v0 + k as i64;
        b.event_number(e, ET_OBSERVATION, AT_FOUND, 1, e);
    }

    // each registered person's visits
    let reg: Vec<usize> = (0..n).filter(|&i| ob.registered[i]).collect();
    let mut first_visit = vec![usize::MAX; n];
    let mut visits: Vec<Vec<usize>> = vec![Vec::new(); n];
    for (k, &p) in ob.visit_pid.iter().enumerate() {
        let p = p as usize;
        if first_visit[p] == usize::MAX {
            first_visit[p] = k;
        }
        visits[p].push(k);
    }
    if let Some(&i) = reg.iter().find(|&&i| first_visit[i] == usize::MAX) {
        return Err(format!(
            "person {i} is registered but has no observation date"
        ));
    }
    let first = b.states(ST_PERSON, reg.len());
    let mut p_state = vec![0i64; n];
    for (j, &i) in reg.iter().enumerate() {
        p_state[i] = first + j as i64;
    }
    let ps = |i: usize| p_state[i];
    let oe = |i: usize| v0 + first_visit[i] as i64;
    for &i in &reg {
        b.state_text(ps(i), ST_PERSON, AT_NAME, Text::Name('P', i as i64), oe(i));
    }
    for &i in &reg {
        b.state_number(ps(i), ST_PERSON, AT_SEX, rec.sex[i], oe(i));
    }
    for &i in &reg {
        b.state_number(ps(i), ST_PERSON, AT_KEY, i as i64, oe(i));
    }

    // births, recorded at the first date; observation starts at a birth registered from birth
    let eb = b.next_event();
    for &i in &reg {
        b.event(ET_BIRTH, rec.birth[i], Some(oe(i)));
    }
    for (j, &i) in reg.iter().enumerate() {
        let action = if ob.from_birth[i] { O_START } else { O_NONE };
        b.influence(7, eb + j as i64, ps(i), action, None);
    }
    for (j, &i) in reg.iter().enumerate() {
        let m = rec.mother[i];
        if m >= 0 && ob.registered[m as usize] {
            b.influence(70, eb + j as i64, ps(m as usize), O_NONE, None);
        }
    }

    // observations: the dates found alive (enrolled, seen, or a birth reported while the baby
    // was alive and there)
    for &i in &reg {
        let exit_day = if rec.exit_t[i].is_finite() && rec.exit[i] != ALIVE {
            rec.exit_t[i] * DAYS
        } else {
            f64::INFINITY
        };
        let alive: Vec<usize> = visits[i]
            .iter()
            .copied()
            .filter(|&k| match ob.visit_result[k] {
                ENROLLED | SEEN => true,
                BIRTH_REG => ob.visit_day[k] < exit_day,
                _ => false,
            })
            .collect();
        let ended = ob.death_known[i] || ob.move_known[i];
        let m = alive.len();
        for (j, &k) in alive.iter().enumerate() {
            let e = v0 + k as i64;
            let starts = j == 0 && !ob.from_birth[i];
            let stops = j + 1 == m && !ended;
            match (starts, stops) {
                (true, true) => {
                    b.influence(5, e, ps(i), O_START, Some(e));
                    b.influence(5, e, ps(i), O_STOP, Some(e));
                }
                (true, false) => b.influence(5, e, ps(i), O_START, Some(e)),
                (false, true) => b.influence(5, e, ps(i), O_STOP, Some(e)),
                (false, false) => b.influence(5, e, ps(i), O_STOPSTART, Some(e)),
            }
        }
    }

    // recorded deaths and departures, at their dates, recorded by the visit that learnt of them
    for (known, result, et, itype) in [
        (ob.death_known, DEATH_REC, ET_DEATH, 9),
        (ob.move_known, MOVE_REC, ET_MOVE, 11),
    ] {
        let rows: Vec<(usize, i64)> = reg
            .iter()
            .filter(|&&i| known[i])
            .map(|&i| {
                let k = visits[i]
                    .iter()
                    .copied()
                    .find(|&k| ob.visit_result[k] == result);
                (i, k.map_or(-1, |k| v0 + k as i64))
            })
            .collect();
        if let Some(&(i, _)) = rows.iter().find(|r| r.1 < 0) {
            return Err(format!("person {i}: an exit recorded without its visit"));
        }
        let e0 = b.next_event();
        for &(i, v) in &rows {
            b.event(et, rec.exit_t[i], Some(v));
        }
        for (j, &(i, v)) in rows.iter().enumerate() {
            b.influence(itype, e0 + j as i64, ps(i), O_STOP, Some(v));
        }
    }

    // in-migrants' arrivals, at their dates, recorded at enrollment
    let arrivals: Vec<usize> = reg
        .iter()
        .copied()
        .filter(|&i| rec.entry[i] == IMMIGRATED && !ob.from_birth[i])
        .collect();
    let ea = b.next_event();
    for &i in &arrivals {
        b.event(ET_MOVE, rec.entry_t[i], Some(oe(i)));
    }
    for (j, &i) in arrivals.iter().enumerate() {
        b.influence(10, ea + j as i64, ps(i), O_NONE, Some(oe(i)));
    }
    for (j, &i) in arrivals.iter().enumerate() {
        let e = ea + j as i64;
        b.event_text(
            e,
            ET_MOVE,
            AT_MOVE_KIND,
            Text::Fixed("first arrival"),
            oe(i),
        );
    }

    let t = b.finish(start);
    checked(&t)?;
    Ok(t)
}
