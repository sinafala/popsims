//! Age groups, and conversions between single years of age and n-year groups.
//!
//! Every schedule runs from age 0 to an open group at [`OPEN_AGE`]+, in groups of equal width
//! n (1 or 5 years in the app). Single-year schedules have [`SINGLE_AGES`] values, 0 to 100+.

/// The open (last) age group starts here.
pub const OPEN_AGE: usize = 100;
/// Single years of age 0, 1, …, 99 and the open group 100+.
pub const SINGLE_AGES: usize = OPEN_AGE + 1;

/// Whether `n` is a width the age groups can have (it must divide [`OPEN_AGE`]).
pub fn valid_width(n: usize) -> bool {
    n > 0 && OPEN_AGE % n == 0
}

/// The number of n-year age groups, the open group included.
pub fn group_count(n: usize) -> usize {
    OPEN_AGE / n + 1
}

/// Lower bounds of the age groups: 0, n, 2n, …, [`OPEN_AGE`] (`schedules.age_groups`).
pub fn age_groups(n: usize) -> Vec<usize> {
    (0..=OPEN_AGE).step_by(n).collect()
}

/// The single years `[lo, hi)` of each n-year group; the open group runs to the end of a
/// single-year schedule of length `len`.
fn group_spans(n: usize, len: usize) -> impl Iterator<Item = (usize, usize)> {
    let starts = age_groups(n);
    let count = starts.len();
    (0..count).map(move |i| {
        let hi = if i + 1 < count { starts[i + 1] } else { len };
        (starts[i], hi)
    })
}

/// Single-year values averaged within each n-year group (`migration.to_groups`,
/// `inputs._to_width_mean`). Returns a copy when `n` is 1.
pub fn group_mean(single: &[f64], n: usize) -> Vec<f64> {
    if n == 1 {
        return single.to_vec();
    }
    group_spans(n, single.len())
        .map(|(lo, hi)| single[lo..hi].iter().sum::<f64>() / (hi - lo) as f64)
        .collect()
}

/// Death rates of n-year groups from single-year death rates, exact when each single-year rate
/// is constant within its year: the group's deaths over its person-years in the single-year life
/// table (`svdmodel.aggregate_mx`, `inputs._to_width_mx`). Returns a copy when `n` is 1.
pub fn group_mx(single: &[f64], n: usize) -> Vec<f64> {
    if n == 1 {
        return single.to_vec();
    }
    let lt = crate::life_table(single, 1.0);
    group_spans(n, single.len())
        .map(|(lo, hi)| {
            let d: f64 = lt.dx[lo..hi].iter().sum();
            let l: f64 = lt.big_lx[lo..hi].iter().sum();
            d / l
        })
        .collect()
}

/// Values given at increasing lower bounds `ages` expanded to single ages 0..100: each age takes
/// the value of the last row at or below it, and ages below the first row get 0
/// (`inputs._single_year`). `ages` and `values` have the same length.
pub fn single_year(ages: &[f64], values: &[f64]) -> Vec<f64> {
    (0..SINGLE_AGES)
        .map(|a| {
            let rows_at_or_below = ages.partition_point(|&x| x <= a as f64);
            if rows_at_or_below == 0 {
                0.0
            } else {
                values[rows_at_or_below - 1]
            }
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn groups_and_means() {
        assert_eq!(age_groups(5).len(), 21);
        assert_eq!(age_groups(1).len(), 101);
        assert_eq!(group_count(5), 21);
        let single: Vec<f64> = (0..SINGLE_AGES).map(|a| a as f64).collect();
        let m = group_mean(&single, 5);
        assert_eq!(m[0], 2.0);
        assert_eq!(m[20], 100.0);
    }

    #[test]
    fn constant_rates_aggregate_to_themselves() {
        let mx = group_mx(&[0.03; SINGLE_AGES], 5);
        assert!(mx.iter().all(|m| (m - 0.03).abs() < 1e-15));
    }

    #[test]
    fn single_year_expansion() {
        let v = single_year(&[15.0, 20.0], &[1.0, 2.0]);
        assert_eq!(
            (v[14], v[15], v[19], v[20], v[100]),
            (0.0, 1.0, 1.0, 2.0, 2.0)
        );
    }
}
