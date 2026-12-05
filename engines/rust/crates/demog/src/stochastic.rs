//! The stochastic twin of the CCPM: an individual-level two-sex stochastic Leslie model.
//!
//! Every person has an id, sex, birth interval and mother, and how and when they entered and left
//! (the step, not the date; the app's observation adds exact dates). Over each step (t, t+n),
//! each person alive at t in age group g, independently:
//! - survives to t+n with probability S[sex, g] (the CCPM's survival ratios);
//! - if they survive, with migration factor m = m[sex, g]: below 1, stays with probability m,
//!   otherwise emigrates; above 1, stays and brings Poisson(m − 1) immigrants of the same sex
//!   and birth interval;
//! - if a woman: Poisson((n/2) F[g]) births at age g, plus Poisson((n/2) F[g+1]) births at age
//!   g+1 if she is still present at t+n (each immigrant woman also has these).
//!
//! Each birth is a girl with probability 1 / (1 + srb), is alive at t+n with probability b[sex],
//! and then migrates with factor m0[sex] in the same way.
//!
//! The process is a linear multitype branching process whose mean matrix is the CCPM's
//! projection matrix, so expected counts and flows equal the deterministic CCPM exactly.
//!
//! Port of `apps/teaching/app/stochastic.py`: the same model and records, its own random numbers
//! ([`prng`]), so runs differ draw by draw from the Python's and are checked statistically.

use prng::{Rng, poisson};

use crate::ccpm::{Components, Schedules, components};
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

/// Person records, one column per field; a person's id is their index.
#[derive(Clone, Debug, Default, PartialEq)]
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
}

impl Micro {
    fn add(&mut self, sex: u8, birth: i32, mother: i64, entry: u8, entry_int: i32) -> usize {
        self.sex.push(sex);
        self.birth.push(birth);
        self.mother.push(mother);
        self.entry.push(entry);
        self.entry_int.push(entry_int);
        self.exit.push(ALIVE);
        self.exit_int.push(-1);
        self.sex.len() - 1
    }

    fn leave(&mut self, id: usize, how: u8, step: i32) {
        self.exit[id] = how;
        self.exit_int[id] = step;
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

/// One run. Counts and flows after a run stops early (see [`simulate`]) are NaN.
#[derive(Clone, Debug, PartialEq)]
pub struct Run {
    /// Counts by sex and age group at times 0, n, …, steps·n.
    pub counts: Vec<BySex>,
    /// Births by sex, per step.
    pub births: Vec<[f64; 2]>,
    /// Births by the mother's age group, per step.
    pub births_age: Vec<Vec<f64>>,
    /// Deaths by sex (newborns who die in the step included), per step.
    pub deaths: Vec<[f64; 2]>,
    /// Immigrants by sex, per step.
    pub immigrants: Vec<[f64; 2]>,
    /// Emigrants by sex, per step.
    pub emigrants: Vec<[f64; 2]>,
    /// Person records, when asked for.
    pub micro: Option<Micro>,
    /// Whether the run stopped early because more than `max_alive` people were present.
    pub truncated: bool,
}

/// A person present at the start of a step.
#[derive(Clone, Copy, Debug)]
struct Person {
    id: usize,
    sex: u8,
    birth: i32,
}

/// Records, or only ids when none are kept.
struct Book {
    micro: Option<Micro>,
    next_id: usize,
}

impl Book {
    fn add(&mut self, sex: u8, birth: i32, mother: i64, entry: u8, step: i32) -> usize {
        match &mut self.micro {
            Some(m) => m.add(sex, birth, mother, entry, step),
            None => {
                self.next_id += 1;
                self.next_id - 1
            }
        }
    }

    fn leave(&mut self, id: usize, how: u8, step: i32) {
        if let Some(m) = &mut self.micro {
            m.leave(id, how, step);
        }
    }
}

/// Migration of one person with factor `factor`: whether they stay, and how many immigrants they
/// bring.
fn migrate(rng: &mut Rng, factor: f64) -> (bool, u64) {
    if factor < 1.0 {
        (rng.uniform() < factor, 0)
    } else if factor > 1.0 {
        (true, poisson(rng, factor - 1.0))
    } else {
        (true, 0)
    }
}

/// One run from integer counts `k0` for `steps` steps. It stops early, after the step in which
/// more than `max_alive` people are present. With `keep_micro`, it keeps every person's record.
pub fn simulate(
    sch: &Schedules,
    k0: &[Vec<u64>; 2],
    steps: usize,
    rng: &mut Rng,
    max_alive: usize,
    keep_micro: bool,
) -> Run {
    let c = components(sch, true);
    simulate_with(sch, &c, k0, steps, rng, max_alive, keep_micro)
}

fn simulate_with(
    sch: &Schedules,
    c: &Components,
    k0: &[Vec<u64>; 2],
    steps: usize,
    rng: &mut Rng,
    max_alive: usize,
    keep_micro: bool,
) -> Run {
    let g_count = sch.groups();
    let last = g_count as i64 - 1;
    let half = 0.5 * sch.n as f64;
    let group = |birth: i32, at: i64| -> usize { (at - birth as i64).min(last) as usize };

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
    let mut alive: Vec<Person> = Vec::new();
    for s in [FEMALE, MALE] {
        for (g, &count) in k0[s].iter().enumerate() {
            let birth = -1 - g as i32;
            for _ in 0..count {
                let id = book.add(s as u8, birth, -1, INITIAL, -1);
                alive.push(Person {
                    id,
                    sex: s as u8,
                    birth,
                });
            }
        }
    }

    // reused between steps
    let mut stays: Vec<bool> = Vec::new();
    let mut hosts: Vec<usize> = Vec::new();
    for k in 0..steps {
        let step = k as i32;
        let mut births = [0.0; 2];
        let mut births_age = vec![0.0; g_count];
        let mut deaths = [0.0; 2];
        let mut immigrants = [0.0; 2];
        let mut emigrants = [0.0; 2];

        // survival and migration of those present at t
        stays.clear();
        hosts.clear();
        for (i, p) in alive.iter().enumerate() {
            let s = p.sex as usize;
            let g = group(p.birth, k as i64 - 1);
            let survives = rng.uniform() < c.s[s][g];
            let (stay, extra) = if survives {
                migrate(rng, c.m[s][g])
            } else {
                (false, 0)
            };
            if !survives {
                deaths[s] += 1.0;
                book.leave(p.id, DIED, step);
            } else if !stay {
                emigrants[s] += 1.0;
                book.leave(p.id, EMIGRATED, step);
            }
            stays.push(stay);
            for _ in 0..extra {
                hosts.push(i);
            }
        }
        // adult immigrants: the sex and birth interval of whoever "brought" them
        let mut arrivals: Vec<Person> = Vec::with_capacity(hosts.len());
        for &h in &hosts {
            let p = alive[h];
            let id = book.add(p.sex, p.birth, -1, IMMIGRATED, step);
            immigrants[p.sex as usize] += 1.0;
            arrivals.push(Person { id, ..p });
        }

        // births: at age g by women present at t; at age g+1 by those present at t+n
        let mut mothers: Vec<usize> = Vec::new();
        for (i, p) in alive.iter().enumerate() {
            if p.sex as usize != FEMALE {
                continue;
            }
            let g = group(p.birth, k as i64 - 1);
            let gn = (g + 1).min(g_count - 1);
            let at_start = poisson(rng, half * sch.fx[g]);
            let at_end = if stays[i] {
                poisson(rng, half * sch.fx[gn])
            } else {
                0
            };
            births_age[g] += at_start as f64;
            births_age[gn] += at_end as f64;
            mothers.extend(std::iter::repeat_n(p.id, (at_start + at_end) as usize));
        }
        for p in &arrivals {
            if p.sex as usize != FEMALE {
                continue;
            }
            let gn = (group(p.birth, k as i64 - 1) + 1).min(g_count - 1);
            let b = poisson(rng, half * sch.fx[gn]);
            births_age[gn] += b as f64;
            mothers.extend(std::iter::repeat_n(p.id, b as usize));
        }

        // each birth: sex, survival to t+n, migration
        let mut newborns: Vec<Person> = Vec::new();
        let mut baby_hosts: Vec<Person> = Vec::new();
        for &mother in &mothers {
            let s = if rng.uniform() >= c.p[FEMALE] {
                MALE
            } else {
                FEMALE
            };
            births[s] += 1.0;
            let survives = rng.uniform() < c.b[s];
            let (stay, extra) = if survives {
                migrate(rng, c.m0[s])
            } else {
                (false, 0)
            };
            let id = book.add(s as u8, step, mother as i64, BORN, step);
            let baby = Person {
                id,
                sex: s as u8,
                birth: step,
            };
            if !survives {
                deaths[s] += 1.0;
                book.leave(id, DIED, step);
            } else if !stay {
                emigrants[s] += 1.0;
                book.leave(id, EMIGRATED, step);
            } else {
                newborns.push(baby);
            }
            for _ in 0..extra {
                baby_hosts.push(baby);
            }
        }
        let mut baby_arrivals: Vec<Person> = Vec::with_capacity(baby_hosts.len());
        for b in &baby_hosts {
            let id = book.add(b.sex, step, -1, IMMIGRATED, step);
            immigrants[b.sex as usize] += 1.0;
            baby_arrivals.push(Person { id, ..*b });
        }

        // those present at t+n
        let mut next: Vec<Person> = alive
            .iter()
            .zip(&stays)
            .filter(|(_, stay)| **stay)
            .map(|(p, _)| *p)
            .collect();
        next.extend(arrivals);
        next.extend(newborns);
        next.extend(baby_arrivals);
        alive = next;

        let mut counts: BySex = [vec![0.0; g_count], vec![0.0; g_count]];
        for p in &alive {
            counts[p.sex as usize][group(p.birth, k as i64)] += 1.0;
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
    let c = components(sch, true);
    let seeds = prng::stream_seeds(seed, reps);
    let one = |i: usize| {
        let mut rng = Rng::new(seeds[i]);
        simulate_with(sch, &c, k0, steps, &mut rng, max_alive, keep.contains(&i))
    };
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
    use crate::svd;

    fn schedules(n: usize, level: f64) -> Schedules {
        let mx = svd::mx_groups([0.0, 0.0, 0.0], n);
        Schedules {
            n,
            nu: Some(crate::migration::schedule(level, 23.0, 0.3, 0.8, n)),
            mx,
            fx: svd::fx_groups(3.5, 0.0, 0.0, n),
            srb: 1.05,
        }
    }

    /// Records reproduce the counts at every time, and the flows.
    #[test]
    fn records_reproduce_counts_and_flows() {
        for level in [-12.0, 0.0, 10.0] {
            let sch = schedules(5, level);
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

    /// The mean of many runs is the CCPM (z-scores of the total at each time).
    #[test]
    fn mean_is_the_ccpm() {
        for (n, level) in [(5, 0.0), (5, -12.0), (1, 10.0)] {
            let sch = schedules(n, level);
            let k0 = initial_population(&sch, 1500, InitialKind::Rectangular);
            let steps = 30 / n;
            let k0f: BySex = [FEMALE, MALE].map(|s| k0[s].iter().map(|&v| v as f64).collect());
            let det = project(&sch, &k0f, steps);
            let reps = 300;
            let runs = run_replicates(&sch, &k0, steps, reps, 2024, &[], 1_000_000);
            for t in 1..=steps {
                let tot: Vec<f64> = runs
                    .iter()
                    .map(|r| r.counts[t].iter().flatten().sum())
                    .collect();
                let mean = tot.iter().sum::<f64>() / reps as f64;
                let var = tot.iter().map(|x| (x - mean).powi(2)).sum::<f64>() / (reps - 1) as f64;
                let want: f64 = det.k[t].iter().flatten().sum();
                let z = (mean - want) / (var / reps as f64).sqrt();
                assert!(z.abs() < 4.0, "n {n}, level {level}, t {t}: z {z}");
            }
        }
    }

    #[test]
    fn threads_do_not_change_results() {
        let sch = schedules(5, 4.0);
        let k0 = initial_population(&sch, 400, InitialKind::Stable);
        let one = run_replicates_on(&sch, &k0, 8, 7, 5, &[2], 1_000_000, 1);
        let many = run_replicates_on(&sch, &k0, 8, 7, 5, &[2], 1_000_000, 3);
        assert_eq!(one, many);
    }

    #[test]
    fn same_seed_same_runs_and_truncation() {
        let sch = schedules(5, 0.0);
        let k0 = initial_population(&sch, 300, InitialKind::Stable);
        let a = run_replicates(&sch, &k0, 5, 3, 99, &[], 1_000_000);
        let b = run_replicates(&sch, &k0, 5, 3, 99, &[], 1_000_000);
        assert_eq!(a, b);
        assert_ne!(a[0].counts, a[1].counts);
        let cut = run_replicates(&sch, &k0, 20, 1, 99, &[], 320);
        assert!(cut[0].truncated);
        assert!(cut[0].counts[20][0][0].is_nan() && cut[0].births[19][0].is_nan());
    }
}
