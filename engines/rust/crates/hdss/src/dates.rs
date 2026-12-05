//! Exact event dates (`observation.event_times`).
//!
//! The stochastic CCPM decides who is born, dies, arrives and leaves in each n-year step, but not
//! when within the step. [`event_times`] draws those moments, consistently with the run:
//! - someone present at the start in age group g has an exact age spread within the group as in
//!   a life table (the open group: its lower bound plus an exponential with its death rate,
//!   capped at [`OPEN_EXTRA_CAP`] years);
//! - a death falls before or after the person's next age-group birthday in the step, then at a
//!   time drawn from that group's death rate;
//! - an emigration, or an adult's arrival, falls uniformly within the step;
//! - a birth falls within the part of the step the mother was present, before or after her next
//!   age-group birthday;
//! - the side of the birthday is chosen with weights calibrated ([`calibrate`]) so that rates by
//!   exact age reproduce the input rates on average;
//! - a baby who dies in its birth step dies at birth plus a truncated exponential with the
//!   youngest group's hazard; a baby who emigrates leaves between birth and the step's end;
//! - a newborn immigrant is born in the step and arrives between birth and the step's end.
//!
//! Counting people by exact age at every step boundary gives back the run's counts exactly.

use demog::BySex;
use demog::stochastic::{ALIVE, BORN, DIED, IMMIGRATED, INITIAL, Micro};
use prng::Rng;

/// Years above the open group's lower bound, at most, for someone in it at the start.
pub const OPEN_EXTRA_CAP: f64 = 30.0;
/// Points of the grid of exact ages within a group used by [`calibrate`].
const GRID: usize = 64;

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

fn uniform(rng: &mut Rng, lo: f64, hi: f64) -> f64 {
    lo + rng.uniform() * (hi - lo)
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

/// The weight κ with mean(h1 / (h1 + κ h2)) = mean(h1) / mean(h1 + h2) over a grid of exact ages
/// within an age group (bisection on ln κ in [−40, 40]); ∞ when h1 is 0 throughout, 0 when h2
/// is.
///
/// The step model gives every member of an age group the same chance of an event, so the events
/// of people near the top of the group would otherwise land too often in the next group up.
/// Shifting each event's side of the birthday by κ keeps the number of events in each age group
/// right on average, while each person's timing stays smooth.
pub fn calibrate(h1: &[f64], h2: &[f64]) -> f64 {
    let len = h1.len() as f64;
    let m1 = h1.iter().sum::<f64>() / len;
    let m2 = h2.iter().sum::<f64>() / len;
    if m1 <= 0.0 {
        return f64::INFINITY;
    }
    if m2 <= 0.0 {
        return 0.0;
    }
    let target = m1 / (m1 + m2);
    let (mut lo, mut hi) = (-40.0f64, 40.0f64);
    for _ in 0..60 {
        let mid = 0.5 * (lo + hi);
        let k = mid.exp();
        let f = h1
            .iter()
            .zip(h2)
            .map(|(a, b)| {
                let den = a + k * b;
                if den > 0.0 { a / den } else { 0.0 }
            })
            .sum::<f64>()
            / len;
        if f > target {
            lo = mid;
        } else {
            hi = mid;
        }
    }
    (0.5 * (lo + hi)).exp()
}

/// Whether an event falls before the birthday: probability h1 / (h1 + κ h2).
fn first_side(rng: &mut Rng, h1: f64, h2: f64, kappa: f64) -> bool {
    let p = if kappa.is_infinite() {
        if h2 > 0.0 { 0.0 } else { 1.0 }
    } else {
        let k2 = kappa * h2;
        if h1 + k2 > 0.0 { h1 / (h1 + k2) } else { 0.5 }
    };
    rng.uniform() < p
}

/// The calibration weights: for deaths by sex and age group, and for births by the mother's age
/// group.
struct Weights {
    death: [Vec<f64>; 2],
    birth: Vec<f64>,
}

fn weights(n: f64, mx: &BySex, fx: &[f64]) -> Weights {
    let g_count = fx.len();
    let grid: Vec<f64> = (0..GRID).map(|j| (j as f64 + 0.5) / GRID as f64).collect();
    let tau: Vec<f64> = grid.iter().map(|x| x * n).collect();
    let death = [0, 1].map(|s| {
        (0..g_count)
            .map(|g| {
                let (r, r_next) = (mx[s][g], mx[s][(g + 1).min(g_count - 1)]);
                let h1: Vec<f64> = tau.iter().map(|t| 1.0 - (-r * t).exp()).collect();
                let h2: Vec<f64> = tau
                    .iter()
                    .map(|t| (-r * t).exp() * (1.0 - (-r_next * (n - t)).exp()))
                    .collect();
                calibrate(&h1, &h2)
            })
            .collect()
    });
    let birth = (0..g_count)
        .map(|g| {
            let f_next = if g + 1 < g_count { fx[g + 1] } else { 0.0 };
            let h1: Vec<f64> = grid.iter().map(|x| fx[g] * x).collect();
            let h2: Vec<f64> = grid.iter().map(|x| f_next * (1.0 - x)).collect();
            calibrate(&h1, &h2)
        })
        .collect();
    Weights { death, birth }
}

/// Exact times for the people of one run (`micro`), with schedules of width `n` years: death
/// rates `mx` and fertility `fx`.
pub fn event_times(micro: &Micro, n: f64, mx: &BySex, fx: &[f64], rng: &mut Rng) -> Times {
    let count = micro.len();
    let g_count = fx.len();
    let last = g_count as i64 - 1;
    let w = weights(n, mx, fx);
    let mut t = Times {
        birth: vec![f64::NAN; count],
        entry: vec![f64::NAN; count],
        exit: vec![f64::NAN; count],
    };

    // when someone leaves, given their birth time (set before)
    let exit_time = |rng: &mut Rng, i: usize, birth_t: f64| -> f64 {
        let k = micro.exit_int[i] as i64;
        let b = micro.birth[i] as i64;
        let end = (k + 1) as f64 * n;
        let same = b == k; // leaves in the step of birth
        let start = if same { birth_t } else { k as f64 * n };
        let span = end - start;
        if micro.exit[i] != DIED {
            return start + rng.uniform() * span;
        }
        let age0 = start - birth_t;
        let g = if same {
            0
        } else {
            (k - 1 - b).min(last) as usize
        };
        let s = micro.sex[i] as usize;
        let tau = if g + 1 < g_count {
            ((g + 1) as f64 * n - age0).min(span)
        } else {
            span
        };
        let (r1, r2) = (mx[s][g], mx[s][(g + 1).min(g_count - 1)]);
        let h1 = 1.0 - (-r1 * tau).exp();
        let h2 = (-r1 * tau).exp() * (1.0 - (-r2 * (span - tau)).exp());
        if first_side(rng, h1, h2, w.death[s][g]) {
            start + trunc_exp(rng, r1, tau)
        } else {
            start + tau + trunc_exp(rng, r2, span - tau)
        }
    };

    // everyone not born here: the initial population and immigrants
    for i in 0..count {
        let (b, ei) = (micro.birth[i] as i64, micro.entry_int[i] as i64);
        if micro.entry[i] == BORN {
            continue;
        }
        if micro.entry[i] == IMMIGRATED && b == ei {
            // a newborn immigrant: born in the step, arrives between birth and its end
            t.birth[i] = uniform(rng, ei as f64 * n, (ei + 1) as f64 * n);
            t.entry[i] = uniform(rng, t.birth[i], (ei + 1) as f64 * n);
        } else {
            let s = micro.sex[i] as usize;
            t.birth[i] = if b <= -(g_count as i64) {
                // a cohort that started in the open group
                let exp1 = -(1.0 - rng.uniform()).ln();
                -(last as f64 * n + (exp1 / mx[s][g_count - 1]).min(OPEN_EXTRA_CAP))
            } else {
                // ages at the start spread as in a life table (density proportional to survival)
                let g0 = (-1 - b).clamp(0, last) as usize;
                (b + 1) as f64 * n - trunc_exp(rng, mx[s][g0], n)
            };
            t.entry[i] = if micro.entry[i] == INITIAL {
                0.0
            } else {
                uniform(rng, ei as f64 * n, (ei + 1) as f64 * n)
            };
        }
        if micro.exit[i] != ALIVE {
            t.exit[i] = exit_time(rng, i, t.birth[i]);
        }
    }

    // babies born here, step by step: a mother's own times are always set first
    let mut babies: Vec<usize> = (0..count).filter(|&i| micro.entry[i] == BORN).collect();
    babies.sort_by_key(|&i| micro.birth[i]);
    for i in babies {
        let k = micro.birth[i] as i64;
        let (start, end) = (k as f64 * n, (k + 1) as f64 * n);
        let mut lo = start;
        let mut hi = end;
        let mom = micro.mother[i];
        if mom >= 0 {
            let m = mom as usize;
            lo = lo.max(t.entry[m]);
            if t.exit[m].is_finite() && t.exit[m] < end {
                hi = t.exit[m];
            }
            // the mother moves from her step-start group gm into gm+1 at `cross`; a birth falls
            // before or after that birthday in proportion to fertility times time there
            let gm = (k - 1 - micro.birth[m] as i64).min(last) as usize;
            let cross = if gm + 1 < g_count {
                t.birth[m] + (gm + 1) as f64 * n
            } else {
                f64::INFINITY
            };
            let cross = cross.max(lo).min(hi);
            let f_next = if gm + 1 < g_count { fx[gm + 1] } else { 0.0 };
            let w1 = fx[gm] * (cross - lo);
            let w2 = f_next * (hi - cross);
            let first = first_side(rng, w1, w2, w.birth[gm]);
            if w1 + w2 > 0.0 {
                if first {
                    hi = cross;
                } else {
                    lo = cross;
                }
            }
        }
        t.birth[i] = uniform(rng, lo, hi);
        t.entry[i] = t.birth[i];
        if micro.exit[i] != ALIVE {
            t.exit[i] = exit_time(rng, i, t.birth[i]);
        }
    }
    t
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn calibration_meets_its_definition() {
        let x: Vec<f64> = (0..GRID).map(|j| (j as f64 + 0.5) / GRID as f64).collect();
        let h1: Vec<f64> = x.iter().map(|v| 0.12 * v).collect();
        let h2: Vec<f64> = x.iter().map(|v| 0.05 * (1.0 - v)).collect();
        let k = calibrate(&h1, &h2);
        let f: f64 = h1
            .iter()
            .zip(&h2)
            .map(|(a, b)| a / (a + k * b))
            .sum::<f64>()
            / GRID as f64;
        let m1 = h1.iter().sum::<f64>();
        let m2 = h2.iter().sum::<f64>();
        assert!((f - m1 / (m1 + m2)).abs() < 1e-14, "{f}");
        assert_eq!(calibrate(&[0.0; 4], &[1.0; 4]), f64::INFINITY);
        assert_eq!(calibrate(&[1.0; 4], &[0.0; 4]), 0.0);
    }

    #[test]
    fn truncated_exponential_stays_inside() {
        let mut rng = Rng::new(1);
        for _ in 0..10_000 {
            let v = trunc_exp(&mut rng, 0.7, 2.5);
            assert!((0.0..=2.5).contains(&v));
        }
    }
}
