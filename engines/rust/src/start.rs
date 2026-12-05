//! The start of a run for the teaching app's SPEHS tab (`docs/design/spehs-tab-rust.md`):
//! copies of a population, and background mortality from the app's own schedules. Outside the
//! contracts: these make the start state and parameters that the contracts then take.
//! (HIV at the start is [`crate::Simulation::seed_hiv`].)

use crate::params::MX_GROUPS;
use crate::state::Tables;

/// `k` copies of a population (`k ≥ 1`), every ID and every reference offset so the copies are
/// disjoint; the copies then mix in the same pools. A reference of 0 is a default, not an ID,
/// and stays 0. (The Rust port of `engines/tools/scale_state.py`.)
pub fn stack(tables: &Tables, k: usize) -> Tables {
    let max = |ids: &mut dyn Iterator<Item = i64>| ids.max().unwrap_or(0);
    let off_life = max(&mut tables.lives.iter().map(|r| r.id));
    let off_union = max(&mut tables.unions.iter().map(|r| r.id));
    let off_link = max(&mut tables.links.iter().map(|r| r.id));
    let off_event = max(&mut tables.events.iter().map(|r| r.id));
    let off_pregnancy = max(&mut tables.pregnancies.iter().map(|r| r.id));
    let off_hiv = max(&mut tables.hiv.iter().map(|r| r.id));
    let shift = |x: i64, off: i64, c: i64| if x == 0 { 0 } else { x + c * off };
    let shift_opt = |x: Option<i64>, off: i64, c: i64| x.map(|x| shift(x, off, c));
    let mut out = Tables::default();
    for c in 0..k.max(1) as i64 {
        out.lives.extend(tables.lives.iter().map(|r| {
            let mut r = r.clone();
            r.id = shift(r.id, off_life, c);
            r.pregnancy = shift_opt(r.pregnancy, off_pregnancy, c);
            r.infected_by = shift_opt(r.infected_by, off_life, c);
            r
        }));
        out.unions.extend(tables.unions.iter().map(|r| {
            let mut r = r.clone();
            r.id = shift(r.id, off_union, c);
            r
        }));
        out.links.extend(tables.links.iter().map(|r| {
            let mut r = r.clone();
            r.id = shift(r.id, off_link, c);
            r.life = shift(r.life, off_life, c);
            r.union = shift(r.union, off_union, c);
            r
        }));
        out.events.extend(tables.events.iter().map(|r| {
            let mut r = r.clone();
            r.id = shift(r.id, off_event, c);
            r.union = shift_opt(r.union, off_union, c);
            r.female = shift(r.female, off_life, c);
            r
        }));
        out.pregnancies.extend(tables.pregnancies.iter().map(|r| {
            let mut r = r.clone();
            r.id = shift(r.id, off_pregnancy, c);
            r.union = shift_opt(r.union, off_union, c);
            r.female = shift_opt(r.female, off_life, c);
            r.end_event = shift_opt(r.end_event, off_event, c);
            r
        }));
        out.hiv.extend(tables.hiv.iter().map(|r| {
            let mut r = r.clone();
            r.id = shift(r.id, off_hiv, c);
            r.life = shift_opt(r.life, off_life, c);
            r.infected_by = shift_opt(r.infected_by, off_life, c);
            r
        }));
    }
    out
}

/// Monthly background death probabilities over the SPEHS age groups (`Params::mx`, contract
/// 5.5: age 0, 1–4, 5–9, …, 115–119) from annual death rates `rates[sex]` (0 women, 1 men) in
/// groups of `width` whole years, the last open (the app's schedules).
///
/// Each SPEHS group takes the mean rate over its single years, and the probability
/// `1 − exp(−rate / 12)`, as the Python engine's `background_q` (`python/spehs/spehs/params.py`)
/// does at each exact age.
pub fn monthly_mx(width: i64, rates: &[Vec<f64>; 2]) -> [[f64; MX_GROUPS]; 2] {
    let width = width.max(1);
    let years = |i: usize| -> (i64, i64) {
        match i {
            0 => (0, 0),
            1 => (1, 4),
            _ => (5 * (i as i64 - 1), 5 * (i as i64 - 1) + 4),
        }
    };
    let mut out = [[0.0; MX_GROUPS]; 2];
    for (s, row) in out.iter_mut().enumerate() {
        let g_count = rates[s].len() as i64;
        for (i, q) in row.iter_mut().enumerate() {
            let (lo, hi) = years(i);
            let mean = (lo..=hi)
                .map(|y| rates[s][(y / width).min(g_count - 1) as usize])
                .sum::<f64>()
                / (hi - lo + 1) as f64;
            *q = 1.0 - (-mean / 12.0).exp();
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn five_year_rates_map_onto_the_spehs_groups() {
        let rates = [
            (0..21).map(|g| 0.01 * (g + 1) as f64).collect::<Vec<_>>(),
            vec![0.02; 21],
        ];
        let mx = monthly_mx(5, &rates);
        let q = |m: f64| 1.0 - (-m / 12.0).exp();
        assert!((mx[0][0] - q(0.01)).abs() < 1e-15); // age 0: the 0–4 group
        assert!((mx[0][1] - q(0.01)).abs() < 1e-15); // 1–4
        assert!((mx[0][2] - q(0.02)).abs() < 1e-15); // 5–9
        assert!((mx[0][22] - q(0.21)).abs() < 1e-15); // 105–109: the open group 100+
        assert!(mx[1].iter().all(|&v| (v - q(0.02)).abs() < 1e-15));
    }
}
