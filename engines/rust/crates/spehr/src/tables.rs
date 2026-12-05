//! The SPEHR data tables, the builder that fills them (`spehr.Builder`), and calendar
//! timestamps (`spehr.timestamps`).
//!
//! The builder hands out IDs in order (states 1, 2, …; events 1, 2, …) and appends rows to each
//! table in the order they are given, as the Python's builder concatenates its chunks. An
//! observation event left out ([`None`]) means: for an event, the event itself (recorded as it
//! happened); for an influence, its event's observation event (filled in by
//! [`Builder::finish`]).
//!
//! Times are in years since the record's start; [`Builder::finish`] turns them into timestamps
//! of whole seconds since 1970-01-01 (numpy's `datetime64[s]`), [`NAT`] where a time is not
//! finite.

use std::fmt;

// ---------------------------------------------------------------------------------- dates

/// numpy's "not a time" in `datetime64[s]`.
pub const NAT: i64 = i64::MIN;

/// Days per year.
const DAYS: f64 = 365.25;

/// The timestamp of `t` years after `start` (seconds since 1970): `start` plus `t · 365.25 ·
/// 86400` seconds rounded half to even, as `spehr.timestamps`; [`NAT`] if `t` is not finite.
pub fn timestamp(t: f64, start: i64) -> i64 {
    if !t.is_finite() {
        return NAT;
    }
    // the Python's np.round((t * 365.25) * 86400), then int64
    start + (t * DAYS * 86400.0).round_ties_even() as i64
}

/// [`timestamp`] of each time.
pub fn timestamps(t: &[f64], start: i64) -> Vec<i64> {
    t.iter().map(|&x| timestamp(x, start)).collect()
}

/// Days from 1970-01-01 to a date of the proleptic Gregorian calendar (H. Hinnant's
/// `days_from_civil`).
pub fn days_from_civil(y: i64, m: i64, d: i64) -> i64 {
    let y = if m <= 2 { y - 1 } else { y };
    let era = y.div_euclid(400);
    let yoe = y - era * 400;
    let mp = (m + 9) % 12;
    let doy = (153 * mp + 2) / 5 + d - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    era * 146_097 + doe - 719_468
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

/// An ISO date (and time) as seconds since 1970-01-01 00:00, as `np.datetime64(s, "s")`:
/// `YYYY`, `YYYY-MM` or `YYYY-MM-DD`, optionally followed by `T` (or a space) and `HH`, `HH:MM`
/// or `HH:MM:SS` (fractions of a second dropped); the year may have more digits and a sign;
/// surrounding blanks are ignored. Errors otherwise (numpy's other forms, such as `today`, time
/// zones or week dates, are not accepted).
pub fn parse_date(s: &str) -> Result<i64, String> {
    let err = || format!("not an ISO date: {s:?}");
    let t = s.trim();
    let (sign, body) = match t.as_bytes().first() {
        Some(b'-') => (-1, &t[1..]),
        Some(b'+') => (1, &t[1..]),
        _ => (1, t),
    };
    let digits = |x: &str| !x.is_empty() && x.bytes().all(|c| c.is_ascii_digit());
    let num = |x: &str, width: Option<usize>| -> Result<i64, String> {
        if !digits(x) || width.is_some_and(|w| x.len() != w) {
            return Err(err());
        }
        x.parse::<i64>().map_err(|_| err())
    };
    let (date, time) = match body.find(['T', ' ']) {
        Some(i) => (&body[..i], Some(&body[i + 1..])),
        None => (body, None),
    };
    let mut parts = date.split('-');
    let year_text = parts.next().ok_or_else(err)?;
    if year_text.len() < 4 {
        return Err(err());
    }
    let year = sign * num(year_text, None)?;
    let month = parts
        .next()
        .map(|x| num(x, Some(2)))
        .transpose()?
        .unwrap_or(1);
    let day = parts.next().map(|x| num(x, Some(2))).transpose()?;
    if parts.next().is_some() || !(1..=12).contains(&month) {
        return Err(err());
    }
    if day.is_none() && time.is_some() {
        return Err(err());
    }
    let day = day.unwrap_or(1);
    if !(1..=month_days(year, month)).contains(&day) {
        return Err(err());
    }
    let mut secs = 0;
    if let Some(time) = time {
        // HH[:MM[:SS[.fff]]]; the fraction is dropped (numpy truncates to whole seconds)
        let (hms, frac) = match time.split_once('.') {
            Some((a, b)) => (a, Some(b)),
            None => (time, None),
        };
        let fields: Vec<&str> = hms.split(':').collect();
        if fields.len() > 3 || frac.is_some_and(|f| fields.len() != 3 || !digits(f)) {
            return Err(err());
        }
        let limits = [24, 60, 60];
        let scale = [3600, 60, 1];
        for (i, f) in fields.iter().enumerate() {
            let v = num(f, Some(2))?;
            if v >= limits[i] {
                return Err(err());
            }
            secs += v * scale[i];
        }
    }
    Ok(days_from_civil(year, month, day) * 86_400 + secs)
}

// ---------------------------------------------------------------------------------- tables

/// A text value: fixed text, or a name made of a prefix and a key (`"P12"`).
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum Text {
    /// Fixed text.
    Fixed(&'static str),
    /// A prefix and a number, as the Python's `f"{prefix}{key}"`.
    Name(char, i64),
}

impl fmt::Display for Text {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Text::Fixed(s) => f.write_str(s),
            Text::Name(p, k) => write!(f, "{p}{k}"),
        }
    }
}

/// `States`.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct States {
    /// `State_ID`.
    pub id: Vec<i64>,
    /// `State_Type_ID`.
    pub type_id: Vec<i64>,
}

/// `Events`.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Events {
    /// `Event_ID`.
    pub id: Vec<i64>,
    /// `Event_Type_ID`.
    pub type_id: Vec<i64>,
    /// `Observation_Event_ID`: the event that recorded it.
    pub obs_event: Vec<i64>,
    /// `Event_Timestamp`: seconds since 1970, [`NAT`] for none.
    pub timestamp: Vec<i64>,
}

/// `Influences`.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Influences {
    /// `Influence_Type_ID`.
    pub type_id: Vec<i64>,
    /// `Event_ID`.
    pub event: Vec<i64>,
    /// `State_ID`.
    pub state: Vec<i64>,
    /// `Observation_Event_ID`.
    pub obs_event: Vec<i64>,
    /// `Observation_Action_ID`.
    pub obs_action: Vec<i64>,
}

/// `Memberships`.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Memberships {
    /// `Collection_State_ID`.
    pub collection: Vec<i64>,
    /// `Membership_State_ID`.
    pub membership: Vec<i64>,
    /// `Member_State_ID`.
    pub member: Vec<i64>,
    /// `Membership_Percent` (always 100).
    pub percent: Vec<f64>,
    /// `Membership_Type_ID`.
    pub type_id: Vec<i64>,
    /// `Observation_Event_ID`.
    pub obs_event: Vec<i64>,
}

/// `State_Numbers`, `State_Texts`, `Event_Numbers` or `Event_Texts`.
#[derive(Clone, Debug, PartialEq)]
pub struct Attributes<V> {
    /// `State_ID` or `Event_ID`.
    pub id: Vec<i64>,
    /// `State_Type_ID` or `Event_Type_ID`.
    pub type_id: Vec<i64>,
    /// `Attribute_Type_ID`.
    pub attribute: Vec<i64>,
    /// `Observation_Event_ID`.
    pub obs_event: Vec<i64>,
    /// `State_Number`, `State_Text`, `Event_Number` or `Event_Text`.
    pub value: Vec<V>,
}

impl<V> Default for Attributes<V> {
    fn default() -> Self {
        Attributes {
            id: Vec::new(),
            type_id: Vec::new(),
            attribute: Vec::new(),
            obs_event: Vec::new(),
            value: Vec::new(),
        }
    }
}

impl<V> Attributes<V> {
    fn push(&mut self, id: i64, type_id: i64, attribute: i64, value: V, obs: i64) {
        self.id.push(id);
        self.type_id.push(type_id);
        self.attribute.push(attribute);
        self.obs_event.push(obs);
        self.value.push(value);
    }

    /// The number of rows.
    pub fn len(&self) -> usize {
        self.id.len()
    }

    /// Whether there are none.
    pub fn is_empty(&self) -> bool {
        self.id.is_empty()
    }
}

/// The SPEHR data tables of one database.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Tables {
    /// `States`.
    pub states: States,
    /// `Events`, by `Event_ID`.
    pub events: Events,
    /// `Influences`.
    pub influences: Influences,
    /// `Memberships`.
    pub memberships: Memberships,
    /// `State_Numbers`.
    pub state_numbers: Attributes<i64>,
    /// `State_Texts`.
    pub state_texts: Attributes<Text>,
    /// `Event_Numbers`.
    pub event_numbers: Attributes<i64>,
    /// `Event_Texts`.
    pub event_texts: Attributes<Text>,
}

/// Collects the rows of the data tables (`spehr.Builder`).
#[derive(Clone, Debug, Default)]
pub struct Builder {
    tables: Tables,
    t: Vec<f64>,
}

/// An influence's observation event still to be filled from its event.
const FROM_EVENT: i64 = -1;

impl Builder {
    /// An empty builder.
    pub fn new() -> Self {
        Builder::default()
    }

    /// `k` new states of type `stype`; returns the first ID (the others follow it).
    pub fn states(&mut self, stype: i64, k: usize) -> i64 {
        let s = &mut self.tables.states;
        let first = s.id.len() as i64 + 1;
        s.id.extend(first..first + k as i64);
        s.type_id.resize(s.type_id.len() + k, stype);
        first
    }

    /// One new state of type `stype`; returns its ID.
    pub fn state(&mut self, stype: i64) -> i64 {
        self.states(stype, 1)
    }

    /// A new event of type `etype` at `t` years, recorded by event `obs` (`None`: by itself);
    /// returns its ID.
    pub fn event(&mut self, etype: i64, t: f64, obs: Option<i64>) -> i64 {
        let e = &mut self.tables.events;
        let id = e.id.len() as i64 + 1;
        e.id.push(id);
        e.type_id.push(etype);
        e.obs_event.push(obs.unwrap_or(id));
        self.t.push(t);
        id
    }

    /// The ID the next event will get.
    pub fn next_event(&self) -> i64 {
        self.tables.events.id.len() as i64 + 1
    }

    /// An influence of type `itype` of `event` on `state`, with observation action `action`,
    /// recorded by `obs` (`None`: as its event).
    pub fn influence(&mut self, itype: i64, event: i64, state: i64, action: i64, obs: Option<i64>) {
        let i = &mut self.tables.influences;
        i.type_id.push(itype);
        i.event.push(event);
        i.state.push(state);
        i.obs_event.push(obs.unwrap_or(FROM_EVENT));
        i.obs_action.push(action);
    }

    /// A membership of type `mtype`: `member` in `collection` through the state `membership`.
    pub fn membership(
        &mut self,
        mtype: i64,
        collection: i64,
        membership: i64,
        member: i64,
        obs: i64,
    ) {
        let m = &mut self.tables.memberships;
        m.collection.push(collection);
        m.membership.push(membership);
        m.member.push(member);
        m.percent.push(100.0);
        m.type_id.push(mtype);
        m.obs_event.push(obs);
    }

    /// A row of `State_Numbers`: attribute `atype` of `state` (of type `stype`).
    pub fn state_number(&mut self, state: i64, stype: i64, atype: i64, value: i64, obs: i64) {
        self.tables
            .state_numbers
            .push(state, stype, atype, value, obs);
    }

    /// A row of `State_Texts`.
    pub fn state_text(&mut self, state: i64, stype: i64, atype: i64, value: Text, obs: i64) {
        self.tables
            .state_texts
            .push(state, stype, atype, value, obs);
    }

    /// A row of `Event_Numbers`: attribute `atype` of `event` (of type `etype`).
    pub fn event_number(&mut self, event: i64, etype: i64, atype: i64, value: i64, obs: i64) {
        self.tables
            .event_numbers
            .push(event, etype, atype, value, obs);
    }

    /// A row of `Event_Texts`.
    pub fn event_text(&mut self, event: i64, etype: i64, atype: i64, value: Text, obs: i64) {
        self.tables
            .event_texts
            .push(event, etype, atype, value, obs);
    }

    /// The tables (`Builder.tables`): events' times as timestamps from `start` (seconds since
    /// 1970), and each influence without an observation event given that of its event.
    pub fn finish(self, start: i64) -> Tables {
        let mut tables = self.tables;
        tables.events.timestamp = self.t.iter().map(|&t| timestamp(t, start)).collect();
        let ev_obs = &tables.events.obs_event;
        let n = ev_obs.len() as i64;
        let inf = &mut tables.influences;
        for (o, &e) in inf.obs_event.iter_mut().zip(&inf.event) {
            if *o < 0 {
                // the Python's ev_obs[Event_ID - 1], numpy's indexing
                let i = e - 1;
                *o = ev_obs[(if i < 0 { i + n } else { i }) as usize];
            }
        }
        tables
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn dates_are_numpy_s() {
        // np.datetime64(s, "s").astype(np.int64)
        assert_eq!(parse_date("2025-01-01"), Ok(1_735_689_600));
        assert_eq!(parse_date("2025-01-01T06"), Ok(1_735_711_200));
        assert_eq!(parse_date("2025-01-01 06:30"), Ok(1_735_713_000));
        assert_eq!(parse_date("2025-01-01T06:30:15"), Ok(1_735_713_015));
        assert_eq!(parse_date("2025-01-01T06:30:15.5"), Ok(1_735_713_015));
        assert_eq!(parse_date("2025-03"), Ok(1_740_787_200));
        assert_eq!(parse_date("1999"), Ok(915_148_800));
        assert_eq!(parse_date("2000-02-29"), Ok(951_782_400));
        assert_eq!(parse_date(" 2025-01-01"), Ok(1_735_689_600));
        assert_eq!(parse_date("+2025-01-01"), Ok(1_735_689_600));
        assert_eq!(parse_date("12025-01-01"), Ok(317_305_209_600));
        assert_eq!(parse_date("0099-01-01"), Ok(-59_042_995_200));
        for bad in [
            "2025-1-1",
            "2025-01-01Z",
            "2025-01-01T24:00",
            "2025-02-29",
            "2025-13-01",
            "",
            "today",
            "2025-01-01T06:3",
            "2025T06",
            "2025-01-01T06.5",
            "2025-01-01T06:30:15.x",
        ] {
            assert!(parse_date(bad).is_err(), "{bad}");
        }
    }

    #[test]
    fn timestamps_round_half_to_even() {
        let start = parse_date("2025-01-01").unwrap();
        assert_eq!(timestamp(0.0, start), start);
        assert_eq!(timestamp(1.0, start), start + 31_557_600);
        assert_eq!(timestamp(f64::NAN, start), NAT);
        assert_eq!(timestamp(f64::INFINITY, start), NAT);
        // half a second: 0.5 s rounds to 0, 1.5 s to 2
        let s = 365.25 * 86400.0;
        assert_eq!(timestamp(0.5 / s, start), start);
        assert_eq!(timestamp(1.5 / s, start), start + 2);
        assert_eq!(timestamp(-1.0, start), start - 31_557_600);
    }

    #[test]
    fn builder_numbers_rows_and_fills_observation_events() {
        let mut b = Builder::new();
        let s = b.states(2, 3);
        assert_eq!((s, b.state(4)), (1, 4));
        let e1 = b.event(1, 0.0, None);
        let e2 = b.event(3, 1.0, Some(e1));
        assert_eq!((e1, e2, b.next_event()), (1, 2, 3));
        b.influence(7, e2, s, 4, None);
        b.influence(7, e2, s + 1, 1, Some(e2));
        b.state_text(s, 2, 1, Text::Name('P', 12), e1);
        let t = b.finish(0);
        assert_eq!(t.states.type_id, vec![2, 2, 2, 4]);
        assert_eq!(t.events.obs_event, vec![1, 1]);
        assert_eq!(t.events.timestamp, vec![0, 31_557_600]);
        assert_eq!(t.influences.obs_event, vec![1, 2]);
        assert_eq!(t.state_texts.value[0].to_string(), "P12");
    }
}
