//! The forecast: the CCPM's population run person by person, with chance, in continuous time.
//!
//! Every person has an id, sex, mother, birth interval (the step of birth), how and in which
//! step they entered and left, and **exact times**: of birth, of entry and of exit (years since
//! the start). The run draws them itself, at the rates of each person's exact age (Sam's choice
//! "full (b)", 2026-12-09: `docs/decisions.md`). Until then the run decided only the step of each
//! event, and `hdss::dates` inferred the times afterwards; births at ages 15 to 19 then came out
//! 3 to 5% above the input rate with 5-year steps.
//!
//! **The rates.** Death rates, net migration rates and fertility are constant within an age
//! group and within a step (step t takes its own schedules: [`simulate_path`]). Over step
//! (t, t + n), someone in age group g at t meets group g's rates until their age-group birthday,
//! at t + n − u (u is their age above the group's lower bound at t, the same at every step's
//! start), and group g + 1's after it; in the open group, its rates throughout.
//!
//! **Each person present in a step**, from the step's start (or their birth or arrival in it) to
//! its end, independently:
//! - **dies** at the first event of a process with the death rates at their exact ages;
//! - where the net migration rate is negative, **emigrates** at the first event of a process
//!   with that rate (as a positive rate of leaving), competing with death: whichever comes
//!   first is the exit;
//! - where it is positive, while present, **brings immigrants** as a Poisson process with that
//!   rate: each is a person of the same sex and exact age who arrives then, and is present from
//!   then on in the same way (and may bring immigrants in turn);
//! - if a woman, while present, has **births** as a Poisson process with the fertility of her
//!   exact age. Each baby is a girl with probability 1 / (1 + srb), and is present from birth in
//!   the same way, in age group 0.
//!
//! **The people present at the start** have exact ages spread within their age group as the
//! first step's life table has them: above the group's lower bound, a time with density
//! proportional to exp(−M v) on (0, n), M the group's death rate; in the open group, an
//! exponential with its death rate, capped at [`OPEN_EXTRA_CAP`] years.
//!
//! **The projection is the expected value of the run only up to its own approximation.** The
//! CCPM spreads each step's births evenly over it and takes survival and migration as if ages in
//! a group were spread as in the life table; the run follows exact ages. After 100 years with
//! 5-year steps the mean of 2,000 runs is below the projection by 0.02% (TFR 2.5), 0.21% (3.5)
//! and 1.46% (8), at most 0.05% with 1-year steps (`docs/simulators/scripts/forecast_mean.py`).
//! Moves compete with death, so with strong migration the run's net migrants are 2.4% above the
//! projection's at 5-year steps (`docs/design/scripts/exact-dates/flows.py`). With one set of
//! schedules repeated as a path the run is the same run, draw for draw.
//!
//! Python reference: `apps/teaching/tests/reference/stochastic.py`, the same model with numpy's
//! random numbers; the two are checked against each other statistically.

use prng::{Rng, poisson};

use crate::ccpm::Schedules;
use crate::{BySex, FEMALE, MALE};

/// How a person entered: in the initial population.
pub const INITIAL: u8 = 0;
/// How a person entered: born during the run.
pub const BORN: u8 = 1;
/// How a person entered: immigrated.
pub const IMMIGRATED: u8 = 2;
/// How a person left: still present at the end.
pub const ALIVE: u8 = 0;
/// How a person left: died.
pub const DIED: u8 = 1;
/// How a person left: emigrated.
pub const EMIGRATED: u8 = 2;
/// Years above the open group's lower bound, at most, for someone in it at the start.
pub const OPEN_EXTRA_CAP: f64 = 30.0;

/// A step in which more than this many times `max_alive` people are ever present is abandoned:
/// the run stops at the end of the step before. The limit on the people present is checked at the
/// end of a step, and without this one a step whose rates are far too high (per 1,000 read as per
/// person, say) would fill the computer's memory before it ended.
pub const STEP_LIMIT: usize = 4;

/// Person records, one column per field; a person's id is their index.
#[derive(Clone, Debug, Default)]
pub struct Micro {
    /// [`FEMALE`] or [`MALE`].
    pub sex: Vec<u8>,
    /// Birth interval: born in step `birth`, or `−1 − g` for the initial population's group g.
    pub birth: Vec<i32>,
    /// The mother's id, or −1.
    pub mother: Vec<i64>,
    /// [`INITIAL`], [`BORN`] or [`IMMIGRATED`].
    pub entry: Vec<u8>,
    /// The step of entry (−1 for the initial population).
    pub entry_int: Vec<i32>,
    /// [`ALIVE`], [`DIED`] or [`EMIGRATED`].
    pub exit: Vec<u8>,
    /// The step of exit (−1 if still present).
    pub exit_int: Vec<i32>,
    /// The exact time of birth, in years since the start (negative for the initial population).
    pub t_birth: Vec<f64>,
    /// The exact time of entry: 0 for the initial population, birth for those born here, arrival
    /// for immigrants.
    pub t_entry: Vec<f64>,
    /// The exact time of death or departure; NaN while still present.
    pub t_exit: Vec<f64>,
}

impl Micro {
    #[allow(clippy::too_many_arguments)]
    fn add(
        &mut self,
        sex: u8,
        birth: i32,
        mother: i64,
        entry: u8,
        entry_int: i32,
        t_birth: f64,
        t_entry: f64,
    ) -> usize {
        self.sex.push(sex);
        self.birth.push(birth);
        self.mother.push(mother);
        self.entry.push(entry);
        self.entry_int.push(entry_int);
        self.exit.push(ALIVE);
        self.exit_int.push(-1);
        self.t_birth.push(t_birth);
        self.t_entry.push(t_entry);
        self.t_exit.push(f64::NAN);
        self.sex.len() - 1
    }

    fn leave(&mut self, id: usize, how: u8, step: i32, at: f64) {
        self.exit[id] = how;
        self.exit_int[id] = step;
        self.t_exit[id] = at;
    }

    /// Undo step `step`: drop the people who came in it (the records from `len` on), and bring
    /// back those who left in it.
    fn undo_step(&mut self, len: usize, step: i32) {
        self.sex.truncate(len);
        self.birth.truncate(len);
        self.mother.truncate(len);
        self.entry.truncate(len);
        self.entry_int.truncate(len);
        self.exit.truncate(len);
        self.exit_int.truncate(len);
        self.t_birth.truncate(len);
        self.t_entry.truncate(len);
        self.t_exit.truncate(len);
        for id in 0..len {
            if self.exit_int[id] == step {
                self.leave(id, ALIVE, -1, f64::NAN);
            }
        }
    }

    /// The number of people recorded.
    pub fn len(&self) -> usize {
        self.sex.len()
    }

    /// Whether no one is recorded.
    pub fn is_empty(&self) -> bool {
        self.sex.is_empty()
    }
}

/// Records compare bit for bit, so that NaN (an exit time while still present) equals NaN.
impl PartialEq for Micro {
    fn eq(&self, o: &Self) -> bool {
        let bits = |v: &[f64]| v.iter().map(|x| x.to_bits()).collect::<Vec<u64>>();
        self.sex == o.sex
            && self.birth == o.birth
            && self.mother == o.mother
            && self.entry == o.entry
            && self.entry_int == o.entry_int
            && self.exit == o.exit
            && self.exit_int == o.exit_int
            && bits(&self.t_birth) == bits(&o.t_birth)
            && bits(&self.t_entry) == bits(&o.t_entry)
            && bits(&self.t_exit) == bits(&o.t_exit)
    }
}

/// One run. Counts and flows after a run stops early (see [`simulate`]) are NaN.
#[derive(Clone, Debug, PartialEq)]
pub struct Run {
    /// Counts by sex and age group at times 0, n, …, steps·n.
    pub counts: Vec<BySex>,
    /// Births by sex, per step.
    pub births: Vec<[f64; 2]>,
    /// Births by the mother's age group at the birth, per step.
    pub births_age: Vec<Vec<f64>>,
    /// Deaths by sex (newborns who die in the step included), per step.
    pub deaths: Vec<[f64; 2]>,
    /// Immigrants by sex, per step.
    pub immigrants: Vec<[f64; 2]>,
    /// Emigrants by sex, per step.
    pub emigrants: Vec<[f64; 2]>,
    /// Person records, when asked for.
    pub micro: Option<Micro>,
    /// Whether the run stopped early because more than `max_alive` people were present, or
    /// because more than [`STEP_LIMIT`] times that many passed through one step.
    pub truncated: bool,
}

/// A person: id, sex, birth interval and exact time of birth.
#[derive(Clone, Copy, Debug)]
struct Person {
    id: usize,
    sex: u8,
    birth: i32,
    born_at: f64,
}

/// Records, or only ids when none are kept.
struct Book {
    micro: Option<Micro>,
    next_id: usize,
}

impl Book {
    #[allow(clippy::too_many_arguments)]
    fn add(
        &mut self,
        sex: u8,
        birth: i32,
        mother: i64,
        entry: u8,
        step: i32,
        t_birth: f64,
        t_entry: f64,
    ) -> usize {
        match &mut self.micro {
            Some(m) => m.add(sex, birth, mother, entry, step, t_birth, t_entry),
            None => {
                self.next_id += 1;
                self.next_id - 1
            }
        }
    }

    fn leave(&mut self, id: usize, how: u8, step: i32, at: f64) {
        if let Some(m) = &mut self.micro {
            m.leave(id, how, step, at);
        }
    }
}

/// The rates of one step: death rates and net migration rates by sex and age group, fertility by
/// age group, and the share of births that are girls.
#[derive(Clone, Copy)]
pub(crate) struct Rates<'a> {
    mx: &'a BySex,
    nu: Option<&'a BySex>,
    fx: &'a [f64],
    girls: f64,
}

impl<'a> Rates<'a> {
    pub(crate) fn of(s: &'a Schedules) -> Self {
        Rates {
            mx: &s.mx,
            nu: s.nu.as_ref(),
            fx: &s.fx,
            girls: 1.0 / (1.0 + s.srb),
        }
    }

    fn nu(&self, s: usize, g: usize) -> f64 {
        self.nu.map_or(0.0, |v| v[s][g])
    }
}

/// A rate that is `before` until time `cross` and `after` from then on.
#[derive(Clone, Copy, Debug)]
struct TwoRates {
    cross: f64,
    before: f64,
    after: f64,
}

impl TwoRates {
    /// The time at which the hazard accumulated from `from` reaches `e`, if before `to`.
    fn reach(self, from: f64, to: f64, mut e: f64) -> Option<f64> {
        let c = self.cross.clamp(from, to);
        if self.before > 0.0 {
            let h = self.before * (c - from);
            if e < h {
                return Some(from + e / self.before);
            }
            e -= h;
        }
        if self.after > 0.0 {
            let from = c.max(from);
            let h = self.after * (to - from);
            if e < h {
                return Some(from + e / self.after);
            }
        }
        None
    }

    /// The first event of a process with these rates over (`from`, `to`), if any.
    fn first(self, rng: &mut Rng, from: f64, to: f64) -> Option<f64> {
        if self.before <= 0.0 && self.after <= 0.0 {
            return None;
        }
        self.reach(from, to, exp1(rng))
    }
}

/// An exponential with mean 1.
fn exp1(rng: &mut Rng) -> f64 {
    -(1.0 - rng.uniform()).ln()
}

/// A time with density proportional to exp(−rate · v) on (0, `length`) (uniform when the rate is
/// 0): a time above an age group's lower bound, as the life table spreads ages within it.
fn trunc_exp(rng: &mut Rng, rate: f64, length: f64) -> f64 {
    let u = rng.uniform();
    if rate > 0.0 {
        (-(u * (-rate * length).exp_m1()).ln_1p() / rate).min(length)
    } else {
        u * length
    }
}

/// A run of `steps` steps in `n`-year groups; `at(k)` gives step k's rates.
#[allow(clippy::too_many_arguments)]
fn simulate_with<'a>(
    n: usize,
    g_count: usize,
    at: impl Fn(usize) -> Rates<'a>,
    k0: &[Vec<u64>; 2],
    steps: usize,
    rng: &mut Rng,
    max_alive: usize,
    keep_micro: bool,
) -> Run {
    let last = g_count - 1;
    let w = n as f64;
    // a person's age group at the start of step k (0 for those born in it)
    let group = |birth: i32, k: i64| -> usize {
        if i64::from(birth) >= k {
            0
        } else {
            ((k - 1 - i64::from(birth)) as usize).min(last)
        }
    };

    let nan2 = [f64::NAN; 2];
    let mut run = Run {
        counts: vec![[vec![f64::NAN; g_count], vec![f64::NAN; g_count]]; steps + 1],
        births: vec![nan2; steps],
        births_age: vec![vec![f64::NAN; g_count]; steps],
        deaths: vec![nan2; steps],
        immigrants: vec![nan2; steps],
        emigrants: vec![nan2; steps],
        micro: None,
        truncated: false,
    };
    run.counts[0] = [FEMALE, MALE].map(|s| k0[s].iter().map(|&v| v as f64).collect());

    let mut book = Book {
        micro: keep_micro.then(Micro::default),
        next_id: 0,
    };
    // the people present at the start, with exact ages as the first step's life table has them
    let first = (steps > 0).then(|| at(0));
    let mut alive: Vec<Person> = Vec::new();
    for s in [FEMALE, MALE] {
        for (g, &count) in k0[s].iter().enumerate() {
            let birth = -1 - g as i32;
            let rate = first.map_or(0.0, |r| r.mx[s][g]);
            for _ in 0..count {
                let above = if g == last {
                    (exp1(rng) / rate).min(OPEN_EXTRA_CAP)
                } else {
                    trunc_exp(rng, rate, w)
                };
                let born_at = -(g as f64 * w + above);
                let id = book.add(s as u8, birth, -1, INITIAL, -1, born_at, 0.0);
                alive.push(Person {
                    id,
                    sex: s as u8,
                    birth,
                    born_at,
                });
            }
        }
    }

    // the people present in a step, and when they came: the step's start, birth or arrival
    let mut here: Vec<(Person, f64)> = Vec::new();
    let most = max_alive.max(alive.len()).saturating_mul(STEP_LIMIT);
    'steps: for k in 0..steps {
        let step = k as i32;
        let r = at(k);
        let (t0, t1) = (k as f64 * w, (k + 1) as f64 * w);
        let mut births = [0.0; 2];
        let mut births_age = vec![0.0; g_count];
        let mut deaths = [0.0; 2];
        let mut immigrants = [0.0; 2];
        let mut emigrants = [0.0; 2];

        let recorded = book.micro.as_ref().map_or(0, Micro::len);
        // more came than one step may hold: the run ends as it was when the step began
        let abandon = |run: &mut Run, book: &mut Book| {
            run.truncated = true;
            if let Some(m) = &mut book.micro {
                m.undo_step(recorded, step);
            }
        };
        here.clear();
        here.extend(alive.iter().map(|&p| (p, t0)));
        let mut next: Vec<Person> = Vec::with_capacity(alive.len());
        let mut i = 0;
        while i < here.len() {
            let (p, from) = here[i];
            i += 1;
            let s = p.sex as usize;
            let g = group(p.birth, k as i64);
            let g1 = (g + 1).min(last);
            // their age-group birthday (none in the open group)
            let cross = if g == last {
                f64::INFINITY
            } else {
                p.born_at + (g + 1) as f64 * w
            };
            let two = |a: f64, b: f64| TwoRates {
                cross,
                before: a,
                after: b,
            };
            let (nu0, nu1) = (r.nu(s, g), r.nu(s, g1));
            let death = two(r.mx[s][g], r.mx[s][g1]).first(rng, from, t1);
            let leave = two((-nu0).max(0.0), (-nu1).max(0.0)).first(rng, from, t1);
            let (until, how) = match (death, leave) {
                (Some(d), Some(e)) if e < d => (e, EMIGRATED),
                (Some(d), _) => (d, DIED),
                (None, Some(e)) => (e, EMIGRATED),
                (None, None) => (t1, ALIVE),
            };
            // immigrants of the same sex and exact age, while present
            let bring = two(nu0.max(0.0), nu1.max(0.0));
            if bring.before > 0.0 || bring.after > 0.0 {
                let mut t = from;
                while let Some(a) = bring.reach(t, until, exp1(rng)) {
                    if here.len() >= most {
                        abandon(&mut run, &mut book);
                        break 'steps;
                    }
                    let id = book.add(p.sex, p.birth, -1, IMMIGRATED, step, p.born_at, a);
                    immigrants[s] += 1.0;
                    here.push((Person { id, ..p }, a));
                    t = a;
                }
            }
            // births, while present, at the fertility of her exact age
            if s == FEMALE {
                let c = cross.clamp(from, until);
                for (lo, hi, gb) in [(from, c, g), (c, until, g1)] {
                    let count = poisson(rng, r.fx[gb] * (hi - lo));
                    if count > most.saturating_sub(here.len()) as u64 {
                        abandon(&mut run, &mut book);
                        break 'steps;
                    }
                    for _ in 0..count {
                        let t = lo + rng.uniform() * (hi - lo);
                        let sex = if rng.uniform() >= r.girls {
                            MALE
                        } else {
                            FEMALE
                        };
                        let id = book.add(sex as u8, step, p.id as i64, BORN, step, t, t);
                        births[sex] += 1.0;
                        births_age[gb] += 1.0;
                        let baby = Person {
                            id,
                            sex: sex as u8,
                            birth: step,
                            born_at: t,
                        };
                        here.push((baby, t));
                    }
                }
            }
            match how {
                DIED => {
                    deaths[s] += 1.0;
                    book.leave(p.id, DIED, step, until);
                }
                EMIGRATED => {
                    emigrants[s] += 1.0;
                    book.leave(p.id, EMIGRATED, step, until);
                }
                _ => next.push(p),
            }
        }
        alive = next;

        let mut counts: BySex = [vec![0.0; g_count], vec![0.0; g_count]];
        for p in &alive {
            counts[p.sex as usize][group(p.birth, k as i64 + 1)] += 1.0;
        }
        run.counts[k + 1] = counts;
        run.births[k] = births;
        run.births_age[k] = births_age;
        run.deaths[k] = deaths;
        run.immigrants[k] = immigrants;
        run.emigrants[k] = emigrants;
        if alive.len() > max_alive {
            run.truncated = true;
            break;
        }
    }
    run.micro = book.micro;
    run
}

/// One run from integer counts `k0` for `steps` steps. It stops early, after the step in which
/// more than `max_alive` people are present, or before a step that more than [`STEP_LIMIT`] times
/// as many pass through. With `keep_micro`, it keeps every person's record.
pub fn simulate(
    sch: &Schedules,
    k0: &[Vec<u64>; 2],
    steps: usize,
    rng: &mut Rng,
    max_alive: usize,
    keep_micro: bool,
) -> Run {
    let r = Rates::of(sch);
    simulate_with(
        sch.n,
        sch.groups(),
        |_| r,
        k0,
        steps,
        rng,
        max_alive,
        keep_micro,
    )
}

/// One run with schedules that may change between steps: step t uses `path[t]`, for
/// `path.len()` steps. Otherwise as [`simulate`].
pub fn simulate_path(
    path: &[Schedules],
    k0: &[Vec<u64>; 2],
    rng: &mut Rng,
    max_alive: usize,
    keep_micro: bool,
) -> Run {
    let (n, g_count) = width_and_groups(path, k0);
    let at = |k: usize| Rates::of(&path[k]);
    simulate_with(n, g_count, at, k0, path.len(), rng, max_alive, keep_micro)
}

/// The width and the number of groups of a path's schedules (of `k0` when it has no steps).
fn width_and_groups(path: &[Schedules], k0: &[Vec<u64>; 2]) -> (usize, usize) {
    path.first()
        .map_or((1, k0[FEMALE].len()), |s| (s.n, s.groups()))
}

/// At most this many threads for [`run_replicates`].
pub const MAX_THREADS: usize = 8;

/// `reps` independent runs from one `seed` (replicate i uses the i-th of
/// [`prng::stream_seeds`]); person records for the replicates in `keep`.
///
/// Replicates run on up to [`MAX_THREADS`] threads where the platform has them (natively), and
/// one after another where it does not (Pyodide). Each replicate has its own generator, so the
/// results are the same either way.
pub fn run_replicates(
    sch: &Schedules,
    k0: &[Vec<u64>; 2],
    steps: usize,
    reps: usize,
    seed: u64,
    keep: &[usize],
    max_alive: usize,
) -> Vec<Run> {
    let threads = std::thread::available_parallelism()
        .map_or(1, |n| n.get())
        .min(MAX_THREADS);
    run_replicates_on(sch, k0, steps, reps, seed, keep, max_alive, threads)
}

/// [`run_replicates`] on `threads` threads (1: no threads).
#[allow(clippy::too_many_arguments)]
pub fn run_replicates_on(
    sch: &Schedules,
    k0: &[Vec<u64>; 2],
    steps: usize,
    reps: usize,
    seed: u64,
    keep: &[usize],
    max_alive: usize,
    threads: usize,
) -> Vec<Run> {
    let r = Rates::of(sch);
    let at = |_: usize| r;
    let seeds = prng::stream_seeds(seed, reps);
    let one = |i: usize| {
        let mut rng = Rng::new(seeds[i]);
        let keep = keep.contains(&i);
        simulate_with(
            sch.n,
            sch.groups(),
            at,
            k0,
            steps,
            &mut rng,
            max_alive,
            keep,
        )
    };
    replicates(one, reps, threads)
}

/// [`run_replicates`] with schedules that may change between steps: step t uses `path[t]`, for
/// `path.len()` steps.
pub fn run_replicates_path(
    path: &[Schedules],
    k0: &[Vec<u64>; 2],
    reps: usize,
    seed: u64,
    keep: &[usize],
    max_alive: usize,
) -> Vec<Run> {
    let threads = std::thread::available_parallelism()
        .map_or(1, |n| n.get())
        .min(MAX_THREADS);
    run_replicates_path_on(path, k0, reps, seed, keep, max_alive, threads)
}

/// [`run_replicates_path`] on `threads` threads (1: no threads).
pub fn run_replicates_path_on(
    path: &[Schedules],
    k0: &[Vec<u64>; 2],
    reps: usize,
    seed: u64,
    keep: &[usize],
    max_alive: usize,
    threads: usize,
) -> Vec<Run> {
    let (n, g_count) = width_and_groups(path, k0);
    let at = |k: usize| Rates::of(&path[k]);
    let seeds = prng::stream_seeds(seed, reps);
    let one = |i: usize| {
        let mut rng = Rng::new(seeds[i]);
        let keep = keep.contains(&i);
        simulate_with(n, g_count, at, k0, path.len(), &mut rng, max_alive, keep)
    };
    replicates(one, reps, threads)
}

/// Replicates 0..`reps`, each made by `one`, on `threads` threads (1: no threads), in order.
fn replicates(one: impl Fn(usize) -> Run + Sync, reps: usize, threads: usize) -> Vec<Run> {
    let threads = threads.clamp(1, reps.max(1));
    if threads == 1 {
        return (0..reps).map(one).collect();
    }
    // thread t runs replicates t, t + threads, t + 2 threads, …
    let mut done: Vec<(usize, Run)> = std::thread::scope(|scope| {
        let workers: Vec<_> = (0..threads)
            .map(|t| {
                let one = &one;
                scope.spawn(move || {
                    (t..reps)
                        .step_by(threads)
                        .map(|i| (i, one(i)))
                        .collect::<Vec<_>>()
                })
            })
            .collect();
        workers
            .into_iter()
            .flat_map(|w| w.join().expect("a replicate panicked"))
            .collect()
    });
    done.sort_by_key(|(i, _)| *i);
    done.into_iter().map(|(_, r)| r).collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::ccpm::{InitialKind, initial_population, project};
    use crate::{migration, svd};

    fn schedules(n: usize, level: f64, women: f64) -> Schedules {
        Schedules {
            n,
            nu: Some(migration::schedule(level, 23.0, 0.3, women, n)),
            mx: svd::mx_groups([0.0, 0.0, 0.0], n),
            fx: svd::fx_groups(3.5, 0.0, 0.0, n),
            srb: 1.05,
        }
    }

    #[test]
    fn truncated_exponential_stays_inside() {
        let mut rng = Rng::new(1);
        for _ in 0..10_000 {
            let v = trunc_exp(&mut rng, 0.7, 2.5);
            assert!((0.0..=2.5).contains(&v));
        }
    }

    /// Records reproduce the counts at every time, and the flows.
    #[test]
    fn records_reproduce_counts_and_flows() {
        for level in [-12.0, 0.0, 10.0] {
            let sch = schedules(5, level, 0.8);
            let k0 = initial_population(&sch, 800, InitialKind::Stable);
            let run = &run_replicates(&sch, &k0, 12, 1, 7, &[0], 1_000_000)[0];
            let m = run.micro.as_ref().unwrap();
            let g_count = sch.groups() as i64;
            for k in 0..=12i64 {
                let mut c: BySex = [vec![0.0; g_count as usize], vec![0.0; g_count as usize]];
                for id in 0..m.len() {
                    let entered = if m.entry[id] == INITIAL {
                        -1
                    } else {
                        m.entry_int[id] as i64
                    };
                    let present =
                        entered < k && (m.exit[id] == ALIVE || m.exit_int[id] as i64 >= k);
                    if present {
                        let g = (k - 1 - m.birth[id] as i64).min(g_count - 1) as usize;
                        c[m.sex[id] as usize][g] += 1.0;
                    }
                }
                assert_eq!(c, run.counts[k as usize], "level {level}, time {k}");
            }
            let total = |v: &[[f64; 2]]| v.iter().map(|x| x[0] + x[1]).sum::<f64>();
            let n_where = |f: &dyn Fn(usize) -> bool| (0..m.len()).filter(|&i| f(i)).count() as f64;
            assert_eq!(n_where(&|i| m.entry[i] == BORN), total(&run.births));
            assert_eq!(
                n_where(&|i| m.entry[i] == IMMIGRATED),
                total(&run.immigrants)
            );
            assert_eq!(n_where(&|i| m.exit[i] == DIED), total(&run.deaths));
            assert_eq!(n_where(&|i| m.exit[i] == EMIGRATED), total(&run.emigrants));
        }
    }

    /// The z-score of the mean of `x` (one value per run) against `want`.
    fn z(x: &[f64], want: f64) -> f64 {
        let reps = x.len() as f64;
        let mean = x.iter().sum::<f64>() / reps;
        let var = x.iter().map(|v| (v - mean).powi(2)).sum::<f64>() / (reps - 1.0);
        (mean - want) / (var / reps).sqrt()
    }

    /// The mean of many runs is the CCPM, within the projection's own approximation, which is
    /// far smaller than these runs can show (z-scores of the total at each time).
    #[test]
    fn mean_is_the_ccpm() {
        for (n, level) in [(5, 0.0), (5, -12.0), (1, 10.0)] {
            let sch = schedules(n, level, 0.8);
            let k0 = initial_population(&sch, 1500, InitialKind::Rectangular);
            let steps = 30 / n;
            let k0f: BySex = [FEMALE, MALE].map(|s| k0[s].iter().map(|&v| v as f64).collect());
            let det = project(&sch, &k0f, steps);
            let runs = run_replicates(&sch, &k0, steps, 300, 2024, &[], 1_000_000);
            for t in 1..=steps {
                let tot: Vec<f64> = runs
                    .iter()
                    .map(|r| r.counts[t].iter().flatten().sum())
                    .collect();
                let zt = z(&tot, det.k[t].iter().flatten().sum());
                assert!(zt.abs() < 4.0, "n {n}, level {level}, t {t}: z {zt}");
            }
        }
    }

    /// A path that changes: fertility falls and mortality improves, step by step.
    fn changing(n: usize, steps: usize) -> Vec<Schedules> {
        (0..steps)
            .map(|t| {
                let w = (t as f64 + 0.5) / steps as f64;
                Schedules {
                    n,
                    nu: Some(migration::schedule(8.0 - 16.0 * w, 23.0, 0.3, 0.8, n)),
                    mx: svd::mx_groups([-1.0 + 2.0 * w, 0.0, 0.0], n),
                    fx: svd::fx_groups(6.0 - 4.0 * w, 0.0, 0.0, n),
                    srb: 1.05,
                }
            })
            .collect()
    }

    /// A path with one sharp change, half way: death rates rise (a crisis; the other way than
    /// in [`changing`]) and their age pattern changes, fertility falls from a TFR of `tfr` to
    /// 2.5 and moves from young mothers to older ones, and net immigration turns to net
    /// emigration.
    fn sharp(n: usize, steps: usize, tfr: f64) -> Vec<Schedules> {
        (0..steps)
            .map(|t| {
                let early = t < steps / 2;
                let (level, zm, zf) = if early {
                    (8.0, [1.0, 0.0, 0.0], -1.5)
                } else {
                    (-8.0, [-2.0, 1.0, 0.0], 1.5)
                };
                Schedules {
                    n,
                    nu: Some(migration::schedule(level, 23.0, 0.3, 0.8, n)),
                    mx: svd::mx_groups(zm, n),
                    fx: svd::fx_groups(if early { tfr } else { 2.5 }, zf, 0.0, n),
                    srb: 1.05,
                }
            })
            .collect()
    }

    /// One set of schedules repeated is the run it was: the same draws in the same order.
    #[test]
    fn a_constant_path_is_the_same_run() {
        for (n, level) in [(5, -12.0), (1, 10.0)] {
            let sch = schedules(n, level, 0.8);
            let k0 = initial_population(&sch, 500, InitialKind::Stable);
            let steps = 40 / n;
            let path = vec![sch.clone(); steps];
            let was = run_replicates(&sch, &k0, steps, 4, 11, &[0, 2], 1_000_000);
            let now = run_replicates_path(&path, &k0, 4, 11, &[0, 2], 1_000_000);
            assert_eq!(was, now, "n {n}");
            let k0f: BySex = [FEMALE, MALE].map(|s| k0[s].iter().map(|&v| v as f64).collect());
            assert_eq!(
                project(&sch, &k0f, steps),
                crate::ccpm::project_path(&path, &k0f)
            );
        }
    }

    /// With schedules that change, the mean of many runs is the projection with the same
    /// schedules, within its own approximation (z-scores of the total at each time, and of each
    /// step's births and deaths).
    #[test]
    fn mean_is_the_ccpm_on_a_changing_path() {
        for n in [5, 1] {
            let steps = 40 / n;
            let path = changing(n, steps);
            let k0 = initial_population(&path[0], 1500, InitialKind::Stable);
            let k0f: BySex = [FEMALE, MALE].map(|s| k0[s].iter().map(|&v| v as f64).collect());
            let det = crate::ccpm::project_path(&path, &k0f);
            // not the projection with the first step's schedules
            let fixed = project(&path[0], &k0f, steps);
            let total = |k: &BySex| k.iter().flatten().sum::<f64>();
            assert!((total(&det.k[steps]) / total(&fixed.k[steps]) - 1.0).abs() > 0.05);
            let runs = run_replicates_path(&path, &k0, 300, 2024, &[], 1_000_000);
            for t in 1..=steps {
                let got: Vec<f64> = runs.iter().map(|r| total(&r.counts[t])).collect();
                let zt = z(&got, total(&det.k[t]));
                assert!(zt.abs() < 4.0, "n {n}, t {t}: z {zt}");
                let f = &det.flows[t - 1];
                let births: Vec<f64> = runs.iter().map(|r| r.births[t - 1].iter().sum()).collect();
                let deaths: Vec<f64> = runs.iter().map(|r| r.deaths[t - 1].iter().sum()).collect();
                let zb = z(&births, f.births.iter().sum());
                let zd = z(&deaths, f.deaths.iter().sum());
                assert!(zb.abs() < 4.0 && zd.abs() < 4.0, "n {n}, t {t}: {zb} {zd}");
            }
        }
    }

    #[test]
    fn threads_do_not_change_results_on_a_path() {
        let path = changing(5, 8);
        let k0 = initial_population(&path[0], 400, InitialKind::Stable);
        let one = run_replicates_path_on(&path, &k0, 7, 5, &[2], 1_000_000, 1);
        let many = run_replicates_path_on(&path, &k0, 7, 5, &[2], 1_000_000, 3);
        assert_eq!(one, many);
    }

    #[test]
    fn threads_do_not_change_results() {
        let sch = schedules(5, 4.0, 0.8);
        let k0 = initial_population(&sch, 400, InitialKind::Stable);
        let one = run_replicates_on(&sch, &k0, 8, 7, 5, &[2], 1_000_000, 1);
        let many = run_replicates_on(&sch, &k0, 8, 7, 5, &[2], 1_000_000, 3);
        assert_eq!(one, many);
    }

    #[test]
    fn same_seed_same_runs_and_truncation() {
        let sch = schedules(5, 0.0, 0.8);
        let k0 = initial_population(&sch, 300, InitialKind::Stable);
        let a = run_replicates(&sch, &k0, 5, 3, 99, &[], 1_000_000);
        let b = run_replicates(&sch, &k0, 5, 3, 99, &[], 1_000_000);
        assert_eq!(a, b);
        assert_ne!(a[0].counts, a[1].counts);
        let cut = run_replicates(&sch, &k0, 20, 1, 99, &[], 320);
        assert!(cut[0].truncated);
        assert!(cut[0].counts[20][0][0].is_nan() && cut[0].births[19][0].is_nan());
    }

    /// Rates far too high stop the run inside the step, with the records as they were when the
    /// step began. The limits here are small, so that a failure of this test cannot grow large.
    #[test]
    fn a_runaway_step_is_abandoned() {
        let good = schedules(5, -5.0, 0.8);
        let k0 = initial_population(&good, 300, InitialKind::Stable);
        let mut births = good.clone();
        births.fx.iter_mut().for_each(|f| *f *= 1000.0);
        let mut arrivals = good.clone();
        for r in arrivals.nu.as_mut().unwrap() {
            r.iter_mut().for_each(|v| *v = 50.0);
        }
        for bad in [births, arrivals] {
            let path = [good.clone(), good.clone(), bad];
            let run = |path: &[Schedules]| {
                run_replicates_path_on(path, &k0, 1, 7, &[0], 2_000, 1).remove(0)
            };
            let (cut, whole) = (run(&path), run(&path[..2]));
            assert!(cut.truncated && !whole.truncated);
            assert_eq!(cut.counts[..3], whole.counts[..]);
            assert!(cut.counts[3][0][0].is_nan() && cut.births[2][0].is_nan());
            assert_eq!(cut.micro, whole.micro);
        }
    }

    /// Runs with people leaving and arriving, with their records: (records, schedules, steps).
    fn kept(n: usize, seeds: std::ops::Range<u64>) -> Vec<(Micro, Schedules, usize)> {
        let steps = 40 / n;
        let mut out = Vec::new();
        for seed in seeds {
            // net emigration, then net immigration of men and emigration of women
            for (level, women) in [(-10.0, 0.8), (8.0, -0.8)] {
                let sch = schedules(n, level, women);
                let k0 = initial_population(&sch, 3000, InitialKind::Stable);
                let run = run_replicates(&sch, &k0, steps, 1, seed, &[0], 1_000_000).remove(0);
                out.push((run.micro.unwrap(), sch, steps));
            }
        }
        out
    }

    /// Every time falls in the step the run gives it, in order, and births fall while the mother
    /// is present: so counts by exact age at step boundaries are the run's.
    fn in_their_steps(m: &Micro, g_count: usize, w: f64) {
        let g_count = g_count as i64;
        let within = |x: f64, k: i64| x >= k as f64 * w && x <= (k + 1) as f64 * w;
        for i in 0..m.len() {
            let b = i64::from(m.birth[i]);
            if b <= -g_count {
                assert!(m.t_birth[i] <= -((g_count - 1) as f64) * w);
            } else {
                assert!(within(m.t_birth[i], b), "birth {i}");
            }
            match m.entry[i] {
                INITIAL => assert_eq!(m.t_entry[i], 0.0),
                BORN => {
                    assert_eq!(m.t_entry[i], m.t_birth[i]);
                    let mom = m.mother[i] as usize;
                    assert!(m.t_birth[i] >= m.t_entry[mom]);
                    assert!(m.t_exit[mom].is_nan() || m.t_birth[i] <= m.t_exit[mom]);
                }
                _ => {
                    assert!(within(m.t_entry[i], i64::from(m.entry_int[i])));
                    assert!(m.t_entry[i] >= m.t_birth[i]);
                }
            }
            if m.exit[i] == ALIVE {
                assert!(m.t_exit[i].is_nan());
            } else {
                assert!(within(m.t_exit[i], i64::from(m.exit_int[i])), "exit {i}");
                assert!(m.t_exit[i] >= m.t_entry[i]);
            }
        }
    }

    #[test]
    fn times_fall_in_their_steps() {
        for n in [1usize, 5] {
            for (m, sch, _) in kept(n, 1..3) {
                in_their_steps(&m, sch.groups(), n as f64);
            }
        }
    }

    /// The first and last tenths of the step against the eight between, as a z-score (0 on
    /// average when the counts are even, or change in a straight line over the step).
    fn ends_against_middle(counts: &[f64; 10]) -> f64 {
        let ends = counts[0] + counts[9];
        let middle: f64 = counts[1..9].iter().sum();
        (ends / 2.0 - middle / 8.0) / (ends / 4.0 + middle / 64.0).sqrt()
    }

    /// Deaths of young children, births and emigrations do not crowd toward the ends of the
    /// step (as they did, before 2026-12-08, in the dates drawn after the run).
    #[test]
    fn events_do_not_crowd_toward_the_ends_of_the_step() {
        for n in [1usize, 5] {
            let w = n as f64;
            let mut young = [0.0; 10];
            let mut births = [0.0; 10];
            let mut moves = [0.0; 10];
            for (m, _, _) in kept(n, 1..7) {
                let tenth = |x: f64| ((x.rem_euclid(w) / w * 10.0) as usize).min(9);
                for i in 0..m.len() {
                    if m.exit[i] == DIED && m.t_exit[i] - m.t_birth[i] < 5.0 {
                        young[tenth(m.t_exit[i])] += 1.0;
                    }
                    if m.exit[i] == EMIGRATED {
                        moves[tenth(m.t_exit[i])] += 1.0;
                    }
                    if m.entry[i] == BORN {
                        births[tenth(m.t_birth[i])] += 1.0;
                    }
                }
            }
            for (name, counts) in [
                ("deaths under 5", young),
                ("births", births),
                ("emigrations", moves),
            ] {
                assert!(
                    counts.iter().sum::<f64>() > 1500.0,
                    "{name}: too few to test"
                );
                let zc = ends_against_middle(&counts);
                assert!(zc.abs() < 4.0, "n = {n}, {name}: {counts:?} (z = {zc:.2})");
            }
        }
    }

    /// Events by exact age and the rates times the time lived at each age: deaths,
    /// emigrations, immigrants (by the age at arrival) and births (by the mother's age), each in
    /// 16 five-year groups, to 80. Returns (events, expected) for each.
    type ByAge = [([f64; 16], [f64; 16]); 4];

    fn by_exact_age(runs: &[(Micro, Schedules, usize)]) -> ByAge {
        let mut out: ByAge = [([0.0; 16], [0.0; 16]); 4];
        for (m, sch, steps) in runs {
            let w = sch.n as f64;
            let wide = 5 / sch.n;
            let end = *steps as f64 * w;
            let g_count = sch.groups();
            let nu = sch.nu.as_ref().unwrap();
            let group = |age: f64| ((age / w) as usize).min(g_count - 1) / wide;
            for i in 0..m.len() {
                let s = m.sex[i] as usize;
                let born = m.t_birth[i];
                let (from, to) = (
                    m.t_entry[i],
                    if m.t_exit[i].is_nan() {
                        end
                    } else {
                        m.t_exit[i]
                    },
                );
                for g in 0..g_count {
                    let lo = (born + g as f64 * w).max(from);
                    let hi = if g + 1 < g_count {
                        (born + (g + 1) as f64 * w).min(to)
                    } else {
                        to
                    };
                    if hi > lo && g / wide < 16 {
                        let x = hi - lo;
                        out[0].1[g / wide] += x * sch.mx[s][g];
                        out[1].1[g / wide] += x * (-nu[s][g]).max(0.0);
                        out[2].1[g / wide] += x * nu[s][g].max(0.0);
                        if s == FEMALE {
                            out[3].1[g / wide] += x * sch.fx[g];
                        }
                    }
                }
                let at_exit = group(m.t_exit[i] - born);
                if m.exit[i] == DIED && at_exit < 16 {
                    out[0].0[at_exit] += 1.0;
                }
                if m.exit[i] == EMIGRATED && at_exit < 16 {
                    out[1].0[at_exit] += 1.0;
                }
                let at_entry = group(m.t_entry[i] - born);
                if m.entry[i] == IMMIGRATED && at_entry < 16 {
                    out[2].0[at_entry] += 1.0;
                }
                if m.entry[i] == BORN {
                    let mom = m.mother[i] as usize;
                    let g = group(born - m.t_birth[mom]);
                    if g < 16 {
                        out[3].0[g] += 1.0;
                    }
                }
            }
        }
        out
    }

    /// Deaths, emigrations, immigrants and births by exact age agree with the input rates times
    /// the time lived at each age (five-year groups; a z-score each, the worst under 4).
    #[test]
    fn rates_by_exact_age_are_the_inputs() {
        for n in [1usize, 5] {
            let ages = by_exact_age(&kept(n, 1..7));
            for (name, (got, want)) in ["deaths", "emigrations", "immigrants", "births"]
                .into_iter()
                .zip(ages)
            {
                let mut tested = 0;
                for g in 0..16 {
                    if want[g] > 20.0 {
                        let zg = (got[g] - want[g]) / want[g].sqrt();
                        assert!(zg.abs() < 4.0, "n = {n}, {name}, ages {}+: {zg:.2}", 5 * g);
                        tested += 1;
                    } else {
                        assert!(got[g] <= want[g] + 12.0, "n = {n}, {name}, ages {}+", 5 * g);
                    }
                }
                assert!(tested >= 6, "n = {n}, {name}: too few to test");
            }
        }
    }

    /// Births to women of 15 to 19 are those of the input rate at those ages. Until the run
    /// drew exact times (2026-12-09), they were 3 to 5% too many with 5-year steps: the dates
    /// placed births by exact age, but the run had decided their number by age group. Here about
    /// 37,600 are expected, so the standard error is about 0.5%, and an excess of 4% would give
    /// a z-score near 8.
    #[test]
    fn births_at_15_to_19_are_the_input_rate() {
        let n = 5;
        let sch = schedules(n, 0.0, 0.8);
        let k0 = initial_population(&sch, 20_000, InitialKind::Stable);
        let runs: Vec<(Micro, Schedules, usize)> = (0..12)
            .map(|seed| {
                let run = run_replicates(&sch, &k0, 8, 1, seed, &[0], 10_000_000).remove(0);
                (run.micro.unwrap(), sch.clone(), 8)
            })
            .collect();
        let (got, want) = by_exact_age(&runs)[3];
        assert!(want[3] > 30_000.0, "{}", want[3]);
        let zg = (got[3] - want[3]) / want[3].sqrt();
        assert!(
            zg.abs() < 4.0,
            "{} births for {} (z = {zg:.2})",
            got[3],
            want[3]
        );
    }

    /// With rates by step: every time falls in its step, and counting people by exact age at
    /// every step boundary gives back the run's counts exactly.
    #[test]
    fn counts_by_exact_age_are_the_runs_on_a_path() {
        for n in [1usize, 5] {
            let w = n as f64;
            let steps = 40 / n;
            for path in [changing(n, steps), sharp(n, steps, 6.0)] {
                let g_count = path[0].groups();
                let k0 = initial_population(&path[0], 3000, InitialKind::Stable);
                for seed in 1..3 {
                    let run = run_replicates_path(&path, &k0, 1, seed, &[0], 10_000_000).remove(0);
                    let m = run.micro.as_ref().unwrap();
                    in_their_steps(m, g_count, w);
                    for (k, counts) in run.counts.iter().enumerate() {
                        let at = k as f64 * w;
                        let mut c: BySex = [vec![0.0; g_count], vec![0.0; g_count]];
                        for i in 0..m.len() {
                            // there at the boundary: entered before it, and not yet gone
                            // (never gone, for those there at the end: their exit is NaN)
                            let entered = m.entry[i] == INITIAL || m.t_entry[i] < at;
                            let gone = m.t_exit[i] < at;
                            if entered && !gone {
                                let g = (((at - m.t_birth[i]) / w) as usize).min(g_count - 1);
                                c[m.sex[i] as usize][g] += 1.0;
                            }
                        }
                        assert_eq!(&c, counts, "n = {n}, time {k}");
                    }
                }
            }
        }
    }

    /// With rates by step: in each step, deaths and births by exact age agree with that step's
    /// rates times the time lived at each age in the step (a z-score for each step and five-year
    /// age group to 80; where fewer than 20 are expected, at most 20 more). The worst of each set
    /// of 50 to 340 z-scores is under 4.5: of the about 1,500 in the test, chance alone would
    /// pass that about once in 100 times (4 is passed about one time in ten; over 30 seeds the
    /// worst cells moved from set to set, and none deviated twice).
    #[test]
    fn rates_by_exact_age_and_step_are_the_inputs_on_a_path() {
        for n in [1usize, 5] {
            let steps = 40 / n;
            for (name, path) in [
                ("changing", changing(n, steps)),
                ("sharp", sharp(n, steps, 6.0)),
            ] {
                let w = n as f64;
                let wide = 5 / n;
                let last = path[0].groups() - 1;
                let end = steps as f64 * w;
                let group = |age: f64| ((age / w) as usize).min(last);
                // deaths, those expected, births, those expected: by step and age
                let mut sums: [Vec<[f64; 16]>; 4] = std::array::from_fn(|_| vec![[0.0; 16]; steps]);
                let k0 = initial_population(&path[0], 3000, InitialKind::Stable);
                for seed in 1..7 {
                    let run = run_replicates_path(&path, &k0, 1, seed, &[0], 10_000_000).remove(0);
                    let m = run.micro.unwrap();
                    let [deaths, want_deaths, births, want_births] = &mut sums;
                    for i in 0..m.len() {
                        let s = m.sex[i] as usize;
                        let born = m.t_birth[i];
                        let from = m.t_entry[i];
                        let to = if m.t_exit[i].is_nan() {
                            end
                        } else {
                            m.t_exit[i]
                        };
                        // the time lived in each step, in each age group
                        let mut k = ((from / w) as usize).min(steps - 1);
                        let mut x = from;
                        while x < to && k < steps {
                            let stop = ((k + 1) as f64 * w).min(to);
                            let mut g = group(x - born);
                            while x < stop {
                                let up = if g < last {
                                    (born + (g + 1) as f64 * w).clamp(x, stop)
                                } else {
                                    stop
                                };
                                if g / wide < 16 {
                                    want_deaths[k][g / wide] += (up - x) * path[k].mx[s][g];
                                    if s == FEMALE {
                                        want_births[k][g / wide] += (up - x) * path[k].fx[g];
                                    }
                                }
                                x = up;
                                g = (g + 1).min(last);
                            }
                            k += 1;
                        }
                        let g = group(m.t_exit[i] - born) / wide;
                        if m.exit[i] == DIED && g < 16 {
                            deaths[m.exit_int[i] as usize][g] += 1.0;
                        }
                        if m.entry[i] == BORN {
                            let g = group(born - m.t_birth[m.mother[i] as usize]) / wide;
                            if g < 16 {
                                births[m.birth[i] as usize][g] += 1.0;
                            }
                        }
                    }
                }
                let [deaths, want_deaths, births, want_births] = &sums;
                for (what, got, want) in [
                    ("deaths", deaths, want_deaths),
                    ("births", births, want_births),
                ] {
                    let (mut cells, mut worst) = (0, 0.0f64);
                    for k in 0..steps {
                        for g in 0..16 {
                            let (got, want) = (got[k][g], want[k][g]);
                            if want > 20.0 {
                                cells += 1;
                                worst = worst.max(((got - want) / want.sqrt()).abs());
                            } else {
                                assert!(got <= want + 20.0, "{name}, step {k}, ages {}+", 5 * g);
                            }
                        }
                    }
                    assert!(cells >= 30, "{name}, {what}: too few to test");
                    assert!(worst < 4.5, "n = {n}, {name}, {what}: z = {worst:.2}");
                }
            }
        }
    }
}
