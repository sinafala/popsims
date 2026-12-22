//! Hand changes ("nudges") to the input schedules, counted in clicks on a fixed grid of
//! [`N5`] five-year groups (0–4, …, 95–99, 100+), whatever the schedules' group width:
//!
//! - mortality: mx · [`MX_STEP`]^clicks (each click 10% higher or lower);
//! - fertility: fx + [`FX_STEP`] · clicks, not below 0;
//! - migration: the out- or in-migration rate + [`NU_STEP`] · clicks, not below 0; the net rate
//!   is then in − out.
//!
//! Port of `apps/teaching/app/popsims/inputs.py` (`apply_nudges`, `nudge_index`).

use crate::ages::age_groups;
use crate::{BySex, FEMALE, MALE};

/// Five-year groups 0–4, …, 95–99, 100+.
pub const N5: usize = 21;
/// Each mortality click multiplies the rate by this.
pub const MX_STEP: f64 = 1.10;
/// Each fertility click adds this many births per woman-year.
pub const FX_STEP: f64 = 0.01;
/// Each migration click adds this many migrants per person-year (1 per 1,000).
pub const NU_STEP: f64 = 0.001;

/// The five-year nudge group of each n-year age group.
pub fn nudge_index(n: usize) -> Vec<usize> {
    age_groups(n)
        .into_iter()
        .map(|a| (a / 5).min(N5 - 1))
        .collect()
}

/// Schedules after nudging.
#[derive(Clone, Debug, PartialEq)]
pub struct Nudged {
    /// Death rates.
    pub mx: BySex,
    /// Fertility rates.
    pub fx: Vec<f64>,
    /// Out-migration rates.
    pub out: BySex,
    /// In-migration rates.
    pub inr: BySex,
    /// Net migration rates, `inr − out`.
    pub nu: BySex,
}

/// Clicks on the five-year grid: `[sex][group]` for mortality and migration, `[group]` for
/// fertility. `None` for migration leaves those rates as they are.
pub struct Clicks<'a> {
    /// Mortality clicks by sex.
    pub mx: &'a [[f64; N5]; 2],
    /// Fertility clicks.
    pub fx: &'a [f64; N5],
    /// Out-migration clicks by sex.
    pub out: Option<&'a [[f64; N5]; 2]>,
    /// In-migration clicks by sex.
    pub inr: Option<&'a [[f64; N5]; 2]>,
}

/// The schedules (`n`-year groups) after `clicks`.
pub fn apply(
    n: usize,
    mx: &BySex,
    fx: &[f64],
    out: &BySex,
    inr: &BySex,
    clicks: &Clicks,
) -> Nudged {
    let idx = nudge_index(n);
    let by_sex = |f: &dyn Fn(usize, usize) -> f64| -> BySex {
        [FEMALE, MALE].map(|s| (0..idx.len()).map(|g| f(s, g)).collect())
    };
    let mx_new = by_sex(&|s, g| mx[s][g] * MX_STEP.powf(clicks.mx[s][idx[g]]));
    let fx_new = (0..idx.len())
        .map(|g| (fx[g] + FX_STEP * clicks.fx[idx[g]]).max(0.0))
        .collect();
    let shift = |rates: &BySex, k: Option<&[[f64; N5]; 2]>| -> BySex {
        match k {
            None => rates.clone(),
            Some(k) => by_sex(&|s, g| (rates[s][g] + NU_STEP * k[s][idx[g]]).max(0.0)),
        }
    };
    let out_new = shift(out, clicks.out);
    let inr_new = shift(inr, clicks.inr);
    let nu = by_sex(&|s, g| inr_new[s][g] - out_new[s][g]);
    Nudged {
        mx: mx_new,
        fx: fx_new,
        out: out_new,
        inr: inr_new,
        nu,
    }
}
