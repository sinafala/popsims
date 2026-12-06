//! Migration schedules: a Rogers–Castro model age shape times a level (Rogers and Castro 1981,
//! Model Migration Schedules, IIASA RR-81-30).
//!
//! shape(a) = child · exp(−a1 (a + ½)) + labour(a − peak) + c at single ages a = 0..100, scaled
//! so its largest value is 1, where labour(u) = exp(−a2 u − (a2/λ2)(exp(−λ2 u) − 1)) is the
//! labour-force component written so that it peaks at u = 0 with value 1. So the sliders mean
//! what their labels say: the labour peak is at single age `peak`, `child` is the childhood
//! component at birth as a share of that peak, and `c` is the constant as a share of it.
//! (Until 1.0.2 the component was exp(−a2 (x − peak) − exp(−λ2 (x − peak))) at x = a + ½: it
//! peaked 3.0 years after `peak`, at 0.516, so `child` and `c` were relative to 0.516, and for
//! `child` above about 0.6 the rate at age 0 became the largest.) Then
//! - rate_male(x) = level / 1000 · shape(x), rate_female(x) = ratio · rate_male(x);
//! - net rates (in − out, per person-year) can have either sign; out- and in-migration rates,
//!   both per resident person-year, are each such a schedule with its own level.
//!
//! Port of `apps/teaching/app/migration.py`.

use crate::ages::{self, SINGLE_AGES};
use crate::{BySex, FEMALE, MALE};

/// Rate of the childhood component's decline with age (a1).
pub const A1: f64 = 0.10;
/// Rate of the labour-force component's decline after its peak (a2).
pub const A2: f64 = 0.12;
/// Rate of the labour-force component's rise before its peak (λ2).
pub const L2: f64 = 0.40;
/// The constant component (c), as a share of the labour-force peak (0.04 of the old component's
/// peak of 0.516 until 1.0.2, so the level at older ages is about the same).
pub const CONST: f64 = 0.08;

/// The labour-force component at `u` years from its peak: 1 at u = 0, its maximum.
fn labour(u: f64) -> f64 {
    (-A2 * u - A2 / L2 * ((-L2 * u).exp() - 1.0)).exp()
}

/// The Rogers–Castro shape at single ages 0..100, largest value 1: the labour-force component
/// peaks at single age `peak`, the childhood component (at each year's middle) starts at `child`
/// times that peak.
pub fn rogers_castro_shape(peak: f64, child: f64) -> Vec<f64> {
    let s: Vec<f64> = (0..SINGLE_AGES)
        .map(|a| {
            let a = a as f64;
            child * (-A1 * (a + 0.5)).exp() + labour(a - peak) + CONST
        })
        .collect();
    let top = s.iter().cloned().fold(f64::NEG_INFINITY, f64::max);
    s.into_iter().map(|v| v / top).collect()
}

/// Rates by sex in n-year groups for `level` per 1,000 per year (men's highest single-year
/// rate), the shape's `peak` age and `child` component, and women's `ratio` to men
/// (`migration.nu_schedule`). A negative level gives net out-migration.
pub fn schedule(level: f64, peak: f64, child: f64, ratio: f64, n: usize) -> BySex {
    let shape = rogers_castro_shape(peak, child);
    let male: Vec<f64> = shape.iter().map(|s| level / 1000.0 * s).collect();
    let female: Vec<f64> = male.iter().map(|m| ratio * m).collect();
    let mut out: BySex = [Vec::new(), Vec::new()];
    out[FEMALE] = ages::group_mean(&female, n);
    out[MALE] = ages::group_mean(&male, n);
    out
}

/// Out- and in-migration rates by sex in n-year groups, with the same age shape
/// (`migration.rates`).
pub fn rates(
    out_level: f64,
    in_level: f64,
    peak: f64,
    child: f64,
    ratio: f64,
    n: usize,
) -> (BySex, BySex) {
    (
        schedule(out_level, peak, child, ratio, n),
        schedule(in_level, peak, child, ratio, n),
    )
}

/// Out- and in-migration rates from net rates alone: the out rate is the net's negative part, the
/// in rate its positive part (`migration.split` when a schedule has only net rates).
pub fn split_net(nu: &BySex) -> (BySex, BySex) {
    let part = |f: fn(f64) -> f64| -> BySex {
        [
            nu[FEMALE].iter().map(|&v| f(v)).collect(),
            nu[MALE].iter().map(|&v| f(v)).collect(),
        ]
    };
    (part(|v| (-v).max(0.0)), part(|v| v.max(0.0)))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn shape_peaks_at_one() {
        let s = rogers_castro_shape(23.0, 0.3);
        let top = s.iter().cloned().fold(0.0, f64::max);
        assert_eq!(top, 1.0);
        assert!(s.iter().all(|&v| v > 0.0));
    }

    #[test]
    fn sliders_mean_what_they_say() {
        // The labour peak is at the slider's age, whatever the child component (0 to 1).
        for &(peak, child) in &[(23.0, 0.3), (15.0, 0.0), (35.0, 0.0), (30.0, 1.0)] {
            let s = rogers_castro_shape(peak, child);
            let top = (0..s.len()).max_by(|&i, &j| s[i].total_cmp(&s[j])).unwrap();
            assert_eq!(top, peak as usize, "peak {peak}, child {child}");
        }
        assert_eq!(labour(0.0), 1.0);
        assert!(labour(-0.5) < 1.0 && labour(0.5) < 1.0);
        // With no childhood component, the rate at age 0 is the constant's share of the peak.
        let s = rogers_castro_shape(35.0, 0.0);
        assert!((s[0] - CONST / (1.0 + CONST)).abs() < 1e-6);
    }

    #[test]
    fn split_recovers_net() {
        let nu = schedule(-7.0, 23.0, 0.3, 0.8, 5);
        let (o, i) = split_net(&nu);
        for s in 0..2 {
            for g in 0..nu[s].len() {
                assert_eq!(i[s][g] - o[s][g], nu[s][g]);
            }
        }
    }
}
