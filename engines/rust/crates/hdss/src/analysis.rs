//! Rates and counts from a run's exact times and its observation (`observation.rates`,
//! `population_over_time`, `horizon_years`).

use demog::stochastic::{BORN, DIED, Micro};
use demog::{BySex, FEMALE, MALE};

use crate::{DAYS, Times};

/// Occurrence/exposure rates by age group.
#[derive(Clone, Debug, PartialEq)]
pub struct Rates {
    /// Person-years by sex and age group.
    pub e: BySex,
    /// Deaths by sex and age group.
    pub d: BySex,
    /// Births by the mother's age group.
    pub b: Vec<f64>,
    /// Death rates (NaN without exposure).
    pub mx: BySex,
    /// Fertility rates (NaN without women's exposure).
    pub fx: Vec<f64>,
}

/// What [`rates`] needs from an observation (days, as `fieldwork::Observation` has them).
pub struct Observed<'a> {
    /// Whether each person was ever registered.
    pub registered: &'a [bool],
    /// Whether each person was registered from birth.
    pub from_birth: &'a [bool],
    /// First day observed.
    pub obs_start: &'a [f64],
    /// Last day observed.
    pub obs_end: &'a [f64],
    /// Whether the death was recorded.
    pub death_known: &'a [bool],
}

/// The age group of exact age `age`: ⌊age / n⌋, at most the open group.
pub(crate) fn group(age: f64, n: f64, g_count: usize) -> usize {
    ((age / n).floor().max(0.0) as usize).min(g_count - 1)
}

/// Adds the person-years of an interval of ages `[a0, a1]` to `e` by age group.
fn add_exposure(e: &mut [f64], a0: f64, a1: f64, n: f64) {
    // nothing for an empty or reversed interval (or NaN)
    if a1.is_nan() || a0.is_nan() || a1 <= a0 {
        return;
    }
    let g_count = e.len();
    for (g, eg) in e
        .iter_mut()
        .enumerate()
        .take(group(a1, n, g_count) + 1)
        .skip(group(a0, n, g_count))
    {
        let lo = g as f64 * n;
        let hi = if g + 1 < g_count {
            (g + 1) as f64 * n
        } else {
            f64::INFINITY
        };
        let overlap = a1.min(hi) - a0.max(lo);
        if overlap > 0.0 {
            *eg += overlap;
        }
    }
}

/// Death rates by sex and age, and fertility rates by age, in `g_count` groups of `n` years:
/// from the complete history (everyone, entry to exit or `horizon`) and as observed (registered
/// people over their observed time, recorded deaths, births registered from birth). Births count
/// when they fall within the mother's own interval.
pub fn rates(
    times: &Times,
    obs: &Observed,
    micro: &Micro,
    n: f64,
    g_count: usize,
    horizon: f64,
) -> (Rates, Rates) {
    let count = micro.len();
    let t_end: Vec<f64> = times
        .exit
        .iter()
        .map(|&x| if x.is_finite() { x } else { horizon })
        .collect();
    let o_start: Vec<f64> = (0..count)
        .map(|i| {
            if obs.registered[i] {
                obs.obs_start[i] / DAYS
            } else {
                0.0
            }
        })
        .collect();
    let o_end: Vec<f64> = (0..count)
        .map(|i| {
            if obs.registered[i] {
                obs.obs_end[i] / DAYS
            } else {
                0.0
            }
        })
        .collect();
    let everyone = vec![true; count];
    let died: Vec<bool> = micro.exit.iter().map(|&x| x == DIED).collect();

    let one = |s0: &[f64], s1: &[f64], dmask: &[bool], w: &[bool], need_reg: bool| -> Rates {
        let mut e: BySex = [vec![0.0; g_count], vec![0.0; g_count]];
        let mut d: BySex = [vec![0.0; g_count], vec![0.0; g_count]];
        let mut b = vec![0.0; g_count];
        for i in 0..count {
            if !w[i] {
                continue;
            }
            let s = micro.sex[i] as usize;
            let bt = times.birth[i];
            add_exposure(&mut e[s], s0[i] - bt, s1[i] - bt, n);
            if dmask[i] {
                d[s][group(times.exit[i] - bt, n, g_count)] += 1.0;
            }
        }
        for c in 0..count {
            if micro.entry[c] != BORN || micro.mother[c] < 0 {
                continue;
            }
            let m = micro.mother[c] as usize;
            let bt = times.birth[c];
            let inside = bt >= s0[m] && bt <= s1[m] && w[m] && (!need_reg || obs.from_birth[c]);
            if inside {
                b[group(bt - times.birth[m], n, g_count)] += 1.0;
            }
        }
        let ratio = |num: f64, den: f64| if den > 0.0 { num / den } else { f64::NAN };
        let mx = [FEMALE, MALE].map(|s| (0..g_count).map(|g| ratio(d[s][g], e[s][g])).collect());
        let fx = (0..g_count).map(|g| ratio(b[g], e[FEMALE][g])).collect();
        Rates { e, d, b, mx, fx }
    };
    (
        one(&times.entry, &t_end, &died, &everyone, false),
        one(&o_start, &o_end, obs.death_known, obs.registered, true),
    )
}

/// People present (complete history) and people under observation at times 0, `step`, … up to
/// `horizon` years: `(times, present, observed)`.
pub fn population_over_time(
    times: &Times,
    obs: &Observed,
    horizon: f64,
    step: f64,
) -> (Vec<f64>, Vec<i64>, Vec<i64>) {
    let grid_len = ((horizon + 1e-9) / step).ceil().max(0.0) as usize;
    let grid: Vec<f64> = (0..grid_len).map(|i| i as f64 * step).collect();
    let sorted = |v: Vec<f64>| {
        let mut v = v;
        v.sort_by(f64::total_cmp);
        v
    };
    let s = sorted(times.entry.clone());
    let e = sorted(
        times
            .exit
            .iter()
            .map(|&x| if x.is_finite() { x } else { f64::INFINITY })
            .collect(),
    );
    let reg = |v: &[f64]| -> Vec<f64> {
        sorted(
            v.iter()
                .zip(obs.registered)
                .filter(|(_, r)| **r)
                .map(|(x, _)| x / DAYS)
                .collect(),
        )
    };
    let (os, oe) = (reg(obs.obs_start), reg(obs.obs_end));
    let at_or_before = |v: &[f64], t: f64| v.partition_point(|&x| x <= t) as i64;
    let before = |v: &[f64], t: f64| v.partition_point(|&x| x < t) as i64;
    let present = grid
        .iter()
        .map(|&t| at_or_before(&s, t) - at_or_before(&e, t))
        .collect();
    let observed = grid
        .iter()
        .map(|&t| at_or_before(&os, t) - before(&oe, t))
        .collect();
    (grid, present, observed)
}

/// Years actually simulated: a run can stop early when its population explodes, leaving NaN
/// counts after the stop.
pub fn horizon_years(counts: &[BySex], n: f64) -> f64 {
    let done = counts
        .iter()
        .rposition(|k| k[FEMALE].first().is_some_and(|v| v.is_finite()))
        .unwrap_or(0);
    done as f64 * n
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn exposure_splits_by_group() {
        let mut e = vec![0.0; 21];
        add_exposure(&mut e, 3.0, 12.5, 5.0);
        assert_eq!(&e[..4], &[2.0, 5.0, 2.5, 0.0]);
        let mut e = vec![0.0; 21];
        add_exposure(&mut e, 98.0, 130.0, 5.0);
        assert_eq!((e[19], e[20]), (2.0, 30.0));
    }
}
