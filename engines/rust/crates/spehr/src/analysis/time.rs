//! Timestamps, calendar arithmetic, durations and ages (spec section 2.4).
//!
//! A timestamp ([`Ts`]) is microseconds since 1970-01-01 00:00, without a time zone, as
//! DuckDB's `TIMESTAMP`. **One precision** [Q20]: the analyses take every timestamp to the whole
//! second (floored) as they read it ([`to_second`]), and every instant they make (age
//! boundaries, the serosurvey's midpoints, the periods' ends) is a whole second too, so every
//! duration is a whole number of seconds.

use crate::tables::days_from_civil;

/// A timestamp: microseconds since 1970-01-01 00:00.
pub type Ts = i64;

/// Microseconds in a second.
pub const US_PER_SECOND: i64 = 1_000_000;
/// Microseconds in a day of 24 hours.
pub const US_PER_DAY: i64 = 86_400 * US_PER_SECOND;
/// Seconds in a year of 365.25 days (spec 2.4).
pub const SECONDS_PER_YEAR: f64 = 31_557_600.0;
/// Seconds in a month of 365.25 / 12 days (spec 2.4: a fraction of a month).
pub const SECONDS_PER_MONTH: f64 = 2_629_800.0;

/// `t` floored to its whole second (spec 2.4) [Q20].
pub fn to_second(t: Ts) -> Ts {
    t.div_euclid(US_PER_SECOND) * US_PER_SECOND
}

/// 0001-01-01 00:00: before every timestamp the analyses meet.
pub fn year_one() -> Ts {
    days_from_civil(1, 1, 1) * US_PER_DAY
}

/// The timestamp of a date and a time of day (microseconds after midnight).
pub fn from_civil(y: i64, m: i64, d: i64, tod: i64) -> Ts {
    days_from_civil(y, m, d) * US_PER_DAY + tod
}

/// The calendar date `(year, month, day)` of `days` since 1970-01-01 (H. Hinnant's
/// `civil_from_days`, the inverse of [`days_from_civil`]).
pub fn civil_from_days(days: i64) -> (i64, i64, i64) {
    let z = days + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z - era * 146_097;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    (if m <= 2 { y + 1 } else { y }, m, d)
}

/// `t` as `(year, month, day, microseconds after midnight)`.
pub fn civil(t: Ts) -> (i64, i64, i64, i64) {
    let (y, m, d) = civil_from_days(t.div_euclid(US_PER_DAY));
    (y, m, d, t.rem_euclid(US_PER_DAY))
}

fn leap(y: i64) -> bool {
    (y % 4 == 0 && y % 100 != 0) || y % 400 == 0
}

fn month_days(y: i64, m: i64) -> i64 {
    match m {
        2 if leap(y) => 29,
        2 => 28,
        4 | 6 | 9 | 11 => 30,
        _ => 31,
    }
}

/// `t` plus `n` calendar months, keeping the day and the time of day; a day past the end of its
/// month becomes the month's last day (DuckDB's month arithmetic: 31 January + 1 month is 28 or
/// 29 February).
pub fn add_months(t: Ts, n: i64) -> Ts {
    let (y, m, d, tod) = civil(t);
    let k = y * 12 + (m - 1) + n;
    let (y2, m2) = (k.div_euclid(12), k.rem_euclid(12) + 1);
    from_civil(y2, m2, d.min(month_days(y2, m2)), tod)
}

/// `t` plus `n` calendar years: [`add_months`] by 12 `n` (29 February becomes 28 February in a
/// year that is not a leap year).
pub fn add_years(t: Ts, n: i64) -> Ts {
    add_months(t, n.saturating_mul(12))
}

/// 1 January of year `y`, at midnight.
pub fn new_year(y: i64) -> Ts {
    from_civil(y, 1, 1, 0)
}

/// The calendar year of `t`.
pub fn year_of(t: Ts) -> i64 {
    civil(t).0
}

/// The whole seconds from `a` to `b` (both whole seconds, spec 2.4).
pub fn seconds_between(a: Ts, b: Ts) -> i64 {
    (b - a).div_euclid(US_PER_SECOND)
}

/// `(b − a)` in seconds as years of 365.25 days.
pub fn years_between(a: Ts, b: Ts) -> f64 {
    seconds_between(a, b) as f64 / SECONDS_PER_YEAR
}

/// The unit of an age bound (spec 2.4) [Q14].
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum AgeUnit {
    /// Calendar years: anniversaries of the birth.
    Year,
    /// Calendar months.
    Month,
    /// Weeks of 7 days.
    Week,
    /// Days of 24 hours.
    Day,
}

impl AgeUnit {
    /// The unit a parameter row names: "year", "month", "week" or "day", in any case, with or
    /// without a final "s"; anything else is an error [Q14].
    pub fn parse(unit: &str) -> Result<AgeUnit, String> {
        let u = unit.to_lowercase();
        match u.strip_suffix('s').unwrap_or(&u) {
            "year" => Ok(AgeUnit::Year),
            "month" => Ok(AgeUnit::Month),
            "week" => Ok(AgeUnit::Week),
            "day" => Ok(AgeUnit::Day),
            _ => Err(format!(
                "unknown age unit {unit:?}: expected year, month, week or day"
            )),
        }
    }
}

/// The instant a person born at `b` reaches age `n` in `unit` (`age_at`, spec 2.4) [Q14]:
///
/// - years: ⌊n⌋ calendar years, then ⌊(n − ⌊n⌋) × 31,557,600⌋ seconds;
/// - months: ⌊n⌋ calendar months, then ⌊(n − ⌊n⌋) × 2,629,800⌋ seconds;
/// - weeks: ⌊n × 604,800⌋ seconds; days: ⌊n × 86,400⌋ seconds.
///
/// Whole ages give exact anniversaries; a fraction is a fraction of an average year or month.
pub fn age_at(b: Ts, n: f64, unit: AgeUnit) -> Ts {
    let whole = n.floor();
    let secs = |x: f64| (x.floor() as i64).saturating_mul(US_PER_SECOND);
    match unit {
        AgeUnit::Year => {
            add_years(b, whole as i64).saturating_add(secs((n - whole) * SECONDS_PER_YEAR))
        }
        AgeUnit::Month => {
            add_months(b, whole as i64).saturating_add(secs((n - whole) * SECONDS_PER_MONTH))
        }
        AgeUnit::Week => b.saturating_add(secs(n * 604_800.0)),
        AgeUnit::Day => b.saturating_add(secs(n * 86_400.0)),
    }
}

/// The completed years at `t` of a person born at `b`: the largest whole `n` with
/// `age_at(b, n) ≤ t` (negative before birth).
pub fn completed_years(b: Ts, t: Ts) -> i64 {
    let n = year_of(t) - year_of(b);
    if add_years(b, n) <= t { n } else { n - 1 }
}

/// The largest whole `n` with `age_at(b, n years) < t`.
pub fn completed_years_before(b: Ts, t: Ts) -> i64 {
    let n = year_of(t) - year_of(b);
    if add_years(b, n) < t { n } else { n - 1 }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn ts(y: i64, m: i64, d: i64, h: i64) -> Ts {
        from_civil(y, m, d, h * 3_600 * US_PER_SECOND)
    }

    #[test]
    fn calendar_round_trips() {
        for days in (-800_000..800_000).step_by(997) {
            let (y, m, d) = civil_from_days(days);
            assert_eq!(days_from_civil(y, m, d), days);
        }
        assert_eq!(
            civil(ts(2024, 2, 29, 12)),
            (2024, 2, 29, 12 * 3_600_000_000)
        );
        assert_eq!(civil(-1), (1969, 12, 31, US_PER_DAY - 1));
    }

    #[test]
    fn months_and_years_keep_the_day_and_clamp() {
        let b = ts(2024, 2, 29, 12);
        assert_eq!(add_years(b, 1), ts(2025, 2, 28, 12));
        assert_eq!(add_years(b, 4), ts(2028, 2, 29, 12));
        assert_eq!(add_years(ts(2025, 7, 1, 0), -3), ts(2022, 7, 1, 0));
        assert_eq!(add_months(ts(2024, 1, 31, 0), 1), ts(2024, 2, 29, 0));
        assert_eq!(add_months(ts(2024, 1, 31, 0), -1), ts(2023, 12, 31, 0));
        assert_eq!(add_months(ts(2024, 3, 31, 0), -13), ts(2023, 2, 28, 0));
        assert_eq!(new_year(2030), ts(2030, 1, 1, 0));
    }

    #[test]
    fn ages_whole_and_fractional() {
        let b = ts(2024, 2, 29, 12);
        for n in -3..10 {
            let a = age_at(b, n as f64, AgeUnit::Year);
            assert_eq!(completed_years(b, a), n);
            assert_eq!(completed_years(b, a - 1), n - 1);
            assert_eq!(completed_years_before(b, a), n - 1);
            assert_eq!(completed_years_before(b, a + 1), n);
        }
        // half a year is half of 365.25 days; a fraction of a month, of 365.25 / 12 days
        assert_eq!(
            age_at(b, 1.5, AgeUnit::Year),
            ts(2025, 2, 28, 12) + 15_778_800 * US_PER_SECOND
        );
        assert_eq!(
            age_at(b, 0.5, AgeUnit::Month),
            b + 1_314_900 * US_PER_SECOND
        );
        assert_eq!(age_at(b, 2.0, AgeUnit::Week), b + 14 * US_PER_DAY);
        assert_eq!(age_at(b, -0.5, AgeUnit::Day), b - 43_200 * US_PER_SECOND);
        assert_eq!(AgeUnit::parse("YEARS"), Ok(AgeUnit::Year));
        assert_eq!(AgeUnit::parse("Month"), Ok(AgeUnit::Month));
        assert!(AgeUnit::parse("fortnight").is_err());
    }

    #[test]
    fn seconds() {
        assert_eq!(to_second(1_500_000), 1_000_000);
        assert_eq!(to_second(-500_000), -1_000_000);
        assert_eq!(seconds_between(0, 3 * US_PER_SECOND), 3);
        assert_eq!(years_between(0, 31_557_600 * US_PER_SECOND), 1.0);
        assert_eq!(year_one(), -62_135_596_800 * US_PER_SECOND);
    }
}
