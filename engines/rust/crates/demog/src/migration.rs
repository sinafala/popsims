//! Migration schedules: a Rogers–Castro model age shape times a level (Rogers and Castro 1981,
//! Model Migration Schedules, IIASA RR-81-30).
//!
//! shape(x) = child · exp(−a1 x) + exp(−a2 (x − peak) − exp(−λ2 (x − peak))) + c, at the middle
//! of each single year, scaled so its largest value is 1. Then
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
/// The constant component (c).
pub const CONST: f64 = 0.04;

/// The Rogers–Castro shape at single ages 0..100 (at each year's middle), largest value 1.
pub fn rogers_castro_shape(peak: f64, child: f64) -> Vec<f64> {
    let s: Vec<f64> = (0..SINGLE_AGES)
        .map(|a| {
            let x = a as f64 + 0.5;
            child * (-A1 * x).exp() + (-A2 * (x - peak) - (-L2 * (x - peak)).exp()).exp() + CONST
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
