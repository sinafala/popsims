//! Mortality and fertility schedules from the SVD component models, built from UN World
//! Population Prospects 2024 (`apps/teaching/tools/build_svd_components.py`).
//!
//! - Mortality: log mx(x, sex) = w1 u1(x, sex) + w2 u2(x, sex) + w3 u3(x, sex), one basis for both
//!   sexes (female ages 0..100 stacked over male ages 0..100).
//! - Fertility: ASFR(x) = TFR · p(x), with p(x) proportional to max(0, w1 u1 + w2 u2 + w3 u3), w1
//!   fixed at its mean, renormalised to sum to 1.
//! - The app's sliders are standardised weights z = (w − mean) / s.d. across the WPP
//!   country-years.
//!
//! Port of `apps/teaching/app/svdmodel.py`.

use crate::ages::{self, SINGLE_AGES};
use crate::svd_data as data;
use crate::{BySex, FEMALE, MALE};

/// Which component model.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Model {
    /// Mortality (three components, all on sliders).
    Mortality,
    /// Fertility (components 2 and 3 on sliders; component 1 fixed at its mean).
    Fertility,
}

/// Single-year death rates (0..100+) by sex for standardised mortality weights `z`.
pub fn mx_single(z: [f64; 3]) -> BySex {
    let w: [f64; 3] = std::array::from_fn(|j| data::MORT_MEAN[j] + z[j] * data::MORT_SD[j]);
    let rate = |i: usize| {
        (data::MORT_BASIS[0][i] * w[0]
            + data::MORT_BASIS[1][i] * w[1]
            + data::MORT_BASIS[2][i] * w[2])
            .exp()
    };
    let mut out: BySex = [Vec::new(), Vec::new()];
    out[FEMALE] = (0..SINGLE_AGES).map(rate).collect();
    out[MALE] = (SINGLE_AGES..2 * SINGLE_AGES).map(rate).collect();
    out
}

/// Death rates by sex in n-year groups for standardised mortality weights `z`.
pub fn mx_groups(z: [f64; 3], n: usize) -> BySex {
    let single = mx_single(z);
    [
        ages::group_mx(&single[FEMALE], n),
        ages::group_mx(&single[MALE], n),
    ]
}

/// The proportional fertility schedule by single age 15..49 (sums to 1) for standardised weights
/// `z2`, `z3` of components 2 and 3.
pub fn fx_shape(z2: f64, z3: f64) -> Vec<f64> {
    let mut w = data::FERT_MEAN;
    w[1] += z2 * data::FERT_SD[1];
    w[2] += z3 * data::FERT_SD[2];
    let p: Vec<f64> = (0..data::FERT_AGES)
        .map(|i| {
            (data::FERT_BASIS[0][i] * w[0]
                + data::FERT_BASIS[1][i] * w[1]
                + data::FERT_BASIS[2][i] * w[2])
                .max(0.0)
        })
        .collect();
    let total: f64 = p.iter().sum();
    p.into_iter().map(|v| v / total).collect()
}

/// Age-specific fertility rates in n-year groups (0..100+) for total fertility `tfr` and
/// standardised weights `z2`, `z3`.
pub fn fx_groups(tfr: f64, z2: f64, z3: f64, n: usize) -> Vec<f64> {
    let p = fx_shape(z2, z3);
    ages::age_groups(n)
        .into_iter()
        .map(|a| {
            let share: f64 = (0..data::FERT_AGES)
                .filter(|&i| {
                    let age = data::FERT_AGE_MIN + i;
                    age >= a && age < a + n
                })
                .map(|i| p[i])
                .sum();
            tfr * share / n as f64
        })
        .collect()
}

/// A slider's limits for component `j` (0-based) of `model`: the 1st and 99th percentiles of
/// the WPP weights in z units, rounded outwards to 0.1.
pub fn z_range(model: Model, j: usize) -> (f64, f64) {
    let (mean, sd, p01, p99) = match model {
        Model::Mortality => (
            data::MORT_MEAN,
            data::MORT_SD,
            data::MORT_P01,
            data::MORT_P99,
        ),
        Model::Fertility => (
            data::FERT_MEAN,
            data::FERT_SD,
            data::FERT_P01,
            data::FERT_P99,
        ),
    };
    let lo = (p01[j] - mean[j]) / sd[j];
    let hi = (p99[j] - mean[j]) / sd[j];
    ((lo * 10.0).floor() / 10.0, (hi * 10.0).ceil() / 10.0)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn bases_are_orthonormal() {
        let dot = |a: &[f64], b: &[f64]| a.iter().zip(b).map(|(x, y)| x * y).sum::<f64>();
        for i in 0..3 {
            for j in 0..3 {
                let want = if i == j { 1.0 } else { 0.0 };
                assert!((dot(&data::MORT_BASIS[i], &data::MORT_BASIS[j]) - want).abs() < 1e-8);
                assert!((dot(&data::FERT_BASIS[i], &data::FERT_BASIS[j]) - want).abs() < 1e-8);
            }
        }
    }

    #[test]
    fn fertility_sums_to_tfr() {
        for n in [1, 5] {
            let fx = fx_groups(3.5, 0.4, -0.2, n);
            let tfr = n as f64 * fx.iter().sum::<f64>();
            assert!((tfr - 3.5).abs() < 1e-12, "{tfr}");
        }
    }
}
