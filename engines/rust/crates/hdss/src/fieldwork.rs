//! The fieldwork of a simulated HDSS or census (`observation.observe`).
//!
//! - Rounds start every 1 / rounds-per-year years, with day 0 the start of the projection. Each
//!   round's fieldwork lasts a set number of months. Everyone has a fixed place on the route, so
//!   they are visited on the same day of every round; a baby born here takes its mother's place
//!   (the same household).
//! - Each round has its own found rate, drawn uniformly between two bounds. At each visit, a
//!   person who is there is found with that probability, independently.
//! - A person is enrolled the first time they are found alive. The initial census is round 0.
//! - A baby whose birth falls while its mother is under observation is registered from birth:
//!   the mother reports the birth at her next contact, and the date is taken as fact.
//! - A registered person's death is recorded at the first successful visit after it (the
//!   household reports it, with the date), up to [`DEATH_ROUNDS`] rounds later.
//! - Likewise a registered person's departure (out-migration): the person's place is still
//!   visited, and the first successful visit after the move records it, with its date, up to
//!   [`DEATH_ROUNDS`] rounds later (Sam, 2026-12-05; before, nobody was visited after moving
//!   out, and a departure was never recorded).
//! - Observed time runs from enrollment (or birth, for babies registered from birth) to the last
//!   date the person was found alive, or to the death or move date if it was recorded.

use demog::stochastic::{BORN, DIED, EMIGRATED, Micro};
use prng::Rng;

use crate::{DAYS, Times};

/// Rounds after a death or a departure in which it can still be reported.
pub const DEATH_ROUNDS: usize = 24;

/// A visit's result: enrolled.
pub const ENROLLED: u8 = 0;
/// A visit's result: a birth registered (the baby enrolled from birth).
pub const BIRTH_REG: u8 = 1;
/// A visit's result: found alive.
pub const SEEN: u8 = 2;
/// A visit's result: a death recorded.
pub const DEATH_REC: u8 = 3;
/// A visit's result: a departure (out-migration) recorded.
pub const MOVE_REC: u8 = 4;

/// How the fieldwork is done.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Fieldwork {
    /// Rounds per year.
    pub rounds_per_year: f64,
    /// Months of fieldwork per round (at most a round's length).
    pub round_months: f64,
    /// Each round's found rate is drawn uniformly between these.
    pub found: (f64, f64),
}

impl Default for Fieldwork {
    fn default() -> Self {
        Fieldwork {
            rounds_per_year: 2.0,
            round_months: 3.0,
            found: (0.90, 0.98),
        }
    }
}

/// Per round.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Rounds {
    /// First day.
    pub start_day: Vec<f64>,
    /// Last day of fieldwork.
    pub end_day: Vec<f64>,
    /// The round's found rate.
    pub found_rate: Vec<f64>,
    /// People there to visit.
    pub visited: Vec<i64>,
    /// People found.
    pub found: Vec<i64>,
    /// Deaths recorded in the round.
    pub deaths_recorded: Vec<i64>,
    /// Departures recorded in the round.
    pub moves_recorded: Vec<i64>,
}

/// Every visit attempt, by person and then round.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Attempts {
    /// The person.
    pub pid: Vec<usize>,
    /// The round.
    pub round: Vec<usize>,
    /// The day.
    pub day: Vec<f64>,
    /// Whether the team found the household.
    pub hit: Vec<bool>,
    /// Whether the person had died by then.
    pub dead: Vec<bool>,
    /// Whether the person had moved out by then.
    pub gone: Vec<bool>,
}

/// The observation dates: enrollment, later dates found alive, the date a death or a departure
/// was recorded; sorted by person, day and result.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Visits {
    /// The person.
    pub pid: Vec<usize>,
    /// The day.
    pub day: Vec<f64>,
    /// [`ENROLLED`], [`BIRTH_REG`], [`SEEN`], [`DEATH_REC`] or [`MOVE_REC`].
    pub result: Vec<u8>,
}

/// What the fieldwork found. Per-person days are NaN (or ∞ for unrecorded deaths) for people
/// never registered.
#[derive(Clone, Debug, PartialEq)]
pub struct Observation {
    /// Days between rounds.
    pub cycle: f64,
    /// Days of fieldwork per round.
    pub fieldwork: f64,
    /// The last day simulated.
    pub horizon_day: f64,
    /// Per round.
    pub rounds: Rounds,
    /// Whether each person was ever registered.
    pub registered: Vec<bool>,
    /// Whether each person was registered from birth.
    pub from_birth: Vec<bool>,
    /// Enrollment day.
    pub enroll: Vec<f64>,
    /// First day observed.
    pub obs_start: Vec<f64>,
    /// Last day observed.
    pub obs_end: Vec<f64>,
    /// Whether the death was recorded.
    pub death_known: Vec<bool>,
    /// Day the death was recorded (∞ if not).
    pub death_rec: Vec<f64>,
    /// Whether the departure was recorded.
    pub move_known: Vec<bool>,
    /// Day the departure was recorded (∞ if not).
    pub move_rec: Vec<f64>,
    /// Observation dates per person.
    pub n_visits: Vec<i64>,
    /// Every visit attempt.
    pub attempts: Attempts,
    /// The observation dates.
    pub visits: Visits,
}

/// Simulates the fieldwork over `horizon` years of a run whose people are `micro`, with exact
/// times `times`.
pub fn observe(
    times: &Times,
    micro: &Micro,
    horizon: f64,
    rng: &mut Rng,
    how: &Fieldwork,
) -> Observation {
    let c = DAYS / how.rounds_per_year;
    let l = (how.round_months / 12.0 * DAYS).min(c);
    let hd = horizon * DAYS;
    let r_count = ((hd / c).ceil() as usize).max(1);
    let (lo, hi) = if how.found.0 <= how.found.1 {
        how.found
    } else {
        (how.found.1, how.found.0)
    };
    let p_round: Vec<f64> = (0..r_count)
        .map(|_| lo + rng.uniform() * (hi - lo))
        .collect();

    let count = micro.len();
    let born_here = |i: usize| micro.entry[i] == BORN && micro.mother[i] >= 0;
    // places on the route: a baby born here takes its mother's (her mother's, and so on)
    let mut pos: Vec<f64> = (0..count).map(|_| rng.uniform() * l).collect();
    for i in 0..count {
        let mut j = i;
        for _ in 0..1000 {
            if !born_here(j) {
                break;
            }
            j = micro.mother[j] as usize;
        }
        pos[i] = pos[j];
    }

    let ent: Vec<f64> = times.entry.iter().map(|t| t * DAYS).collect();
    let ext: Vec<f64> = times
        .exit
        .iter()
        .map(|t| {
            if t.is_finite() {
                t * DAYS
            } else {
                f64::INFINITY
            }
        })
        .collect();
    let bday: Vec<f64> = times.birth.iter().map(|t| t * DAYS).collect();

    // the visit attempts, person by person
    let mut att = Attempts::default();
    let mut first_seen = vec![f64::INFINITY; count];
    let mut last_seen = vec![f64::NAN; count];
    let mut death_hit = vec![f64::INFINITY; count];
    let mut move_hit = vec![f64::INFINITY; count];
    // each person's days found alive, ascending: seen_days[seen_at[i]..seen_at[i + 1]]
    let mut seen_days: Vec<f64> = Vec::new();
    let mut seen_at = vec![0usize; count + 1];
    for i in 0..count {
        let r0 = ((ent[i] - pos[i]) / c).ceil().max(0.0);
        let mut r_end = ((hd - pos[i]) / c).ceil();
        let r_exit = ((ext[i] - pos[i]) / c).ceil();
        if micro.exit[i] == EMIGRATED || micro.exit[i] == DIED {
            r_end = r_end.min(r_exit + DEATH_ROUNDS as f64);
        }
        let died = micro.exit[i] == DIED;
        let moved = micro.exit[i] == EMIGRATED;
        if r_end > r0 {
            let rounds = p_round.iter().enumerate();
            for (r, &p) in rounds.take(r_end as usize).skip(r0 as usize) {
                let day = r as f64 * c + pos[i];
                let dead = died && day >= ext[i];
                let gone = moved && day >= ext[i];
                let hit = rng.uniform() < p;
                att.pid.push(i);
                att.round.push(r);
                att.day.push(day);
                att.hit.push(hit);
                att.dead.push(dead);
                att.gone.push(gone);
                if hit && !dead && !gone {
                    if first_seen[i].is_infinite() {
                        first_seen[i] = day;
                    }
                    last_seen[i] = day;
                    seen_days.push(day);
                } else if hit && dead && death_hit[i].is_infinite() {
                    death_hit[i] = day;
                } else if hit && gone && move_hit[i].is_infinite() {
                    move_hit[i] = day;
                }
            }
        }
        seen_at[i + 1] = seen_days.len();
    }
    let seen_any: Vec<bool> = first_seen.iter().map(|d| d.is_finite()).collect();
    let end_seen: Vec<f64> = (0..count)
        .map(|i| {
            if seen_any[i] && (death_hit[i].is_finite() || move_hit[i].is_finite()) {
                ext[i]
            } else {
                last_seen[i]
            }
        })
        .collect();

    // babies born while their mother was under observation are registered from birth, and the
    // mother reports the birth at her first contact on or after it
    let mut from_birth = vec![false; count];
    let mut report = vec![f64::INFINITY; count];
    for i in 0..count {
        if !born_here(i) {
            continue;
        }
        let m = micro.mother[i] as usize;
        if !(seen_any[m] && first_seen[m] <= bday[i] && bday[i] <= end_seen[m]) {
            continue;
        }
        from_birth[i] = true;
        let days = &seen_days[seen_at[m]..seen_at[m + 1]];
        let k = days.partition_point(|&d| d < bday[i]);
        report[i] = if k < days.len() {
            days[k]
        } else if death_hit[m].is_finite() && death_hit[m] >= bday[i] {
            death_hit[m]
        } else if move_hit[m].is_finite() && move_hit[m] >= bday[i] {
            move_hit[m]
        } else {
            f64::INFINITY
        };
    }

    let registered: Vec<bool> = (0..count).map(|i| seen_any[i] || from_birth[i]).collect();
    let mut death_rec = vec![f64::INFINITY; count];
    let mut move_rec = vec![f64::INFINITY; count];
    let mut alive_rep = vec![false; count];
    for i in 0..count {
        if registered[i] && micro.exit[i] == DIED {
            death_rec[i] = death_hit[i];
        }
        if registered[i] && micro.exit[i] == EMIGRATED {
            move_rec[i] = move_hit[i];
        }
        // the mother's report also tells the baby's status: alive and here then, or dead or
        // gone (with the date)
        alive_rep[i] = from_birth[i] && report[i] < ext[i];
        if from_birth[i] && micro.exit[i] == DIED && !alive_rep[i] {
            death_rec[i] = death_rec[i].min(report[i]);
        }
        if from_birth[i] && micro.exit[i] == EMIGRATED && !alive_rep[i] {
            move_rec[i] = move_rec[i].min(report[i]);
        }
    }
    let death_known: Vec<bool> = death_rec.iter().map(|d| d.is_finite()).collect();
    let move_known: Vec<bool> = move_rec.iter().map(|d| d.is_finite()).collect();

    let mut enroll = vec![f64::NAN; count];
    let mut obs_start = vec![f64::NAN; count];
    let mut obs_end = vec![f64::NAN; count];
    for i in 0..count {
        if !registered[i] {
            continue;
        }
        let mut last_alive = if seen_any[i] {
            last_seen[i]
        } else {
            f64::NEG_INFINITY
        };
        if alive_rep[i] {
            last_alive = last_alive.max(report[i]);
        }
        enroll[i] = if from_birth[i] {
            first_seen[i]
                .min(report[i])
                .min(death_rec[i])
                .min(move_rec[i])
        } else {
            first_seen[i]
        };
        obs_start[i] = if from_birth[i] {
            bday[i]
        } else {
            first_seen[i]
        };
        let end = if death_known[i] || move_known[i] {
            ext[i]
        } else if last_alive.is_finite() {
            last_alive
        } else {
            bday[i]
        };
        obs_end[i] = end.max(obs_start[i]);
    }

    // observation dates, person by person: sorted by day then result, with a "seen" on a day
    // already listed for that person dropped
    let mut visits = Visits::default();
    let mut n_visits = vec![0i64; count];
    let mut mine: Vec<(f64, u8)> = Vec::new();
    for i in 0..count {
        if !registered[i] {
            continue;
        }
        mine.clear();
        mine.push((enroll[i], if from_birth[i] { BIRTH_REG } else { ENROLLED }));
        mine.extend(
            seen_days[seen_at[i]..seen_at[i + 1]]
                .iter()
                .map(|&d| (d, SEEN)),
        );
        if alive_rep[i] {
            mine.push((report[i], SEEN));
        }
        if death_known[i] {
            mine.push((death_rec[i], DEATH_REC));
        }
        if move_known[i] {
            mine.push((move_rec[i], MOVE_REC));
        }
        mine.sort_by(|a, b| a.0.total_cmp(&b.0).then(a.1.cmp(&b.1)));
        let mut prev: Option<f64> = None;
        for &(day, result) in &mine {
            if result == SEEN && prev.is_some_and(|p| (day - p).abs() < 1e-6) {
                continue;
            }
            visits.pid.push(i);
            visits.day.push(day);
            visits.result.push(result);
            n_visits[i] += 1;
            prev = Some(day);
        }
    }

    // rounds: who was there to visit, how many were found, deaths and departures recorded
    let mut rounds = Rounds {
        start_day: (0..r_count).map(|r| r as f64 * c).collect(),
        end_day: (0..r_count).map(|r| r as f64 * c + l).collect(),
        found_rate: p_round,
        visited: vec![0; r_count],
        found: vec![0; r_count],
        deaths_recorded: vec![0; r_count],
        moves_recorded: vec![0; r_count],
    };
    for k in 0..att.pid.len() {
        if !att.dead[k] && !att.gone[k] {
            rounds.visited[att.round[k]] += 1;
            if att.hit[k] {
                rounds.found[att.round[k]] += 1;
            }
        }
    }
    for (days, tally) in [
        (&death_rec, &mut rounds.deaths_recorded),
        (&move_rec, &mut rounds.moves_recorded),
    ] {
        for &d in days.iter().filter(|d| d.is_finite()) {
            let r = (d / c).floor();
            if r >= 0.0 && (r as usize) < r_count {
                tally[r as usize] += 1;
            }
        }
    }

    Observation {
        cycle: c,
        fieldwork: l,
        horizon_day: hd,
        rounds,
        registered,
        from_birth,
        enroll,
        obs_start,
        obs_end,
        death_known,
        death_rec,
        move_known,
        move_rec,
        n_visits,
        attempts: att,
        visits,
    }
}
