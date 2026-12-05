//! The analysis parameters (spec section 3): the periods (`AD_Time_Intervals`) and the age
//! groups (`AD_Age_Groups`), and their default construction [Q12, Q13, Q14]. The analyses work
//! for any rows of these forms.

use super::db::Database;
use super::time::{AgeUnit, Ts, US_PER_SECOND, new_year, year_of};

/// A row of `AD_Time_Intervals`: a period [`start`, `stop`).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct TimeInterval {
    /// `ID`.
    pub id: i64,
    /// `Time_Interval`: the label.
    pub label: String,
    /// `Start_Date` (inclusive).
    pub start: Ts,
    /// `Stop_Date` (exclusive).
    pub stop: Ts,
}

/// A row of `AD_Age_Groups`: ages [`start_age`, `stop_age`).
#[derive(Clone, Debug, PartialEq)]
pub struct AgeGroup {
    /// `ID`.
    pub id: i64,
    /// `Age_Group`: the label.
    pub label: String,
    /// `Start_Age` (inclusive), fractional ages kept [Q14].
    pub start_age: f64,
    /// `Start_Age_Unit`: year, month, week or day (spec 2.4).
    pub start_unit: String,
    /// `Stop_Age` (exclusive).
    pub stop_age: f64,
    /// `Stop_Age_Unit`.
    pub stop_unit: String,
}

/// The analysis parameters: both tables.
#[derive(Clone, Debug, PartialEq)]
pub struct Params {
    /// `AD_Time_Intervals`.
    pub periods: Vec<TimeInterval>,
    /// `AD_Age_Groups`.
    pub ages: Vec<AgeGroup>,
}

impl Params {
    /// An error naming the first age unit that is not year, month, week or day [Q14].
    pub fn check(&self) -> Result<(), String> {
        for g in &self.ages {
            AgeUnit::parse(&g.start_unit)?;
            AgeUnit::parse(&g.stop_unit)?;
        }
        Ok(())
    }
}

/// The age-group schemes of the SPEHS tab (spec 3.2).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum AgeScheme {
    /// 0, 1–4, 5–9, …, 95–99, 100+ (22 groups).
    Standard,
    /// 0–4, 5–9, …, 95–99, 100+ (21 groups).
    Five,
    /// 0, 1, …, 99, 100+ (101 groups).
    Single,
}

impl AgeScheme {
    /// The scheme the tab names ("standard", "five", "single"); any other name is an error.
    pub fn parse(name: &str) -> Result<AgeScheme, String> {
        match name {
            "standard" => Ok(AgeScheme::Standard),
            "five" => Ok(AgeScheme::Five),
            "single" => Ok(AgeScheme::Single),
            _ => Err(format!(
                "unknown age groups {name:?}: expected \"standard\", \"five\" or \"single\""
            )),
        }
    }

    fn bounds(self) -> Vec<i64> {
        match self {
            AgeScheme::Standard => [0, 1].into_iter().chain((5..=100).step_by(5)).collect(),
            AgeScheme::Five => (0..=100).step_by(5).collect(),
            AgeScheme::Single => (0..=100).collect(),
        }
    }
}

/// `AD_Age_Groups` of a scheme (spec 3.2): each group from its bound to the next, the last from
/// 100 to 200; labelled "100+ Years", "⟨a⟩ Years" for a one-year group, else "⟨a⟩-⟨b − 1⟩
/// Years"; units "Year".
pub fn default_ages(scheme: AgeScheme) -> Vec<AgeGroup> {
    let b = scheme.bounds();
    (0..b.len())
        .map(|k| {
            let lo = b[k];
            let (hi, label) = match b.get(k + 1) {
                None => (200, format!("{lo}+ Years")),
                Some(&hi) if hi == lo + 1 => (hi, format!("{lo} Years")),
                Some(&hi) => (hi, format!("{lo}-{} Years", hi - 1)),
            };
            AgeGroup {
                id: k as i64 + 1,
                label,
                start_age: lo as f64,
                start_unit: "Year".to_string(),
                stop_age: hi as f64,
                stop_unit: "Year".to_string(),
            }
        })
        .collect()
}

/// A week: a period's part in a new year shorter than this is not named in its label, and a last
/// period shorter than this is folded into the one before (Sam, 2026-12-04). A record of whole
/// years of 365.25 days ends hours into a new year, such as 18:00 on 1 January 2040.
pub const WEEK: Ts = 7 * 86_400 * US_PER_SECOND;

/// The label of a period from `start` to `stop` (exclusive), as it runs [Q12]: its first
/// calendar year, or "⟨first⟩-⟨last⟩" if it runs into a later one. The last year is that of
/// its last second, unless the period has less than a [`WEEK`] in that year (Sam, 2026-12-04).
pub fn period_label(start: Ts, stop: Ts) -> String {
    let a = year_of(start);
    let mut b = year_of(stop - US_PER_SECOND);
    if b > a && stop - new_year(b) < WEEK {
        b -= 1;
    }
    if b <= a {
        a.to_string()
    } else {
        format!("{a}-{b}")
    }
}

/// `AD_Time_Intervals` by default (spec 3.1) [Q12, Q13]: calendar periods of `width` years
/// (0: one period) from the record's start to its end.
///
/// - The start t₀ is the earliest Initiate event; the end t₁ the latest event. Events without a
///   timestamp are left out (they are dropped from the analyses, spec 2.3).
/// - Periods break at 1 January of the years that are multiples of w (2020, 2025, … for w = 5)
///   that fall after t₀ and at or before t₁ (Sam, 2026-12-04); the first starts at t₀, and the
///   last stops one second after t₁, so that the record's last instant is in it (periods are
///   half-open).
/// - A last period shorter than a [`WEEK`] is folded into the one before (Sam, 2026-12-04).
/// - An error only if there is no Initiate event with a timestamp.
pub fn default_periods(db: &Database, width: u32) -> Result<Vec<TimeInterval>, String> {
    let ev = &db.events;
    let ts = |k: usize| ev.timestamp[k].map(super::time::to_second);
    let t0 = (0..ev.id.len())
        .filter(|&k| ev.type_id[k] == crate::schema::ET_INITIATE)
        .filter_map(ts)
        .min()
        .ok_or("no Initiate event with a timestamp: the periods have no start")?;
    let t1 = (0..ev.id.len()).filter_map(ts).max().unwrap_or(t0);
    let mut bounds = vec![t0];
    if width > 0 {
        let w = i64::from(width);
        // the first multiple of w after t₀'s year: its 1 January is after t₀
        let mut y = (year_of(t0).div_euclid(w) + 1) * w;
        while new_year(y) <= t1 {
            bounds.push(new_year(y));
            y += w;
        }
    }
    let end = t1 + US_PER_SECOND;
    if bounds.len() > 1 && end - bounds[bounds.len() - 1] < WEEK {
        bounds.pop();
    }
    bounds.push(end);
    Ok(bounds
        .windows(2)
        .enumerate()
        .map(|(k, w)| TimeInterval {
            id: k as i64 + 1,
            label: period_label(w[0], w[1]),
            start: w[0],
            stop: w[1],
        })
        .collect())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::analysis::time::from_civil;

    fn db_span(t0: Ts, t1: Ts) -> Database {
        let mut db = Database::from_tables(&crate::Tables::default());
        db.events.id = vec![1, 2];
        db.events.type_id = vec![1, 2];
        db.events.obs_event = vec![1, 2];
        db.events.timestamp = vec![Some(t0), Some(t1)];
        db
    }

    fn day(y: i64, m: i64, d: i64, h: i64) -> Ts {
        from_civil(y, m, d, h * 3_600_000_000)
    }

    #[test]
    fn default_ages_match_the_spec() {
        let s = default_ages(AgeScheme::Standard);
        assert_eq!(s.len(), 22);
        assert_eq!(
            (&s[0].label[..], &s[1].label[..], &s[21].label[..]),
            ("0 Years", "1-4 Years", "100+ Years")
        );
        assert_eq!((s[21].start_age, s[21].stop_age), (100.0, 200.0));
        assert_eq!(default_ages(AgeScheme::Five).len(), 21);
        assert_eq!(default_ages(AgeScheme::Five)[0].label, "0-4 Years");
        let single = default_ages(AgeScheme::Single);
        assert_eq!((single.len(), &single[2].label[..]), (101, "2 Years"));
        assert!(AgeScheme::parse("5").is_err());
    }

    #[test]
    fn default_periods_are_calendar_periods_to_the_end_of_the_record() {
        let one_s = US_PER_SECOND;
        let labels = |p: &[TimeInterval]| p.iter().map(|r| r.label.clone()).collect::<Vec<_>>();
        // truth, 5 years: the end of record at 2030-01-01 06:00, folded into 2029
        let db = db_span(day(2025, 1, 1, 0), day(2030, 1, 1, 6));
        let p = default_periods(&db, 1).unwrap();
        assert_eq!(labels(&p), ["2025", "2026", "2027", "2028", "2029"]);
        assert_eq!(p[3].stop, day(2029, 1, 1, 0));
        assert_eq!(p[4].stop, day(2030, 1, 1, 6) + one_s);
        let p = default_periods(&db, 0).unwrap();
        assert_eq!(labels(&p), ["2025-2029"]);
        let p = default_periods(&db, 5).unwrap();
        assert_eq!(labels(&p), ["2025-2029"]);
        // observed: the last visit on 2029-10-01
        let db = db_span(day(2025, 1, 1, 0), day(2029, 10, 1, 0));
        let p = default_periods(&db, 1).unwrap();
        assert_eq!((p.len(), &p[4].label[..]), (5, "2029"));
        assert_eq!(p[4].stop, day(2029, 10, 1, 0) + one_s);
        // a start in the day and the year: the first period runs from it [Q12]
        let db = db_span(day(2000, 2, 29, 6), day(2004, 6, 1, 0));
        let p = default_periods(&db, 1).unwrap();
        assert_eq!(
            (p[0].start, p[0].stop),
            (day(2000, 2, 29, 6), day(2001, 1, 1, 0))
        );
        assert_eq!(p[0].label, "2000");
        // w-year periods break at multiples of w (Sam, 2026-12-04)
        let p = default_periods(&db, 3).unwrap();
        assert_eq!(labels(&p), ["2000", "2001-2003", "2004"]);
        assert_eq!(p[1].start, day(2001, 1, 1, 0));
        let db = db_span(day(2023, 6, 1, 0), day(2035, 1, 1, 18));
        let p = default_periods(&db, 5).unwrap();
        assert_eq!(labels(&p), ["2023-2024", "2025-2029", "2030-2034"]);
        assert_eq!(p[2].stop, day(2035, 1, 1, 18) + one_s);
        // a last period of under a week is folded; of a week, kept
        let week_end = day(2030, 1, 8, 0) - one_s;
        let db = db_span(day(2025, 1, 1, 0), week_end);
        let p = default_periods(&db, 1).unwrap();
        assert_eq!((p.len(), &p[5].label[..]), (6, "2030"));
        let db = db_span(day(2025, 1, 1, 0), week_end - one_s);
        let p = default_periods(&db, 1).unwrap();
        assert_eq!((p.len(), &p[4].label[..]), (5, "2029"));
        assert_eq!(
            period_label(day(2025, 1, 1, 0), day(2030, 1, 8, 0)),
            "2025-2030"
        );
        // a span of a second still has a period [Q13]; no Initiate event is an error
        let db = db_span(day(2025, 1, 1, 0), day(2025, 1, 1, 0) + one_s);
        assert_eq!(default_periods(&db, 1).unwrap().len(), 1);
        let mut db = db_span(day(2025, 1, 1, 0), day(2026, 1, 1, 0));
        db.events.type_id = vec![2, 2];
        assert!(default_periods(&db, 1).is_err());
    }
}
