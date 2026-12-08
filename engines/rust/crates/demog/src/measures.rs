//! Time series of rates and ratios from one run's counts and flows (`ccpm.measures`): the
//! deterministic projection or one stochastic replicate. A replicate stopped early has NaN counts
//! and flows after the stop; the measures there are NaN too, except the TFR, which is 0 (as in
//! the Python).

use crate::{BySex, FEMALE, MALE};

/// The measures. Point measures have one value per time (T+1), interval measures one per step
/// (T).
#[derive(Clone, Debug, PartialEq)]
pub struct Measures {
    /// Population.
    pub total: Vec<f64>,
    /// Women.
    pub female: Vec<f64>,
    /// Men.
    pub male: Vec<f64>,
    /// Men per 100 women.
    pub sex_ratio: Vec<f64>,
    /// People under 15 and 65+ per 100 aged 15–64.
    pub dep_ratio: Vec<f64>,
    /// People under 15 per 100 aged 15–64.
    pub child_dep: Vec<f64>,
    /// People 65+ per 100 aged 15–64.
    pub old_dep: Vec<f64>,
    /// Growth rate per year over each step.
    pub growth: Vec<f64>,
    /// Births per 1,000 person-years.
    pub cbr: Vec<f64>,
    /// Deaths per 1,000 person-years.
    pub cdr: Vec<f64>,
    /// Net migrants per 1,000 person-years.
    pub cnmr: Vec<f64>,
    /// Total fertility rate over each step.
    pub tfr: Vec<f64>,
}

/// One run's flows, step by step.
pub struct RunFlows<'a> {
    /// Births by sex.
    pub births: &'a [[f64; 2]],
    /// Births by the mother's age group.
    pub births_age: &'a [Vec<f64>],
    /// Deaths by sex.
    pub deaths: &'a [[f64; 2]],
    /// Net migration by sex.
    pub netmig: &'a [[f64; 2]],
}

/// The measures of counts `k` (T+1 times) and `flows` (T steps) in `n`-year groups whose lower
/// bounds are `ages`.
pub fn measures(k: &[BySex], flows: &RunFlows, n: usize, ages: &[f64]) -> Measures {
    let n = n as f64;
    let sum_where = |kt: &BySex, keep: &dyn Fn(f64) -> bool| -> f64 {
        [FEMALE, MALE]
            .iter()
            .map(|&s| {
                kt[s]
                    .iter()
                    .zip(ages)
                    .filter(|(_, a)| keep(**a))
                    .map(|(v, _)| v)
                    .sum::<f64>()
            })
            .sum()
    };
    let female: Vec<f64> = k.iter().map(|kt| kt[FEMALE].iter().sum()).collect();
    let male: Vec<f64> = k.iter().map(|kt| kt[MALE].iter().sum()).collect();
    let total: Vec<f64> = female.iter().zip(&male).map(|(f, m)| f + m).collect();
    let kids: Vec<f64> = k.iter().map(|kt| sum_where(kt, &|a| a < 15.0)).collect();
    let old: Vec<f64> = k.iter().map(|kt| sum_where(kt, &|a| a >= 65.0)).collect();
    let work: Vec<f64> = k
        .iter()
        .map(|kt| sum_where(kt, &|a| (15.0..65.0).contains(&a)))
        .collect();
    let per100 = |num: &dyn Fn(usize) -> f64, den: &[f64]| -> Vec<f64> {
        (0..k.len()).map(|t| 100.0 * num(t) / den[t]).collect()
    };
    let steps = k.len().saturating_sub(1);
    let person_years: Vec<f64> = (0..steps)
        .map(|t| n * (total[t] + total[t + 1]) / 2.0)
        .collect();
    let per1000 = |x: &[[f64; 2]]| -> Vec<f64> {
        (0..steps)
            .map(|t| 1000.0 * (x[t][0] + x[t][1]) / person_years[t])
            .collect()
    };
    let tfr = (0..steps)
        .map(|t| {
            let asfr: f64 = (0..ages.len())
                .map(|g| {
                    let woman_years = n * (k[t][FEMALE][g] + k[t + 1][FEMALE][g]) / 2.0;
                    if woman_years.is_nan() {
                        // a forecast run that stopped early has no counts from then on: its
                        // TFR is missing, like its other measures, not 0
                        f64::NAN
                    } else if woman_years > 0.0 {
                        flows.births_age[t][g] / woman_years
                    } else {
                        0.0
                    }
                })
                .sum();
            n * asfr
        })
        .collect();
    Measures {
        sex_ratio: per100(&|t| male[t], &female),
        dep_ratio: per100(&|t| kids[t] + old[t], &work),
        child_dep: per100(&|t| kids[t], &work),
        old_dep: per100(&|t| old[t], &work),
        growth: (0..steps)
            .map(|t| (total[t + 1] / total[t]).ln() / n)
            .collect(),
        cbr: per1000(flows.births),
        cdr: per1000(flows.deaths),
        cnmr: per1000(flows.netmig),
        tfr,
        total,
        female,
        male,
    }
}
