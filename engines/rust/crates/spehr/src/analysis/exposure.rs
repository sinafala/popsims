//! The grid of periods, sexes and age groups (spec 2.9); placing an instant in it (spec 2.8);
//! and splitting time into it by the one person-year rule (spec 2.7) [Q7].

use super::params::{AgeGroup, Params};
use super::time::{
    AgeUnit, SECONDS_PER_YEAR, Ts, age_at, completed_years, completed_years_before, seconds_between,
};

/// An age group's bounds and units (spec 2.4).
#[derive(Clone, Copy, Debug)]
struct Ages {
    start: f64,
    start_unit: AgeUnit,
    stop: f64,
    stop_unit: AgeUnit,
}

impl Ages {
    fn bounds(&self, b: Ts) -> (Ts, Ts) {
        (
            age_at(b, self.start, self.start_unit),
            age_at(b, self.stop, self.stop_unit),
        )
    }
}

/// The periods and age groups of the parameters, and the number of sexes: the cells.
#[derive(Clone, Debug)]
pub struct Grid {
    periods: Vec<(Ts, Ts)>,
    ages: Vec<Ages>,
    /// For age groups all in whole calendar years: the groups containing each completed age
    /// `y` (`start ≤ y < stop`), for y from `lo`.
    by_year: Option<(i64, Vec<Vec<u32>>)>,
    /// The number of sexes.
    pub sexes: usize,
}

/// Values by cell: period (in the parameters' order), sex (in [`super::persons::Persons::sexes`]
/// order), age group (in the parameters' order).
#[derive(Clone, Debug, PartialEq)]
pub struct Cells<T> {
    data: Vec<T>,
    sexes: usize,
    ages: usize,
}

impl<T: Copy + Default> Cells<T> {
    /// Zeros for every cell of `grid`.
    pub fn new(grid: &Grid) -> Self {
        Cells {
            data: vec![T::default(); grid.periods.len() * grid.sexes * grid.ages.len()],
            sexes: grid.sexes,
            ages: grid.ages.len(),
        }
    }

    fn at(&self, p: usize, s: usize, a: usize) -> usize {
        (p * self.sexes + s) * self.ages + a
    }

    /// The value of cell (period `p`, sex `s`, age group `a`).
    pub fn get(&self, p: usize, s: usize, a: usize) -> T {
        self.data[self.at(p, s, a)]
    }

    /// The value of a cell, to change.
    pub fn get_mut(&mut self, p: usize, s: usize, a: usize) -> &mut T {
        let k = self.at(p, s, a);
        &mut self.data[k]
    }
}

/// The widest range of completed ages indexed for whole-year groups.
const MAX_AGE_SPAN: i64 = 10_000;

fn whole(x: f64) -> Option<i64> {
    (x.fract() == 0.0 && x.abs() < 1e15).then_some(x as i64)
}

impl Grid {
    /// The grid of `params` with `sexes` sex labels; an error for an unknown age unit [Q14].
    pub fn new(params: &Params, sexes: usize) -> Result<Grid, String> {
        let ages = params
            .ages
            .iter()
            .map(ages_of)
            .collect::<Result<Vec<Ages>, String>>()?;
        // whole calendar years throughout: index the groups by completed age
        let years: Option<Vec<(i64, i64)>> = ages
            .iter()
            .map(|g| match (g.start_unit, g.stop_unit) {
                (AgeUnit::Year, AgeUnit::Year) => Some((whole(g.start)?, whole(g.stop)?)),
                _ => None,
            })
            .collect();
        let by_year = years.and_then(|ys| {
            let lo = ys.iter().map(|g| g.0).min().unwrap_or(0);
            let hi = ys.iter().map(|g| g.1).max().unwrap_or(0);
            (hi - lo <= MAX_AGE_SPAN).then(|| {
                let mut t = vec![Vec::new(); (hi - lo).max(0) as usize];
                for (k, &(a, b)) in ys.iter().enumerate() {
                    for y in a..b {
                        t[(y - lo) as usize].push(k as u32);
                    }
                }
                (lo, t)
            })
        });
        Ok(Grid {
            periods: params.periods.iter().map(|p| (p.start, p.stop)).collect(),
            ages,
            by_year,
            sexes,
        })
    }

    /// The periods and age groups containing instant `t` for a person born at `dob` (spec
    /// 2.8): Start_Date ≤ t < Stop_Date and age_at(dob, Start_Age) ≤ t < age_at(dob,
    /// Stop_Age); nothing if `dob` is missing.
    pub fn place(&self, t: Ts, dob: Option<Ts>, mut f: impl FnMut(usize, usize)) {
        let Some(b) = dob else {
            return;
        };
        let mut groups: Option<Vec<u32>> = None;
        for (p, &(p0, p1)) in self.periods.iter().enumerate() {
            if !(p0 <= t && t < p1) {
                continue;
            }
            for &a in groups.get_or_insert_with(|| self.groups_at(b, t)).iter() {
                f(p, a as usize);
            }
        }
    }

    fn groups_at(&self, b: Ts, t: Ts) -> Vec<u32> {
        if let Some((lo, table)) = &self.by_year {
            let y = completed_years(b, t);
            return match usize::try_from(y - lo) {
                Ok(k) if k < table.len() => table[k].clone(),
                _ => Vec::new(),
            };
        }
        (0..self.ages.len() as u32)
            .filter(|&k| {
                let (g0, g1) = self.ages[k as usize].bounds(b);
                g0 <= t && t < g1
            })
            .collect()
    }

    /// Splits the time from `start` to `end` of a person born at `dob` and dead at `dod` into
    /// cells (spec 2.7) [Q7]: for each period [P₀, P₁) and age group [G₀, G₁), the seconds from
    /// max(start, P₀, G₀) to min(end, P₁, G₁, `dod`). Calls `f(period, age group, seconds)` for
    /// each positive length. Nothing if `dob` is missing.
    pub fn split(
        &self,
        start: Ts,
        end: Ts,
        dod: Option<Ts>,
        dob: Option<Ts>,
        mut f: impl FnMut(usize, usize, i64),
    ) {
        let Some(b) = dob else {
            return;
        };
        let end = dod.map_or(end, |d| end.min(d));
        if end <= start {
            return;
        }
        for (p, &(p0, p1)) in self.periods.iter().enumerate() {
            if !(p0 < end && p1 > start) {
                continue;
            }
            let (a, z) = (start.max(p0), end.min(p1));
            let mut piece = |k: usize| {
                let (g0, g1) = self.ages[k].bounds(b);
                let secs = seconds_between(a.max(g0), z.min(g1));
                if secs > 0 {
                    f(p, k, secs);
                }
            };
            match &self.by_year {
                Some((lo, table)) => {
                    // the groups containing a completed age from that at a to that just before
                    // z; each visited once, at its first age in the range
                    let y1 = completed_years(b, a);
                    let y2 = completed_years_before(b, z);
                    let from = y1.max(*lo);
                    let to = y2.min(lo + table.len() as i64 - 1);
                    for y in from..=to {
                        for &k in &table[(y - lo) as usize] {
                            let g = &self.ages[k as usize];
                            if y == y1.max(g.start as i64) {
                                piece(k as usize);
                            }
                        }
                    }
                }
                None => (0..self.ages.len()).for_each(piece),
            }
        }
    }
}

fn ages_of(g: &AgeGroup) -> Result<Ages, String> {
    Ok(Ages {
        start: g.start_age,
        start_unit: AgeUnit::parse(&g.start_unit)?,
        stop: g.stop_age,
        stop_unit: AgeUnit::parse(&g.stop_unit)?,
    })
}

/// Person-time by cell, in whole seconds (spec 2.7) [Q7]: every spell, capped at its person's
/// death, split by [`Grid::split`].
pub fn add(
    grid: &Grid,
    secs: &mut Cells<i64>,
    sex: usize,
    (start, end): (Ts, Ts),
    dob: Option<Ts>,
    dod: Option<Ts>,
) {
    grid.split(start, end, dod, dob, |p, a, s| {
        *secs.get_mut(p, sex, a) += s;
    });
}

/// Person-years from seconds: years of 365.25 days, not rounded (spec 2.7) [Q7].
pub fn years(secs: i64) -> f64 {
    secs as f64 / SECONDS_PER_YEAR
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::analysis::params::{AgeScheme, TimeInterval, default_ages};
    use crate::analysis::time::{US_PER_DAY, from_civil};

    fn day(y: i64, m: i64, d: i64) -> Ts {
        from_civil(y, m, d, 0)
    }

    fn params(ages: Vec<AgeGroup>) -> Params {
        let periods = (0..3)
            .map(|k| TimeInterval {
                id: k + 1,
                label: format!("{}", 2025 + k),
                start: day(2025 + k, 1, 1),
                stop: day(2026 + k, 1, 1),
            })
            .collect();
        Params { periods, ages }
    }

    /// The splits, by brute force over every period and group.
    fn brute(params: &Params, s: Ts, e: Ts, dod: Option<Ts>, b: Ts) -> Vec<(usize, usize, i64)> {
        let mut out = Vec::new();
        let e = dod.map_or(e, |d| e.min(d));
        for (p, per) in params.periods.iter().enumerate() {
            for (k, g) in params.ages.iter().enumerate() {
                let g0 = age_at(b, g.start_age, AgeUnit::parse(&g.start_unit).unwrap());
                let g1 = age_at(b, g.stop_age, AgeUnit::parse(&g.stop_unit).unwrap());
                let lo = s.max(per.start).max(g0);
                let hi = e.min(per.stop).min(g1);
                let secs = seconds_between(lo, hi);
                if secs > 0 {
                    out.push((p, k, secs));
                }
            }
        }
        out.sort_unstable();
        out
    }

    #[test]
    fn split_and_place_match_brute_force() {
        let mut odd = default_ages(AgeScheme::Five);
        odd[3].start_unit = "Months".into();
        odd[3].start_age = 180.5;
        odd[4].stop_age = 0.5;
        odd[5].start_unit = "week".into();
        odd[6].stop_unit = "DAYS".into();
        odd[6].stop_age = 9000.25;
        let schemes = [
            default_ages(AgeScheme::Standard),
            default_ages(AgeScheme::Single),
            odd,
        ];
        let births = [
            day(2024, 2, 29) + 7_000_000,
            day(2010, 6, 30),
            day(1925, 1, 1),
            day(2026, 3, 1),
        ];
        for ages in schemes {
            let params = params(ages);
            let grid = Grid::new(&params, 1).unwrap();
            for &b in &births {
                for (s, e) in [
                    (day(2024, 12, 1), day(2028, 2, 1)),
                    (day(2025, 2, 28) + 3_000_000, day(2025, 3, 1)),
                    (day(2026, 1, 1), day(2027, 1, 1) + US_PER_DAY),
                ] {
                    for dod in [None, Some(day(2025, 6, 1)), Some(day(2030, 1, 1))] {
                        let mut got = Vec::new();
                        grid.split(s, e, dod, Some(b), |p, a, secs| got.push((p, a, secs)));
                        got.sort_unstable();
                        assert_eq!(got, brute(&params, s, e, dod, b));
                    }
                }
                let t = day(2026, 2, 28) + 5_000_000;
                let mut got = Vec::new();
                grid.place(t, Some(b), |p, a| got.push((p, a)));
                let mut want = Vec::new();
                for (p, per) in params.periods.iter().enumerate() {
                    for (k, g) in params.ages.iter().enumerate() {
                        let g0 = age_at(b, g.start_age, AgeUnit::parse(&g.start_unit).unwrap());
                        let g1 = age_at(b, g.stop_age, AgeUnit::parse(&g.stop_unit).unwrap());
                        if per.start <= t && t < per.stop && g0 <= t && t < g1 {
                            want.push((p, k));
                        }
                    }
                }
                got.sort_unstable();
                assert_eq!(got, want);
            }
        }
    }

    #[test]
    fn unknown_units_are_errors() {
        let mut ages = default_ages(AgeScheme::Five);
        ages[2].stop_unit = "fortnight".into();
        assert!(Grid::new(&params(ages), 1).is_err());
        assert_eq!(years(31_557_600), 1.0);
    }
}
