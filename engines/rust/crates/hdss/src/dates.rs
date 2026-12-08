//! Exact event dates (`observation.event_times`).
//!
//! The stochastic CCPM decides who is born, dies, arrives and leaves in each n-year step, but not
//! when within the step. [`event_times`] draws those moments, consistently with the run. The
//! dates are those of a process in continuous time with the same rates (death rates and fertility
//! constant within an age group; births, arrivals and emigrations at any time in a step), given
//! everything the run recorded about the person (Sam, 2026-12-08):
//! - dates are first proposed without regard to what happened to the person: a birth before the
//!   start, or elsewhere, at any time in its step (someone of a cohort that starts in the open
//!   group: its lower bound plus an exponential with its death rate, capped at
//!   [`OPEN_EXTRA_CAP`] years); an
//!   adult's arrival and an emigration at any time in the step; a newborn immigrant's arrival
//!   between birth and the step's end; a birth here within the part of the step the mother was
//!   present, in proportion to her fertility at her exact age;
//! - write u for the time from a person's birth to the end of their birth step (their age above
//!   the lower bound of their age group at the start of every later step). A proposed birth is
//!   kept with probability proportional to the chance of the person's fate given u ([`Fate`]);
//! - a death in a later step falls before or after the person's age-group birthday with the
//!   chances the two death rates give, then at a time drawn from that group's death rate; a baby
//!   who dies in its birth step dies at birth plus a truncated exponential;
//! - a woman's dates (birth, arrival and exit together) are kept with probability proportional
//!   to the chance of her births: in each step after that of her birth in which she is present,
//!   b births have chance proportional to L^b exp(−L), L being the births expected in the time
//!   she is present in the step, at her exact ages.
//!
//! Each proposal is kept or refused at most `TRIES` times; the last is then kept as it is (at
//! the app's rates this does not happen: `the_proposals_do_not_run_out`).
//!
//! Three things the dates do not take into account, each small at the app's rates:
//! - a mother's dates are settled before her children's, from the number of her births in each
//!   step alone: what became of each child (one who died or left in its birth step was more
//!   likely born early in it) does not move her dates;
//! - an emigrant leaves at any time in the step, and need not have survived to that time: the
//!   weight of the fate ends at the start of the step of leaving;
//! - survival is counted from birth for everyone, also for the people present at the start and
//!   for immigrants, so within an age group their ages follow the life table.
//!
//! Until 2026-12-08 a date was drawn without regard to the person's fate or a woman's births, and
//! the side of the birthday was corrected by a calibrated weight. Deaths of young children and
//! births to the youngest and oldest mothers then crowded toward the two ends of each step.
//!
//! Counting people by exact age at every step boundary gives back the run's counts exactly.

use demog::stochastic::{ALIVE, BORN, DIED, IMMIGRATED, INITIAL, Micro};
use demog::{BySex, FEMALE};
use prng::Rng;

/// Years above the open group's lower bound, at most, for someone in it at the start.
pub const OPEN_EXTRA_CAP: f64 = 30.0;
/// Proposals at most, in each acceptance loop (the last is kept). At the app's highest fertility
/// no woman's dates needed more than 39 (`the_proposals_do_not_run_out`).
const TRIES: usize = 1000;

/// Exact times, in years since the start: birth, entry, and exit (NaN while still there at the
/// end).
#[derive(Clone, Debug, PartialEq)]
pub struct Times {
    /// Birth.
    pub birth: Vec<f64>,
    /// Entry: 0 for the initial population, birth for those born here, arrival for immigrants.
    pub entry: Vec<f64>,
    /// Death or departure; NaN for those present at the end.
    pub exit: Vec<f64>,
}

/// An exponential waiting time with rate `rate`, given that it is shorter than `length`
/// (uniform when the rate is 0).
fn trunc_exp(rng: &mut Rng, rate: f64, length: f64) -> f64 {
    let u = rng.uniform();
    if rate > 0.0 {
        (-(u * (-rate * length).exp_m1()).ln_1p() / rate).min(length)
    } else {
        u * length
    }
}

/// L^b exp(−L): the chance of b births when L are expected, but for a constant.
fn poisson_weight(b: i32, expected: f64) -> f64 {
    expected.powi(b) * (-expected).exp()
}

/// The largest value of L^b exp(−L) for L in [0, top].
fn poisson_top(b: i32, top: f64) -> f64 {
    poisson_weight(b, f64::from(b).min(top))
}

/// What the run says happened to a person, as the chance of it given u, the time from the
/// person's birth to the end of the birth step (a function of u, but for a constant).
#[derive(Clone, Copy, Debug, PartialEq)]
enum Fate {
    /// Started in the open group: the birth date does not depend on the fate.
    Open,
    /// Dies in the step of birth, with death rate `r`: 1 − exp(−r u).
    DiesAtOnce { r: f64 },
    /// Emigrates in the step of birth: u.
    LeavesAtOnce,
    /// There at the start of a later step (or at the end of the run) in an age group with death
    /// rate `r`: exp(−r u); times 1 − exp(−r (n − u) − r2 u) if the person `dies` in that step,
    /// `r2` being the next group's rate; times u for a newborn immigrant (born before arriving).
    Later {
        r: f64,
        r2: f64,
        dies: bool,
        newborn_immigrant: bool,
    },
}

impl Fate {
    /// The chance of dying in a step of `n` years, for someone there at its start aged u above
    /// their group's lower bound.
    fn death(r: f64, r2: f64, u: f64, n: f64) -> f64 {
        -(-r * (n - u) - r2 * u).exp_m1()
    }

    fn weight(self, u: f64, n: f64) -> f64 {
        match self {
            Fate::Open => 1.0,
            Fate::DiesAtOnce { r } => -(-r * u).exp_m1(),
            Fate::LeavesAtOnce => u,
            Fate::Later {
                r,
                r2,
                dies,
                newborn_immigrant,
            } => {
                let d = if dies { Fate::death(r, r2, u, n) } else { 1.0 };
                (-r * u).exp() * d * if newborn_immigrant { u } else { 1.0 }
            }
        }
    }

    /// A bound on [`Fate::weight`] for u in [a, c] (0 for [`Fate::Open`]: no choosing).
    fn top(self, a: f64, c: f64, n: f64) -> f64 {
        match self {
            Fate::Open => 0.0,
            Fate::DiesAtOnce { r } => -(-r * c).exp_m1(),
            Fate::LeavesAtOnce => c,
            Fate::Later {
                r,
                r2,
                dies,
                newborn_immigrant,
            } => {
                // the chance of dying is monotone in u, so largest at an end
                let d = if dies {
                    Fate::death(r, r2, a, n).max(Fate::death(r, r2, c, n))
                } else {
                    1.0
                };
                (-r * a).exp() * d * if newborn_immigrant { c } else { 1.0 }
            }
        }
    }
}

/// The largest value on [a, c] of a function with one peak there (a golden-section search).
fn peak(f: impl Fn(f64) -> f64, a: f64, c: f64) -> f64 {
    const R: f64 = 0.618_033_988_749_894_9;
    let (mut lo, mut hi) = (a, c);
    let (mut x1, mut x2) = (hi - R * (hi - lo), lo + R * (hi - lo));
    let (mut f1, mut f2) = (f(x1), f(x2));
    let mut best = f(a).max(f(c)).max(f1).max(f2);
    for _ in 0..40 {
        if f1 < f2 {
            (lo, x1, f1) = (x1, x2, f2);
            x2 = lo + R * (hi - lo);
            f2 = f(x2);
            best = best.max(f2);
        } else {
            (hi, x2, f2) = (x2, x1, f1);
            x1 = hi - R * (hi - lo);
            f1 = f(x1);
            best = best.max(f1);
        }
    }
    best
}

/// How a birth date is proposed, before the person's fate is taken into account.
#[derive(Clone, Copy, Debug)]
enum Proposal {
    /// Someone who started in the open group (lower bound `bound` years, death rate `rate`).
    Open { bound: f64, rate: f64 },
    /// At any time in the birth step, which ends at `end`.
    Anywhere { end: f64 },
    /// Born here to a mother present from `lo` to `hi`, whose age-group birthday is at `cross`:
    /// before or after it in proportion to `w1` and `w2` (her fertility times her time there).
    ToMother {
        lo: f64,
        hi: f64,
        cross: f64,
        w1: f64,
        w2: f64,
    },
}

impl Proposal {
    fn draw(self, rng: &mut Rng, n: f64) -> f64 {
        match self {
            Proposal::Open { bound, rate } => {
                let exp1 = -(1.0 - rng.uniform()).ln();
                -(bound + (exp1 / rate).min(OPEN_EXTRA_CAP))
            }
            Proposal::Anywhere { end } => end - rng.uniform() * n,
            Proposal::ToMother {
                lo,
                hi,
                cross,
                w1,
                w2,
            } => {
                if w1 + w2 <= 0.0 {
                    lo + rng.uniform() * (hi - lo)
                } else if rng.uniform() * (w1 + w2) < w1 {
                    lo + rng.uniform() * (cross - lo)
                } else {
                    cross + rng.uniform() * (hi - cross)
                }
            }
        }
    }
}

/// The run, its schedules and the dates so far.
struct Dater<'a> {
    micro: &'a Micro,
    n: f64,
    mx: &'a BySex,
    /// The last age group (the open one).
    last: usize,
    /// The steps of the run.
    steps: i64,
    /// Fertility by age group, the open group's repeated beyond it.
    fx: Vec<f64>,
    /// Its running sum: `cum[g]` is the sum of `fx[..g]`.
    cum: Vec<f64>,
    /// Each woman's births, as (step, count): woman i's are `kids[kids_at[i]..kids_at[i + 1]]`.
    kids: Vec<(i64, i32)>,
    kids_at: Vec<usize>,
    t: Times,
    /// People whose dates were kept unaccepted, when the proposals ran out.
    unsettled: usize,
    /// The most proposals of her dates any woman needed.
    most: usize,
}

impl Dater<'_> {
    /// Person i's age group at the start of step k.
    fn group(&self, i: usize, k: i64) -> usize {
        (k - 1 - i64::from(self.micro.birth[i])).clamp(0, self.last as i64) as usize
    }

    /// When in step k person i moves up an age group (never, in the open group).
    fn crossing(&self, i: usize, k: i64) -> f64 {
        let g = self.group(i, k);
        if g < self.last {
            self.t.birth[i] + (g + 1) as f64 * self.n
        } else {
            f64::INFINITY
        }
    }

    /// The births expected of woman i between `lo` and `hi`, in step k, at her exact ages: those
    /// before her age-group birthday, those after it, and the birthday (kept within lo to hi).
    fn expected_births(&self, i: usize, k: i64, lo: f64, hi: f64) -> (f64, f64, f64) {
        let g = self.group(i, k);
        let cross = self.crossing(i, k).max(lo).min(hi);
        (
            self.fx[g] * (cross - lo),
            self.fx[g + 1] * (hi - cross),
            cross,
        )
    }

    fn fate(&self, i: usize) -> Fate {
        let m = self.micro;
        let b = i64::from(m.birth[i]);
        if b < -(self.last as i64) {
            return Fate::Open;
        }
        let s = m.sex[i] as usize;
        let k = if m.exit[i] == ALIVE {
            self.steps
        } else {
            i64::from(m.exit_int[i])
        };
        if k == b {
            return if m.exit[i] == DIED {
                Fate::DiesAtOnce { r: self.mx[s][0] }
            } else {
                Fate::LeavesAtOnce
            };
        }
        let g = self.group(i, k);
        Fate::Later {
            r: self.mx[s][g],
            r2: self.mx[s][(g + 1).min(self.last)],
            dies: m.exit[i] == DIED && g < self.last,
            newborn_immigrant: m.entry[i] == IMMIGRATED && b == i64::from(m.entry_int[i]),
        }
    }

    /// When person i leaves, given their birth time.
    fn exit_draw(&self, rng: &mut Rng, i: usize) -> f64 {
        let m = self.micro;
        let n = self.n;
        let k = i64::from(m.exit_int[i]);
        let (start, end) = (k as f64 * n, (k + 1) as f64 * n);
        let s = m.sex[i] as usize;
        let born = self.t.birth[i];
        if k == i64::from(m.birth[i]) {
            // in the step of birth
            return if m.exit[i] == DIED {
                born + trunc_exp(rng, self.mx[s][0], end - born)
            } else {
                born + rng.uniform() * (end - born)
            };
        }
        if m.exit[i] != DIED {
            return start + rng.uniform() * n;
        }
        let g = self.group(i, k);
        let r1 = self.mx[s][g];
        if g == self.last {
            return start + trunc_exp(rng, r1, n);
        }
        let r2 = self.mx[s][g + 1];
        let tau = self.crossing(i, k) - start; // the birthday, from the step's start
        let h1 = -(-r1 * tau).exp_m1();
        let h2 = (-r1 * tau).exp() * -(-r2 * (n - tau)).exp_m1();
        if rng.uniform() * (h1 + h2) < h1 {
            start + trunc_exp(rng, r1, tau)
        } else {
            start + tau + trunc_exp(rng, r2, n - tau)
        }
    }

    /// Woman i's first and last whole steps in the area, and the difference of the two sums of
    /// fertility that give the births expected of her over them: (n − u) s1 + u s2.
    fn whole_steps(&self, i: usize) -> (i64, i64, f64) {
        let m = self.micro;
        let b = i64::from(m.birth[i]);
        let k1 = if m.entry[i] == INITIAL {
            0
        } else {
            i64::from(m.entry_int[i]) + 1
        };
        let k2 = if m.exit[i] == ALIVE {
            self.steps - 1
        } else {
            i64::from(m.exit_int[i]) - 1
        };
        if k2 < k1 {
            return (k1, k2, 0.0);
        }
        let (g1, g2) = ((k1 - 1 - b).max(0) as usize, (k2 - 1 - b).max(0) as usize);
        let s1 = self.cum[g2 + 1] - self.cum[g1];
        let s2 = self.cum[g2 + 2] - self.cum[g1 + 1];
        (k1, k2, s2 - s1)
    }

    /// The log of the chance of woman i's births in her whole steps, as it depends on u (but for
    /// a constant): −u (s2 − s1) + the sum over those steps of b ln((n − u) F_g + u F_g+1). It
    /// has one peak in u.
    fn whole_births(&self, i: usize, (k1, k2, ds): (i64, i64, f64), u: f64) -> f64 {
        let mut v = -u * ds;
        for &(k, count) in &self.kids[self.kids_at[i]..self.kids_at[i + 1]] {
            if k1 <= k && k <= k2 {
                let g = self.group(i, k);
                if self.fx[g].max(self.fx[g + 1]) > 0.0 {
                    v += f64::from(count) * ((self.n - u) * self.fx[g] + u * self.fx[g + 1]).ln();
                }
            }
        }
        v
    }

    /// Whether to keep woman i's proposed dates: with probability proportional to the chance of
    /// her births. Her whole steps together: their chance at her u over its largest value for a
    /// u between a and c (`whole_top`, its log). The steps she is present for a part of, her
    /// arrival's and her exit's: L^b exp(−L) over its largest possible value.
    fn births_ok(&self, rng: &mut Rng, i: usize, a: f64, c: f64, whole_top: f64) -> bool {
        let m = self.micro;
        let n = self.n;
        let (b, ei) = (i64::from(m.birth[i]), i64::from(m.entry_int[i]));
        let mine = &self.kids[self.kids_at[i]..self.kids_at[i + 1]];
        let mut keep = 1.0;
        let whole = self.whole_steps(i);
        if whole.1 >= whole.0 && whole_top.is_finite() {
            let u = (b + 1) as f64 * n - self.t.birth[i];
            keep *= (self.whole_births(i, whole, u) - whole_top).exp();
        }
        // the steps she is present for a part of: her arrival's, and her exit's
        let arrival = (m.entry[i] == IMMIGRATED && b != ei)
            .then(|| (ei, self.t.entry[i], (ei + 1) as f64 * n));
        let xi = i64::from(m.exit_int[i]);
        let exit = (m.exit[i] != ALIVE && xi > b).then(|| (xi, xi as f64 * n, self.t.exit[i]));
        for (k, lo, hi) in arrival.into_iter().chain(exit) {
            // the most births she can be expected to have in step k: (n − u) F_g + u F_g+1 at
            // the end of [a, c] where it is larger
            let g = self.group(i, k);
            let at = |u: f64| (n - u) * self.fx[g] + u * self.fx[g + 1];
            let top = at(a).max(at(c));
            if top > 0.0 {
                let count = mine.iter().find(|x| x.0 == k).map_or(0, |x| x.1);
                let (w1, w2, _) = self.expected_births(i, k, lo, hi);
                keep *= poisson_weight(count, w1 + w2) / poisson_top(count, top);
            }
        }
        rng.uniform() < keep
    }

    /// Person i's birth, entry and exit. `proposal` draws a birth time without regard to the
    /// person's fate, with u in [a, c].
    fn settle(&mut self, rng: &mut Rng, i: usize, proposal: Proposal, a: f64, c: f64) {
        let m = self.micro;
        let n = self.n;
        let (b, ei) = (i64::from(m.birth[i]), i64::from(m.entry_int[i]));
        let fate = self.fate(i);
        let end_b = (b + 1) as f64 * n;
        let top = fate.top(a, c, n);
        let woman = m.sex[i] as usize == FEMALE;
        // the largest chance of her births in her whole steps, for a u she can have
        let whole_top = if woman {
            let whole = self.whole_steps(i);
            peak(|u| self.whole_births(i, whole, u), a, c)
        } else {
            0.0
        };
        for attempt in 1..=TRIES {
            let mut born = proposal.draw(rng, n);
            let mut kept = false;
            for _ in 1..TRIES {
                if top <= 0.0 || rng.uniform() * top < fate.weight(end_b - born, n) {
                    kept = true;
                    break;
                }
                born = proposal.draw(rng, n);
            }
            self.t.birth[i] = born;
            self.t.entry[i] = if m.entry[i] == INITIAL {
                0.0
            } else if m.entry[i] == BORN {
                born
            } else if b == ei {
                // a newborn immigrant: arrives after birth
                born + rng.uniform() * ((ei + 1) as f64 * n - born)
            } else {
                (ei as f64 + rng.uniform()) * n
            };
            if m.exit[i] != ALIVE {
                self.t.exit[i] = self.exit_draw(rng, i);
            }
            let done = !woman || self.births_ok(rng, i, a, c, whole_top);
            if done || attempt == TRIES {
                self.most = self.most.max(attempt);
                // dates kept without being accepted: the proposals ran out
                self.unsettled += usize::from(!(kept && done));
                break;
            }
        }
    }
}

/// Each woman's births by step, as (step, count) runs: woman i's are
/// `kids[kids_at[i]..kids_at[i + 1]]`.
fn births_by_step(micro: &Micro) -> (Vec<(i64, i32)>, Vec<usize>) {
    let count = micro.len();
    let mut pairs: Vec<(usize, i64)> = (0..count)
        .filter(|&j| micro.entry[j] == BORN && micro.mother[j] >= 0)
        .map(|j| (micro.mother[j] as usize, i64::from(micro.birth[j])))
        .collect();
    pairs.sort_unstable();
    let mut kids: Vec<(i64, i32)> = Vec::new();
    let mut kids_at = vec![0usize; count + 1];
    let mut at = 0;
    for (i, first) in kids_at.iter_mut().enumerate().take(count) {
        *first = kids.len();
        while at < pairs.len() && pairs[at].0 == i {
            let step = pairs[at].1;
            let mut c = 0;
            while at < pairs.len() && pairs[at] == (i, step) {
                c += 1;
                at += 1;
            }
            kids.push((step, c));
        }
    }
    kids_at[count] = kids.len();
    (kids, kids_at)
}

/// Exact times for the people of one run (`micro`) of `steps` steps, with schedules of width `n`
/// years: death rates `mx` and fertility `fx`. (`steps` is raised to the last step `micro`
/// names, if it is smaller.)
pub fn event_times(
    micro: &Micro,
    n: f64,
    mx: &BySex,
    fx: &[f64],
    steps: usize,
    rng: &mut Rng,
) -> Times {
    event_times_counted(micro, n, mx, fx, steps, rng).0
}

/// The times, how many people's dates were kept unaccepted when the proposals ran out, and the
/// most proposals of her dates any woman needed.
fn event_times_counted(
    micro: &Micro,
    n: f64,
    mx: &BySex,
    fx: &[f64],
    steps: usize,
    rng: &mut Rng,
) -> (Times, usize, usize) {
    let count = micro.len();
    let g_count = fx.len();
    let last = g_count - 1;
    let named = (0..count)
        .map(|i| {
            i64::from(micro.birth[i])
                .max(i64::from(micro.entry_int[i]))
                .max(i64::from(micro.exit_int[i]))
                + 1
        })
        .max()
        .unwrap_or(0);
    let steps = (steps as i64).max(named);
    let mut fx_long = fx.to_vec();
    fx_long.resize(g_count + steps as usize + 2, fx[last]);
    let mut cum = vec![0.0; fx_long.len() + 1];
    for (g, f) in fx_long.iter().enumerate() {
        cum[g + 1] = cum[g] + f;
    }
    let (kids, kids_at) = births_by_step(micro);
    let mut d = Dater {
        micro,
        n,
        mx,
        last,
        steps,
        fx: fx_long,
        cum,
        kids,
        kids_at,
        t: Times {
            birth: vec![f64::NAN; count],
            entry: vec![f64::NAN; count],
            exit: vec![f64::NAN; count],
        },
        unsettled: 0,
        most: 0,
    };

    // everyone not born here: the initial population and immigrants
    for i in 0..count {
        if micro.entry[i] == BORN {
            continue;
        }
        let b = i64::from(micro.birth[i]);
        let proposal = if b < -(last as i64) {
            // a cohort that started in the open group
            Proposal::Open {
                bound: last as f64 * n,
                rate: mx[micro.sex[i] as usize][last],
            }
        } else {
            Proposal::Anywhere {
                end: (b + 1) as f64 * n,
            }
        };
        d.settle(rng, i, proposal, 0.0, n);
    }

    // babies born here, step by step: a mother's own times are always set first
    let mut babies: Vec<usize> = (0..count).filter(|&i| micro.entry[i] == BORN).collect();
    babies.sort_by_key(|&i| micro.birth[i]);
    for i in babies {
        let k = i64::from(micro.birth[i]);
        let end = (k + 1) as f64 * n;
        let (mut lo, mut hi) = (k as f64 * n, end);
        let (mut w1, mut w2, mut cross) = (0.0, 0.0, lo);
        let mom = micro.mother[i];
        if mom >= 0 {
            let mom = mom as usize;
            lo = lo.max(d.t.entry[mom]);
            if d.t.exit[mom].is_finite() && d.t.exit[mom] < end {
                hi = d.t.exit[mom];
            }
            // before or after the mother's age-group birthday, in proportion to her fertility
            // times her time on each side
            (w1, w2, cross) = d.expected_births(mom, k, lo, hi);
            // only where her fertility is not zero
            if w1 + w2 > 0.0 && w1 == 0.0 {
                lo = cross;
            } else if w1 + w2 > 0.0 && w2 == 0.0 {
                hi = cross;
            }
        }
        let proposal = Proposal::ToMother {
            lo,
            hi,
            cross,
            w1,
            w2,
        };
        d.settle(rng, i, proposal, end - hi, end - lo);
    }
    (d.t, d.unsettled, d.most)
}

#[cfg(test)]
mod tests {
    use super::*;
    use demog::ccpm::{InitialKind, Schedules, initial_population};
    use demog::stochastic::{EMIGRATED, run_replicates};
    use demog::{migration, svd};

    #[test]
    fn truncated_exponential_stays_inside() {
        let mut rng = Rng::new(1);
        for _ in 0..10_000 {
            let v = trunc_exp(&mut rng, 0.7, 2.5);
            assert!((0.0..=2.5).contains(&v));
        }
    }

    #[test]
    fn the_bounds_hold() {
        let n = 5.0;
        let fates = [
            Fate::DiesAtOnce { r: 0.04 },
            Fate::LeavesAtOnce,
            Fate::Later {
                r: 0.03,
                r2: 0.002,
                dies: true,
                newborn_immigrant: false,
            },
            Fate::Later {
                r: 0.01,
                r2: 0.3,
                dies: true,
                newborn_immigrant: true,
            },
            Fate::Later {
                r: 0.2,
                r2: 0.3,
                dies: false,
                newborn_immigrant: false,
            },
        ];
        for fate in fates {
            for (a, c) in [(0.0, n), (1.2, 3.4), (4.0, n)] {
                let top = fate.top(a, c, n);
                for j in 0..=100 {
                    let u = a + (c - a) * f64::from(j) / 100.0;
                    assert!(fate.weight(u, n) <= top * (1.0 + 1e-12), "{fate:?} {u}");
                }
            }
        }
        for b in 0..5 {
            for top in [0.3, 1.0, 2.5, 7.0] {
                let most = poisson_top(b, top);
                for j in 0..=100 {
                    let x = top * f64::from(j) / 100.0;
                    assert!(
                        poisson_weight(b, x) <= most * (1.0 + 1e-12),
                        "{b} {top} {x}"
                    );
                }
            }
        }
    }

    fn schedules(n: usize, level: f64, women: f64) -> Schedules {
        Schedules {
            n,
            nu: Some(migration::schedule(level, 23.0, 0.3, women, n)),
            mx: svd::mx_groups([0.0, 0.0, 0.0], n),
            fx: svd::fx_groups(3.5, 0.0, 0.0, n),
            srb: 1.05,
        }
    }

    /// Runs with people leaving and arriving, dated: (run, schedules, times, steps).
    fn dated(n: usize, seeds: std::ops::Range<u64>) -> Vec<(Micro, Schedules, Times, usize)> {
        let steps = 40 / n;
        let mut out = Vec::new();
        for seed in seeds {
            // net emigration, then net immigration of men and emigration of women
            for (level, women) in [(-10.0, 0.8), (8.0, -0.8)] {
                let sch = schedules(n, level, women);
                let k0 = initial_population(&sch, 3000, InitialKind::Stable);
                let run = run_replicates(&sch, &k0, steps, 1, seed, &[0], 1_000_000).remove(0);
                let micro = run.micro.unwrap();
                let mut rng = Rng::new(seed + 100);
                let t = event_times(&micro, n as f64, &sch.mx, &sch.fx, steps, &mut rng);
                out.push((micro, sch, t, steps));
            }
        }
        out
    }

    /// Every date falls in the step the run gives it, in order, and births fall while the mother
    /// is present: so counts by exact age at step boundaries are the run's.
    #[test]
    fn dates_fall_in_their_steps() {
        for n in [1usize, 5] {
            for (m, sch, t, _) in dated(n, 1..3) {
                let w = n as f64;
                let g_count = sch.fx.len() as i64;
                let within = |x: f64, k: i64| x >= k as f64 * w && x <= (k + 1) as f64 * w;
                for i in 0..m.len() {
                    let b = i64::from(m.birth[i]);
                    if b <= -g_count {
                        assert!(t.birth[i] <= -((g_count - 1) as f64) * w);
                    } else {
                        assert!(within(t.birth[i], b), "birth {i}");
                    }
                    match m.entry[i] {
                        INITIAL => assert_eq!(t.entry[i], 0.0),
                        BORN => {
                            assert_eq!(t.entry[i], t.birth[i]);
                            let mom = m.mother[i] as usize;
                            assert!(t.birth[i] >= t.entry[mom]);
                            assert!(t.exit[mom].is_nan() || t.birth[i] <= t.exit[mom]);
                        }
                        _ => {
                            assert!(within(t.entry[i], i64::from(m.entry_int[i])));
                            assert!(t.entry[i] >= t.birth[i]);
                        }
                    }
                    if m.exit[i] == ALIVE {
                        assert!(t.exit[i].is_nan());
                    } else {
                        assert!(within(t.exit[i], i64::from(m.exit_int[i])), "exit {i}");
                        assert!(t.exit[i] >= t.entry[i]);
                    }
                }
            }
        }
    }

    /// At the highest fertility the app offers (a TFR of 8), with and without migrants, every
    /// person's dates are accepted long before the proposals run out: in these twelve runs of
    /// 51,000 to 65,000 people, no woman needs more than 39. (With each step's births bounded
    /// on its own over a whole step, a woman with births in several steps, or one born to a
    /// very young mother, could use all 1,000.)
    #[test]
    fn the_proposals_do_not_run_out() {
        for n in [1usize, 5] {
            for (level, seed) in [(0.0, 3), (8.0, 3), (0.0, 4), (8.0, 5), (-10.0, 6), (0.0, 7)] {
                let mut sch = schedules(n, level, -0.8);
                sch.fx = svd::fx_groups(8.0, 0.0, 0.0, n);
                let k0 = initial_population(&sch, 8000, InitialKind::Stable);
                let steps = 40 / n;
                let run = run_replicates(&sch, &k0, steps, 1, seed, &[0], 1_000_000).remove(0);
                let micro = run.micro.unwrap();
                assert!(micro.len() > 40_000);
                let mut rng = Rng::new(7);
                let (_, unsettled, most) =
                    event_times_counted(&micro, n as f64, &sch.mx, &sch.fx, steps, &mut rng);
                assert_eq!(unsettled, 0, "n = {n}, migration {level}");
                assert!(
                    most < TRIES / 5,
                    "n = {n}, migration {level}: {most} proposals"
                );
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
    /// step. Before 2026-12-08 the first two did: with 5-year steps this z-score was 17.6 for
    /// deaths under 5 and 12.4 for births, in the app's test of the same kind
    /// (`test_events_do_not_crowd_toward_the_ends_of_a_step`).
    #[test]
    fn events_do_not_crowd_toward_the_ends_of_the_step() {
        for n in [1usize, 5] {
            let w = n as f64;
            let mut young = [0.0; 10];
            let mut births = [0.0; 10];
            let mut moves = [0.0; 10];
            for (m, _, t, _) in dated(n, 1..7) {
                let tenth = |x: f64| ((x.rem_euclid(w) / w * 10.0) as usize).min(9);
                for i in 0..m.len() {
                    if m.exit[i] == DIED && t.exit[i] - t.birth[i] < 5.0 {
                        young[tenth(t.exit[i])] += 1.0;
                    }
                    if m.exit[i] == EMIGRATED {
                        moves[tenth(t.exit[i])] += 1.0;
                    }
                    if m.entry[i] == BORN {
                        births[tenth(t.birth[i])] += 1.0;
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
                let z = ends_against_middle(&counts);
                assert!(z.abs() < 4.0, "n = {n}, {name}: {counts:?} (z = {z:.2})");
            }
        }
    }

    /// Deaths and births by exact age agree with the input rates times the time lived at each
    /// age (five-year groups; a z-score each, the worst under 4).
    #[test]
    fn rates_by_exact_age_are_the_inputs() {
        for n in [1usize, 5] {
            let w = n as f64;
            let wide = 5 / n; // age groups in five years
            let mut deaths = vec![0.0; 16];
            let mut expected_deaths = vec![0.0; 16];
            let mut births = vec![0.0; 16];
            let mut expected_births = vec![0.0; 16];
            for (m, sch, t, steps) in dated(n, 1..7) {
                let end = steps as f64 * w;
                let g_count = sch.fx.len();
                for i in 0..m.len() {
                    let s = m.sex[i] as usize;
                    let (from, to) = (t.entry[i], if t.exit[i].is_nan() { end } else { t.exit[i] });
                    // time lived in each age group
                    for g in 0..g_count {
                        let lo = (t.birth[i] + g as f64 * w).max(from);
                        let hi = if g + 1 < g_count {
                            (t.birth[i] + (g + 1) as f64 * w).min(to)
                        } else {
                            to
                        };
                        if hi > lo && g / wide < 16 {
                            expected_deaths[g / wide] += (hi - lo) * sch.mx[s][g];
                            if s == FEMALE {
                                expected_births[g / wide] += (hi - lo) * sch.fx[g];
                            }
                        }
                    }
                    let group = |age: f64| ((age / w) as usize).min(g_count - 1) / wide;
                    if m.exit[i] == DIED && group(t.exit[i] - t.birth[i]) < 16 {
                        deaths[group(t.exit[i] - t.birth[i])] += 1.0;
                    }
                    if m.entry[i] == BORN {
                        let mom = m.mother[i] as usize;
                        births[group(t.birth[i] - t.birth[mom])] += 1.0;
                    }
                }
            }
            for (name, got, want) in [
                ("deaths", &deaths, &expected_deaths),
                ("births", &births, &expected_births),
            ] {
                for g in 0..16 {
                    if want[g] > 20.0 {
                        let z = (got[g] - want[g]) / want[g].sqrt();
                        assert!(z.abs() < 4.0, "n = {n}, {name}, ages {}+: {z:.2}", 5 * g);
                    } else {
                        assert!(got[g] <= want[g] + 12.0, "n = {n}, {name}, ages {}+", 5 * g);
                    }
                }
            }
        }
    }
}
