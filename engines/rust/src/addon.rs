//! The households and migration add-on (`engines/CONTRACT-households.md`): H1 households,
//! residence, moves, the event log and causes of death; H2 migration; H3 times within the
//! month.
//!
//! Every draw here comes from the *add-on stream*, a second generator, so the add-on's
//! recording (H1, H3) leaves the six Access tables byte-identical (section 1). Lives are
//! addressed by their row in `tblALives` (rows are in ascending ID).

use std::fmt::Write as _;
use std::path::Path;

use prng::Rng;

use crate::error::Error;
use crate::state::{NewLife, Sex, State, UnionKind, end_event, event};

/// Children younger than this many months move with their mother (section 2).
pub const CHILD: i64 = 180;
/// The mean, in years, of a newcomer's years above the open group's lower bound (section 2).
pub const NEWCOMER_OPEN_MEAN: f64 = 5.0;
/// The add-on stream's seed is the run's seed XOR this ("ADDONSTR", section 1).
pub const STREAM: u64 = 0x4144_444F_4E53_5452;

/// Residence (section 3).
pub const RESIDENT: u8 = 0;
/// Residence: away.
pub const AWAY: u8 = 1;
/// Entry: in the start state.
pub const INITIAL: u8 = 0;
/// Entry: born in a month of the run.
pub const BORN: u8 = 1;
/// Entry: a newcomer.
pub const NEWCOMER: u8 = 2;
/// Cause of death: none (living, or died before the run).
pub const CAUSE_NONE: u8 = 0;
/// Cause of death: other than AIDS.
pub const CAUSE_OTHER: u8 = 1;
/// Cause of death: AIDS.
pub const CAUSE_AIDS: u8 = 2;

/// Event kinds (section 7).
pub mod kind {
    /// Out-migration.
    pub const OUT: u8 = 1;
    /// Return.
    pub const RETURN: u8 = 2;
    /// Newcomer.
    pub const NEWCOMER: u8 = 3;
    /// Death.
    pub const DEATH: u8 = 4;
    /// Wedding.
    pub const WEDDING: u8 = 5;
    /// Affair.
    pub const AFFAIR: u8 = 6;
    /// Separation.
    pub const SEPARATION: u8 = 7;
    /// Conception.
    pub const CONCEPTION: u8 = 8;
    /// Miscarriage.
    pub const MISCARRIAGE: u8 = 9;
    /// Birth.
    pub const BIRTH: u8 = 10;
    /// HIV transmission.
    pub const TRANSMISSION: u8 = 11;
    /// Random infection.
    pub const RANDOM_INFECTION: u8 = 12;
}

/// The stage in which a month's event is dated (section 7, H3); `deaths_first` is A1.
fn stage(k: u8, deaths_first: bool) -> u8 {
    match k {
        kind::OUT | kind::RETURN | kind::NEWCOMER => 1,
        kind::DEATH if deaths_first => 2,
        // conceptions and infections before weddings and affairs (revised 2026-12-04): an
        // affair that becomes a marriage ends at the wedding, and the month's acts are in
        // unions formed before the month
        kind::CONCEPTION | kind::TRANSMISSION | kind::RANDOM_INFECTION => 3,
        kind::WEDDING | kind::AFFAIR => 4,
        kind::SEPARATION => 5,
        _ => 6, // deaths without A1, births and miscarriages
    }
}

/// Migration rates (H2, section 2): per resident person-year by sex (0 women, 1 men) and age
/// group of `width` whole years, the last group open.
#[derive(Clone, Debug, PartialEq)]
pub struct Migration {
    /// The groups' width in years.
    pub width: i64,
    /// Out-migration rates.
    pub out: [Vec<f64>; 2],
    /// In-migration rates.
    pub inr: [Vec<f64>; 2],
}

impl Migration {
    /// Reads `sex, age, out, in` (section 9): sex 0 or 1, ages 0, w, 2w, … in years.
    pub fn load(path: &Path) -> Result<Migration, Error> {
        let bytes = crate::csv::read_file(path).map_err(|source| Error::Io {
            path: path.to_path_buf(),
            source,
        })?;
        let text = String::from_utf8(bytes).map_err(|_| Error::Input {
            path: path.to_path_buf(),
            line: None,
            message: "is not UTF-8 text".into(),
        })?;
        let bad = |line: usize, what: &str| Error::Input {
            path: path.to_path_buf(),
            line: Some(line),
            message: what.to_string(),
        };
        let mut lines = text.lines().enumerate();
        let header = lines.next().map(|(_, h)| h.trim()).unwrap_or("");
        if header.trim_start_matches('\u{feff}') != "sex,age,out,in" {
            return Err(bad(1, "the header must be sex,age,out,in"));
        }
        let mut rows: [Vec<(i64, f64, f64)>; 2] = [Vec::new(), Vec::new()];
        for (i, line) in lines {
            let line = line.trim();
            if line.is_empty() {
                continue;
            }
            let f: Vec<&str> = line.split(',').map(str::trim).collect();
            if f.len() != 4 {
                return Err(bad(i + 1, "expected 4 columns"));
            }
            let sex: usize = f[0].parse().map_err(|_| bad(i + 1, "sex must be 0 or 1"))?;
            let age: i64 = f[1]
                .parse()
                .map_err(|_| bad(i + 1, "age must be whole years"))?;
            let out: f64 = f[2]
                .parse()
                .map_err(|_| bad(i + 1, "out is not a number"))?;
            let inr: f64 = f[3].parse().map_err(|_| bad(i + 1, "in is not a number"))?;
            if sex > 1 {
                return Err(bad(i + 1, "sex must be 0 or 1"));
            }
            if !(out.is_finite() && inr.is_finite() && out >= 0.0 && inr >= 0.0) {
                return Err(bad(i + 1, "rates must be finite and not negative"));
            }
            rows[sex].push((age, out, inr));
        }
        let ages: Vec<i64> = rows[0].iter().map(|r| r.0).collect();
        if ages.len() < 2 || rows[1].iter().map(|r| r.0).ne(ages.iter().copied()) {
            return Err(bad(1, "both sexes need the same ages, at least two groups"));
        }
        let width = ages[1] - ages[0];
        let even = ages.iter().enumerate().all(|(g, &a)| a == g as i64 * width);
        if width < 1 || !even {
            return Err(bad(1, "ages must be 0, w, 2w, … with w ≥ 1 whole years"));
        }
        let col = |s: usize, pick: fn(&(i64, f64, f64)) -> f64| rows[s].iter().map(pick).collect();
        Ok(Migration {
            width,
            out: [col(0, |r| r.1), col(1, |r| r.1)],
            inr: [col(0, |r| r.2), col(1, |r| r.2)],
        })
    }

    /// `mg(a)`: the group of a life aged `a` months.
    pub fn group(&self, age_months: i64) -> usize {
        let g = age_months.div_euclid(12 * self.width).max(0) as usize;
        g.min(self.out[0].len() - 1)
    }

    /// Every rate 0.
    pub fn zero(width: i64, groups: usize) -> Migration {
        Migration {
            width,
            out: [vec![0.0; groups], vec![0.0; groups]],
            inr: [vec![0.0; groups], vec![0.0; groups]],
        }
    }
}

/// A household (section 3).
#[derive(Clone, Debug, PartialEq)]
pub struct Household {
    /// Its place on an HDSS route, in `[0, 1)`.
    pub place: f64,
    /// The event that created it (0 for the start).
    pub start_event: u64,
    /// The month of that event.
    pub start_month: i64,
    /// The event that emptied it (0 while it has members).
    pub end_event: u64,
    /// The month of that event (0 while it has members).
    pub end_month: i64,
    /// Living residents.
    pub size: u32,
    last: f64,
}

/// A change of household (section 3); households are numbered from 1, 0 for none.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Move {
    /// The event.
    pub event: u64,
    /// The life's ID.
    pub life: i64,
    /// From.
    pub from: u32,
    /// To.
    pub to: u32,
}

/// An event of the log (section 7). IDs of lives, unions and pregnancies; 0 for none.
#[derive(Clone, Debug, PartialEq)]
pub struct Event {
    /// Its number, from 1.
    pub id: u64,
    /// The month.
    pub month: i64,
    /// The time within the month (H3), in months; NaN without H3.
    pub time: f64,
    /// The kind ([`kind`]).
    pub kind: u8,
    /// The life.
    pub life: i64,
    /// The other life.
    pub other: i64,
    /// The union.
    pub union: i64,
    /// The pregnancy.
    pub pregnancy: i64,
    /// The household joined or left.
    pub household: u32,
}

/// The add-on's state.
#[derive(Clone, Debug)]
pub struct AddOn {
    rng: Rng,
    times: bool,
    /// A1 (`deaths_first`): deaths are dated with the month's first stage, not its last (H3).
    deaths_first: bool,
    /// Per life row: [`RESIDENT`] or [`AWAY`].
    pub status: Vec<u8>,
    /// Per life row: household, 0 for none.
    pub hh: Vec<u32>,
    /// Per life row: the household left at the last out-migration or death, 0 for none.
    pub home: Vec<u32>,
    /// Per life row: [`INITIAL`], [`BORN`] or [`NEWCOMER`].
    pub entry: Vec<u8>,
    /// Per life row: [`CAUSE_NONE`], [`CAUSE_OTHER`] or [`CAUSE_AIDS`].
    pub cause: Vec<u8>,
    last: Vec<f64>,
    /// Households, number `n` at index `n − 1`.
    pub households: Vec<Household>,
    /// Moves, in order.
    pub moves: Vec<Move>,
    /// The event log.
    pub events: Vec<Event>,
    /// For each event of the current month (from `month_start`): the people and households
    /// whose times it must follow (H3).
    month_start: usize,
    involved: Vec<(Vec<usize>, Vec<u32>)>,
}

/// The start's replay (section 4.1): scratch households, numbered from 1 in order of creation.
struct Replay {
    /// Per life row: its scratch household, 0 for none.
    hh: Vec<u32>,
    /// Per life row: born and not yet dead, at this point of the history.
    present: Vec<bool>,
    /// Per scratch household: its members.
    size: Vec<u32>,
}

impl Replay {
    fn new_household(&mut self) -> u32 {
        self.size.push(0);
        self.size.len() as u32
    }

    /// `move(p, to)` (section 3), recording nothing.
    fn move_to(&mut self, p: usize, to: u32) {
        let from = self.hh[p];
        if from == to {
            return;
        }
        if from != 0 {
            self.size[from as usize - 1] -= 1;
        }
        if to != 0 {
            self.size[to as usize - 1] += 1;
        }
        self.hh[p] = to;
    }
}

impl AddOn {
    /// The add-on for a run with `seed`, its households formed from `state` at `t0` (section 4);
    /// `times` is H3, `deaths_first` the model's A1.
    pub(crate) fn new(state: &State, seed: u64, times: bool, deaths_first: bool, t0: i64) -> AddOn {
        let n = state.tables.lives.len();
        let mut a = AddOn {
            rng: Rng::new(seed ^ STREAM),
            times,
            deaths_first,
            status: vec![RESIDENT; n],
            hh: vec![0; n],
            home: vec![0; n],
            entry: vec![INITIAL; n],
            cause: vec![CAUSE_NONE; n],
            last: vec![f64::NEG_INFINITY; n],
            households: Vec::new(),
            moves: Vec::new(),
            events: Vec::new(),
            month_start: 0,
            involved: Vec::new(),
        };
        a.start(state, t0);
        a
    }

    /// The add-on stream's draws so far.
    pub fn draws(&self) -> u64 {
        self.rng.draws()
    }

    /// Whether the life at row `p` is away.
    pub fn away(&self, p: usize) -> bool {
        self.status.get(p) == Some(&AWAY)
    }

    /// Section 4: the households that the month's rules (5.3) would have made over the history
    /// in the tables (4.1), then numbered and placed (4.2).
    fn start(&mut self, state: &State, t0: i64) {
        let t = &state.tables;
        let (lives, unions) = (&t.lives, &t.unions);
        let (male, female) = (&state.ix.union_male, &state.ix.union_female);
        let n = lives.len();
        let mothers: Vec<Option<usize>> = (0..n).map(|p| state.parents(p).0).collect();
        // each mother's children and each man's marriages, in ascending ID
        let mut children: Vec<Vec<usize>> = vec![Vec::new(); n];
        for (c, m) in mothers.iter().enumerate() {
            if let Some(m) = *m {
                children[m].push(c);
            }
        }
        let mut marriages: Vec<Vec<usize>> = vec![Vec::new(); n];
        // the history, in ascending (month, kind, row); rows ascend with the ID
        const WEDDING: u8 = 0;
        const SEPARATION: u8 = 1;
        const DEATH: u8 = 2;
        const BIRTH: u8 = 3;
        let mut history: Vec<(i64, u8, usize)> = Vec::new();
        for (u, r) in unions.iter().enumerate() {
            if r.kind != UnionKind::Marriage {
                continue;
            }
            marriages[male[u]].push(u);
            history.push((r.dou, WEDDING, u));
            if let (Some(dos), Some(end_event::SEPARATED)) = (r.dos, r.end_event) {
                history.push((dos, SEPARATION, u));
            }
        }
        for (p, r) in lives.iter().enumerate() {
            history.push((r.dob, BIRTH, p));
            if let Some(dod) = r.dod {
                history.push((dod, DEATH, p));
            }
        }
        history.sort_unstable();

        let mut r = Replay {
            hh: vec![0; n],
            present: vec![false; n],
            size: Vec::new(),
        };
        let kids = |r: &Replay, w: usize, month: i64| -> Vec<usize> {
            children[w]
                .iter()
                .copied()
                .filter(|&c| r.present[c] && r.hh[c] == r.hh[w] && month - lives[c].dob < CHILD)
                .collect()
        };
        for (month, what, x) in history {
            match what {
                WEDDING => {
                    let (w, h) = (female[x], male[x]);
                    if !(r.present[w] && r.present[h]) {
                        continue;
                    }
                    let moving = kids(&r, w, month);
                    let first = !marriages[h].iter().any(|&o| {
                        (unions[o].dou, o) < (unions[x].dou, x)
                            && unions[o].dos.is_none_or(|dos| dos >= month)
                    });
                    if first {
                        let new = r.new_household();
                        r.move_to(h, new);
                    }
                    let dest = r.hh[h];
                    r.move_to(w, dest);
                    for k in moving {
                        r.move_to(k, dest);
                    }
                }
                SEPARATION => {
                    let (w, h) = (female[x], male[x]);
                    if r.present[w] && r.present[h] && r.hh[w] == r.hh[h] {
                        let moving = kids(&r, w, month);
                        let new = r.new_household();
                        r.move_to(w, new);
                        for k in moving {
                            r.move_to(k, new);
                        }
                    }
                }
                DEATH => {
                    if r.present[x] {
                        r.move_to(x, 0);
                        r.present[x] = false;
                    }
                }
                _ => {
                    r.present[x] = true;
                    let dest = match mothers[x].filter(|&m| r.present[m]) {
                        Some(m) => r.hh[m],
                        // no mother in the tables: as a newcomer (5.2), by its age at `t0`
                        None => {
                            let list: Vec<u32> = (1..=r.size.len() as u32)
                                .filter(|&h| r.size[h as usize - 1] > 0)
                                .collect();
                            if t0 - lives[x].dob < CHILD && !list.is_empty() {
                                list[(self.rng.uniform() * list.len() as f64) as usize]
                            } else {
                                r.new_household()
                            }
                        }
                    };
                    r.move_to(x, dest);
                }
            }
        }

        // 4.2: the scratch households with a living member, in order, are the households
        let mut members = vec![0u32; r.size.len()];
        for &p in &state.ix.living {
            members[r.hh[p] as usize - 1] += 1;
        }
        let mut number = vec![0u32; r.size.len()];
        for (scratch, &size) in members.iter().enumerate() {
            if size > 0 {
                let place = self.rng.uniform();
                number[scratch] = self.new_household(place, 0, t0);
                self.households[number[scratch] as usize - 1].size = size;
            }
        }
        for &p in &state.ix.living {
            self.hh[p] = number[r.hh[p] as usize - 1];
        }
    }

    fn new_household(&mut self, place: f64, event: u64, month: i64) -> u32 {
        self.households.push(Household {
            place,
            start_event: event,
            start_month: month,
            end_event: 0,
            end_month: 0,
            size: 0,
            last: f64::NEG_INFINITY,
        });
        self.households.len() as u32
    }

    /// Grows the per-life vectors to `n` rows (new lives are born residents until a hook says
    /// otherwise).
    fn cover(&mut self, n: usize) {
        while self.status.len() < n {
            self.status.push(RESIDENT);
            self.hh.push(0);
            self.home.push(0);
            self.entry.push(BORN);
            self.cause.push(CAUSE_NONE);
            self.last.push(f64::NEG_INFINITY);
        }
    }

    /// Logs an event; its people are `people` (rows) for now.
    #[allow(clippy::too_many_arguments)]
    fn log(
        &mut self,
        month: i64,
        kind: u8,
        life: i64,
        other: i64,
        union: i64,
        pregnancy: i64,
        people: Vec<usize>,
    ) -> u64 {
        let id = self.events.len() as u64 + 1;
        self.events.push(Event {
            id,
            month,
            time: f64::NAN,
            kind,
            life,
            other,
            union,
            pregnancy,
            household: 0,
        });
        self.involved.push((people, Vec::new()));
        id
    }

    fn involve_household(&mut self, h: u32) {
        if h != 0
            && let Some(last) = self.involved.last_mut()
        {
            last.1.push(h);
        }
    }

    /// `move(p, to, e)` (section 3), as part of the last logged event.
    fn move_to(&mut self, state: &State, p: usize, to: u32, event: u64, month: i64) {
        let from = self.hh[p];
        if from == to {
            return;
        }
        if from != 0 {
            let h = &mut self.households[from as usize - 1];
            h.size -= 1;
            if h.size == 0 {
                h.end_event = event;
                h.end_month = month;
            }
        }
        if to != 0 {
            self.households[to as usize - 1].size += 1;
        }
        self.hh[p] = to;
        self.moves.push(Move {
            event,
            life: state.tables.lives[p].id,
            from,
            to,
        });
        if let Some(last) = self.involved.last_mut() {
            if !last.0.contains(&p) {
                last.0.push(p);
            }
            last.1.extend([from, to].into_iter().filter(|&h| h != 0));
        }
    }

    /// `kids(f, h, t)` (section 3).
    fn kids(&self, state: &State, f: usize, h: u32, t: i64) -> Vec<usize> {
        if h == 0 {
            return Vec::new();
        }
        state
            .ix
            .living
            .iter()
            .copied()
            .filter(|&c| {
                self.status[c] == RESIDENT
                    && self.hh[c] == h
                    && t - state.tables.lives[c].dob < CHILD
                    && state.parents(c).0 == Some(f)
            })
            .collect()
    }

    /// A household chosen uniformly from those with a member (one draw), or a new one (one
    /// draw for its place) if there is none.
    fn any_household(&mut self, event: u64, month: i64) -> u32 {
        let list: Vec<u32> = (1..=self.households.len() as u32)
            .filter(|&h| self.households[h as usize - 1].size > 0)
            .collect();
        let u = self.rng.uniform();
        if list.is_empty() {
            self.new_household(u, event, month)
        } else {
            list[(u * list.len() as f64) as usize]
        }
    }

    fn id(state: &State, p: usize) -> i64 {
        state.tables.lives[p].id
    }

    // ------------------------------------------------------------------ 5.3 hooks

    /// A marriage formed at union row `u` (5.3, wedding).
    pub(crate) fn wedding(&mut self, state: &State, u: usize, t: i64) {
        let (w, h) = (state.ix.union_female[u], state.ix.union_male[u]);
        let kids = self.kids(state, w, self.hh[w], t);
        let first = !state.ix.open.iter().any(|&x| {
            x != u
                && x < u
                && state.ix.union_male[x] == h
                && state.tables.unions[x].kind == UnionKind::Marriage
                && state.tables.unions[x].dos.is_none()
        });
        let e = self.log(
            t,
            kind::WEDDING,
            Self::id(state, w),
            Self::id(state, h),
            state.tables.unions[u].id,
            0,
            vec![w, h],
        );
        let dest = if first {
            let place = if self.hh[h] != 0 {
                self.households[self.hh[h] as usize - 1].place
            } else {
                self.rng.uniform()
            };
            let new = self.new_household(place, e, t);
            self.move_to(state, h, new, e, t);
            new
        } else {
            self.hh[h]
        };
        self.move_to(state, w, dest, e, t);
        for k in kids {
            self.move_to(state, k, dest, e, t);
        }
        self.events[e as usize - 1].household = dest;
    }

    /// An affair formed at union row `u`.
    pub(crate) fn affair(&mut self, state: &State, u: usize, t: i64) {
        let (w, h) = (state.ix.union_female[u], state.ix.union_male[u]);
        self.log(
            t,
            kind::AFFAIR,
            Self::id(state, w),
            Self::id(state, h),
            state.tables.unions[u].id,
            0,
            vec![w, h],
        );
    }

    /// The union at row `u` separated (5.3, separation).
    pub(crate) fn separation(&mut self, state: &State, u: usize, t: i64) {
        let (w, h) = (state.ix.union_female[u], state.ix.union_male[u]);
        let lives = &state.tables.lives;
        let e = self.log(
            t,
            kind::SEPARATION,
            Self::id(state, w),
            Self::id(state, h),
            state.tables.unions[u].id,
            0,
            vec![w, h],
        );
        let together = state.tables.unions[u].kind == UnionKind::Marriage
            && lives[w].dod.is_none()
            && lives[h].dod.is_none()
            && self.status[w] == RESIDENT
            && self.status[h] == RESIDENT
            && self.hh[w] != 0
            && self.hh[w] == self.hh[h];
        if together {
            let kids = self.kids(state, w, self.hh[w], t);
            let place = self.households[self.hh[w] as usize - 1].place;
            let new = self.new_household(place, e, t);
            self.move_to(state, w, new, e, t);
            for k in kids {
                self.move_to(state, k, new, e, t);
            }
            // section 8: a separation's `household` column stays 0
        }
    }

    /// The life at row `p` died, with these partners (rows) of the unions its death ends.
    pub(crate) fn death(
        &mut self,
        state: &State,
        p: usize,
        partners: Vec<usize>,
        cause: u8,
        t: i64,
    ) {
        self.cause[p] = cause;
        let mut people = vec![p];
        people.extend(partners);
        let e = self.log(t, kind::DEATH, Self::id(state, p), 0, 0, 0, people);
        let h = self.hh[p];
        if h != 0 {
            self.home[p] = h;
            self.move_to(state, p, 0, e, t);
            self.events[e as usize - 1].household = h;
        }
    }

    /// A newborn at row `c` (5.3, birth).
    pub(crate) fn birth(&mut self, state: &State, c: usize, t: i64) {
        self.cover(state.tables.lives.len());
        self.entry[c] = BORN;
        let (mother, father) = state.parents(c);
        let Some(m) = mother else {
            // 8.5.7 makes a newborn only through its mother's union
            self.log(t, kind::BIRTH, Self::id(state, c), 0, 0, 0, vec![c]);
            return;
        };
        let pregnancy = state.tables.lives[c].pregnancy.unwrap_or(0);
        let e = self.log(
            t,
            kind::BIRTH,
            Self::id(state, c),
            Self::id(state, m),
            0,
            pregnancy,
            vec![c, m],
        );
        let lives = &state.tables.lives;
        if self.status[m] == AWAY {
            self.status[c] = AWAY;
            self.home[c] = self.home[m];
            return;
        }
        self.status[c] = RESIDENT;
        // the mother is always living here: only living women deliver (CONTRACT-v0.0.md 8.5.6;
        // the dead leave `ix.living` at their death), so the branches after the first are
        // never reached
        let dest = if lives[m].dod.is_none() {
            self.hh[m]
        } else if self.home[m] != 0 && self.households[self.home[m] as usize - 1].size > 0 {
            self.home[m]
        } else if let Some(f) = father
            .filter(|&f| lives[f].dod.is_none() && self.status[f] == RESIDENT && self.hh[f] != 0)
        {
            self.hh[f]
        } else {
            self.any_household(e, t)
        };
        self.move_to(state, c, dest, e, t);
        self.events[e as usize - 1].household = dest;
    }

    /// A conception: the fertility event at row `ev` (code 2 or 3).
    pub(crate) fn conception(&mut self, state: &State, ev: usize, t: i64) {
        let r = &state.tables.events[ev];
        let w = state
            .tables
            .lives
            .binary_search_by_key(&r.female, |l| l.id)
            .ok();
        let u = r.union.and_then(|id| state.union_index(id));
        let h = u.map(|u| state.ix.union_male[u]);
        let mut people: Vec<usize> = w.into_iter().collect();
        people.extend(h);
        self.log(
            t,
            kind::CONCEPTION,
            r.female,
            h.map_or(0, |h| Self::id(state, h)),
            r.union.unwrap_or(0),
            0,
            people,
        );
    }

    /// A miscarriage: the pregnancy at row `i` (end type 0).
    pub(crate) fn miscarriage(&mut self, state: &State, i: usize, t: i64) {
        let r = &state.tables.pregnancies[i];
        let female = r.female.unwrap_or(0);
        let w = state
            .tables
            .lives
            .binary_search_by_key(&female, |l| l.id)
            .ok();
        self.log(
            t,
            kind::MISCARRIAGE,
            female,
            0,
            r.union.unwrap_or(0),
            r.id,
            w.into_iter().collect(),
        );
    }

    /// A transmission: the `tblAHIVInfections` row `i`.
    pub(crate) fn transmission(&mut self, state: &State, i: usize, t: i64) {
        let r = &state.tables.hiv[i];
        let (life, by) = (r.life.unwrap_or(0), r.infected_by.unwrap_or(0));
        let find = |id: i64| state.tables.lives.binary_search_by_key(&id, |l| l.id).ok();
        let people = find(life).into_iter().chain(find(by)).collect();
        self.log(t, kind::TRANSMISSION, life, by, 0, 0, people);
    }

    /// A random infection of the life at row `p`.
    pub(crate) fn random_infection(&mut self, state: &State, p: usize, t: i64) {
        self.log(
            t,
            kind::RANDOM_INFECTION,
            Self::id(state, p),
            0,
            0,
            0,
            vec![p],
        );
    }

    // ------------------------------------------------------------------ 5.2 migration

    /// Migration in month `t` (5.2): departures, then arrivals.
    pub(crate) fn migrate(
        &mut self,
        state: &mut State,
        mig: &Migration,
        t: i64,
    ) -> Result<(), Error> {
        self.cover(state.tables.lives.len());
        let cell = |state: &State, p: usize| {
            let life = &state.tables.lives[p];
            (sex_index(life.sex), mig.group(t - life.dob))
        };
        // out
        let living: Vec<usize> = state.ix.living.clone();
        for &p in &living {
            if self.status[p] != RESIDENT || state.tables.lives[p].dob >= t {
                continue;
            }
            let (s, g) = cell(state, p);
            let u = self.rng.uniform();
            if u < 1.0 - (-mig.out[s][g] / 12.0).exp() {
                let h = self.hh[p];
                let e = self.log(t, kind::OUT, Self::id(state, p), 0, 0, 0, vec![p]);
                self.home[p] = h;
                self.status[p] = AWAY;
                self.move_to(state, p, 0, e, t);
                self.events[e as usize - 1].household = h;
            }
        }
        // in
        let groups = mig.out[0].len();
        let mut n = [vec![0u64; groups], vec![0u64; groups]];
        for &p in &state.ix.living {
            if self.status[p] == RESIDENT && state.tables.lives[p].dob < t {
                let (s, g) = cell(state, p);
                n[s][g] += 1;
            }
        }
        for s in 0..2 {
            for g in 0..groups {
                let k = poisson(&mut self.rng, mig.inr[s][g] * n[s][g] as f64 / 12.0);
                if k == 0 {
                    continue;
                }
                let mut pool: Vec<usize> = state
                    .ix
                    .living
                    .iter()
                    .copied()
                    .filter(|&p| {
                        self.status[p] == AWAY
                            && state.tables.lives[p].dob < t
                            && cell(state, p) == (s, g)
                    })
                    .collect();
                let back = (k as usize).min(pool.len());
                for _ in 0..back {
                    let j = (self.rng.uniform() * pool.len() as f64) as usize;
                    let p = pool.remove(j);
                    self.come_back(state, p, t);
                }
                for _ in back..k as usize {
                    self.newcomer(state, mig, s, g, t)?;
                }
            }
        }
        Ok(())
    }

    /// A return (5.2 step 2).
    fn come_back(&mut self, state: &State, p: usize, t: i64) {
        let home = self.home[p];
        let e = self.log(t, kind::RETURN, Self::id(state, p), 0, 0, 0, vec![p]);
        self.involve_household(home);
        self.status[p] = RESIDENT;
        let lives = &state.tables.lives;
        let mother = state.parents(p).0;
        let dest = if home != 0 && self.households[home as usize - 1].size > 0 {
            home
        } else if let Some(m) = mother
            .filter(|&m| lives[m].dod.is_none() && self.status[m] == RESIDENT && self.hh[m] != 0)
        {
            self.hh[m]
        } else {
            let place = if home != 0 {
                self.households[home as usize - 1].place
            } else {
                self.rng.uniform()
            };
            self.new_household(place, e, t)
        };
        self.move_to(state, p, dest, e, t);
        self.events[e as usize - 1].household = dest;
    }

    /// A newcomer of sex `s` in group `g` (5.2 step 3).
    fn newcomer(
        &mut self,
        state: &mut State,
        mig: &Migration,
        s: usize,
        g: usize,
        t: i64,
    ) -> Result<(), Error> {
        let groups = mig.out[0].len();
        let (w, lower) = (mig.width as f64, g as f64 * mig.width as f64);
        let u = self.rng.uniform();
        let age = if g + 1 < groups {
            lower + u * w
        } else {
            lower - NEWCOMER_OPEN_MEAN * (1.0 - u).ln()
        };
        let dob = t - ((12.0 * age).floor() as i64).max(1);
        let sex_drive = crate::prob::sex_drive(self.rng.uniform());
        let sex = if s == 0 { Sex::Female } else { Sex::Male };
        let c = state.append_life(NewLife {
            sex,
            pregnancy: 0,
            dob,
            doi: None,
            sex_drive,
            original: false,
        })?;
        if sex == Sex::Female {
            state.append_event(None, c, event::START, t, false)?;
        }
        self.cover(state.tables.lives.len());
        self.entry[c] = NEWCOMER;
        self.status[c] = RESIDENT;
        let e = self.log(
            t,
            kind::NEWCOMER,
            state.tables.lives[c].id,
            0,
            0,
            0,
            vec![c],
        );
        let child = t - dob < CHILD && self.households.iter().any(|h| h.size > 0);
        let dest = if child {
            self.any_household(e, t)
        } else {
            let place = self.rng.uniform();
            self.new_household(place, e, t)
        };
        self.move_to(state, c, dest, e, t);
        self.events[e as usize - 1].household = dest;
        Ok(())
    }

    // ------------------------------------------------------------------ 7, H3

    /// The end of month `t`: dates its events (H3), then starts the next month's list.
    pub(crate) fn end_month(&mut self, t: i64) {
        if self.times {
            let end = (t + 1) as f64;
            // dated by stage, then in order (section 7): conceptions and transmissions come
            // from the month's coital acts, in unions formed before the month, so they precede
            // its weddings and affairs (an affair ends at its wedding), separations and deaths
            let mut order: Vec<usize> = (0..self.involved.len()).collect();
            let first = self.deaths_first;
            order.sort_by_key(|&k| stage(self.events[self.month_start + k].kind, first));
            for k in order {
                let (people, houses) = &self.involved[k];
                let mut lo = t as f64;
                for &p in people {
                    lo = lo.max(self.last[p]);
                }
                for &h in houses {
                    lo = lo.max(self.households[h as usize - 1].last);
                }
                lo = lo.min(end - 1e-9);
                let time = lo + self.rng.uniform() * (end - lo);
                for &p in &self.involved[k].0 {
                    self.last[p] = time;
                }
                for &h in &self.involved[k].1 {
                    self.households[h as usize - 1].last = time;
                }
                self.events[self.month_start + k].time = time;
            }
        }
        self.involved.clear();
        self.month_start = self.events.len();
    }

    // ------------------------------------------------------------------ 8, output

    /// Writes `addon_lives.csv`, `households.csv`, `moves.csv` and `events.csv` (section 8).
    pub fn write(&self, state: &State, dir: &Path) -> Result<(), Error> {
        let io = |name: &str, source: std::io::Error| Error::Io {
            path: dir.join(name),
            source,
        };
        let mut s = String::from("lngID,status,hh,home,entry,cause\n");
        for (p, life) in state.tables.lives.iter().enumerate() {
            let _ = writeln!(
                s,
                "{},{},{},{},{},{}",
                life.id,
                self.status.get(p).copied().unwrap_or(RESIDENT),
                self.hh.get(p).copied().unwrap_or(0),
                self.home.get(p).copied().unwrap_or(0),
                self.entry.get(p).copied().unwrap_or(BORN),
                self.cause.get(p).copied().unwrap_or(CAUSE_NONE)
            );
        }
        std::fs::write(dir.join("addon_lives.csv"), s).map_err(|e| io("addon_lives.csv", e))?;
        let mut s = String::from("id,place,start_event,start_month,end_event,end_month,size\n");
        for (i, h) in self.households.iter().enumerate() {
            let _ = writeln!(
                s,
                "{},{},{},{},{},{},{}",
                i + 1,
                py_repr(h.place),
                h.start_event,
                h.start_month,
                h.end_event,
                h.end_month,
                h.size
            );
        }
        std::fs::write(dir.join("households.csv"), s).map_err(|e| io("households.csv", e))?;
        let mut s = String::from("event,life,from,to\n");
        for m in &self.moves {
            let _ = writeln!(s, "{},{},{},{}", m.event, m.life, m.from, m.to);
        }
        std::fs::write(dir.join("moves.csv"), s).map_err(|e| io("moves.csv", e))?;
        let mut s = String::from("id,month,time,kind,life,other,union,pregnancy,household\n");
        for e in &self.events {
            let time = if e.time.is_nan() {
                String::new()
            } else {
                py_repr(e.time)
            };
            let _ = writeln!(
                s,
                "{},{},{},{},{},{},{},{},{}",
                e.id, e.month, time, e.kind, e.life, e.other, e.union, e.pregnancy, e.household
            );
        }
        std::fs::write(dir.join("events.csv"), s).map_err(|e| io("events.csv", e))?;
        Ok(())
    }

    /// Section 10.2's invariants, as a description of the first that fails.
    pub fn check(&self, state: &State) -> Result<(), String> {
        let lives = &state.tables.lives;
        let mut size = vec![0u32; self.households.len()];
        for (p, life) in lives.iter().enumerate() {
            let living_resident = life.dod.is_none() && self.status[p] == RESIDENT;
            if living_resident != (self.hh[p] != 0) {
                return Err(format!(
                    "life {}: household {} but living resident {living_resident}",
                    life.id, self.hh[p]
                ));
            }
            if self.hh[p] != 0 {
                size[self.hh[p] as usize - 1] += 1;
            }
        }
        for (i, h) in self.households.iter().enumerate() {
            if h.size != size[i] {
                return Err(format!(
                    "household {}: size {} but {} members",
                    i + 1,
                    h.size,
                    size[i]
                ));
            }
            if h.size > 0 && h.end_event != 0 {
                return Err(format!("household {} has members but has ended", i + 1));
            }
        }
        Ok(())
    }
}

/// The sex index of section 2: 0 women, 1 men.
fn sex_index(s: Sex) -> usize {
    match s {
        Sex::Female => 0,
        Sex::Male => 1,
    }
}

/// `Poisson(m)` (5.4): inversion below 30, else the sum of `ceil(m / 29)` equal parts.
pub fn poisson(rng: &mut Rng, m: f64) -> u64 {
    if m.is_nan() || m <= 0.0 {
        return 0;
    }
    if m >= 30.0 {
        let j = (m / 29.0).ceil();
        return (0..j as u64).map(|_| poisson(rng, m / j)).sum();
    }
    let u = rng.uniform();
    let mut k = 0u64;
    let mut p = (-m).exp();
    let mut c = p;
    while u >= c && p > 0.0 {
        k += 1;
        p = p * m / k as f64;
        c += p;
    }
    k
}

/// A double as Python's `repr` writes it: the shortest digits that read back, positional for
/// decimal exponents −4 to 15, else scientific with a two-digit exponent (`1e-05`, `1.5e+16`);
/// a whole number keeps `.0`.
pub fn py_repr(x: f64) -> String {
    if x.is_nan() {
        return "nan".into();
    }
    if x.is_infinite() {
        return if x > 0.0 { "inf".into() } else { "-inf".into() };
    }
    if x == 0.0 {
        return if x.is_sign_negative() {
            "-0.0".into()
        } else {
            "0.0".into()
        };
    }
    let sci = format!("{:e}", x); // shortest round-trip digits, e.g. "-1.2345e-5"
    let (mant, exp) = sci.split_once('e').expect("LowerExp has an exponent");
    let exp: i32 = exp.parse().expect("LowerExp's exponent is an integer");
    let (sign, mant) = match mant.strip_prefix('-') {
        Some(m) => ("-", m),
        None => ("", mant),
    };
    let digits: String = mant.chars().filter(|c| *c != '.').collect();
    if !(-4..16).contains(&exp) {
        let (first, rest) = digits.split_at(1);
        let frac = if rest.is_empty() {
            String::new()
        } else {
            format!(".{rest}")
        };
        let esign = if exp < 0 { '-' } else { '+' };
        return format!("{sign}{first}{frac}e{esign}{:02}", exp.abs());
    }
    if exp < 0 {
        return format!("{sign}0.{}{digits}", "0".repeat((-exp - 1) as usize));
    }
    let point = exp as usize + 1;
    if digits.len() <= point {
        format!("{sign}{digits}{}.0", "0".repeat(point - digits.len()))
    } else {
        format!("{sign}{}.{}", &digits[..point], &digits[point..])
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn python_repr() {
        for (x, want) in [
            (0.5, "0.5"),
            (1.0, "1.0"),
            (1800.0, "1800.0"),
            (1800.25, "1800.25"),
            (0.0001, "0.0001"),
            (0.00001, "1e-05"),
            (1.5e-7, "1.5e-07"),
            (123456789012345.6, "123456789012345.6"),
            (1e16, "1e+16"),
            (-2.5, "-2.5"),
            (0.1, "0.1"),
            (1.0 / 3.0, "0.3333333333333333"),
            (0.0, "0.0"),
        ] {
            assert_eq!(py_repr(x), want, "{x:e}");
        }
    }

    /// A hand-made history (section 10, test 5). Lives are added in ascending ID.
    #[derive(Default)]
    struct History {
        tables: crate::state::Tables,
    }

    impl History {
        /// A life whose pregnancy belongs to `union` (0 for none: no mother in the tables).
        fn life(&mut self, id: i64, sex: Sex, dob: i64, dod: Option<i64>, union: i64) {
            self.tables.pregnancies.push(crate::state::Pregnancy {
                id,
                union: Some(union),
                female: Some(0),
                end_event: Some(0),
                doc: Some(0),
                doe: Some(dob),
                end_type: Some(1),
                original: false,
            });
            self.tables.lives.push(crate::state::Life {
                id,
                sex,
                pregnancy: Some(id),
                dob,
                dod,
                doi: None,
                infected_by: None,
                sex_drive: 3,
                original: false,
            });
        }

        /// A union of `man` and `woman`, with its end `(month, bytEndEvent)` if it has ended.
        fn union(
            &mut self,
            id: i64,
            kind: UnionKind,
            man: i64,
            woman: i64,
            dou: i64,
            end: Option<(i64, i64)>,
        ) {
            self.tables.unions.push(crate::state::Union {
                id,
                kind,
                dou,
                dos: end.map(|e| e.0),
                end_event: end.map(|e| e.1),
                original: false,
            });
            for life in [man, woman] {
                self.tables.links.push(crate::state::Link {
                    id: self.tables.links.len() as i64 + 1,
                    life,
                    union: id,
                    original: false,
                });
            }
        }

        fn start(self, seed: u64, t0: i64) -> (State, AddOn) {
            let state = State::from_tables(self.tables, t0).unwrap();
            let addon = AddOn::new(&state, seed, false, false, t0);
            addon.check(&state).unwrap();
            (state, addon)
        }
    }

    /// The household of the life with ID `id` (IDs here are 1, 2, …, so row `id − 1`).
    fn hh(a: &AddOn, id: usize) -> u32 {
        a.hh[id - 1]
    }

    /// Section 4: a first wedding, a second wife and her children under and over 15, a
    /// separation, a son's wedding, a widower's next wedding, deaths, and a child without a
    /// mother.
    #[test]
    fn the_start_replays_the_months_rules() {
        use Sex::{Female, Male};
        use UnionKind::{Affair, Marriage};
        let mut h = History::default();
        h.life(1, Male, 0, None, 0);
        h.life(2, Female, 10, None, 0);
        h.life(3, Male, 320, None, 1); // of marriage 1: 25 at the separation, stays
        h.life(4, Female, 400, None, 1); // 18 at the separation, stays
        h.life(5, Male, 500, None, 1); // 10 at the separation, leaves with his mother
        h.life(6, Female, 50, None, 0);
        h.life(7, Male, 390, None, 3); // 6's son, 9 at her wedding: moves with her
        h.life(8, Male, 60, Some(600), 0); // dies alone: his household ends
        h.life(9, Female, 300, None, 3); // 6's daughter, 16 at her wedding: stays behind
        h.life(10, Female, 330, Some(800), 0); // 3's first wife, dies
        h.life(11, Male, 720, None, 4); // of marriage 4: his father's next wedding leaves him
        h.life(12, Female, 340, None, 0);
        h.life(13, Female, 950, None, 0); // no mother, a child at t0: a household at random
        h.union(1, Marriage, 1, 2, 300, Some((620, end_event::SEPARATED)));
        h.union(2, Marriage, 1, 6, 500, None); // a second wife: she joins his household
        h.union(3, Affair, 8, 6, 250, Some((400, end_event::AFFAIR_ENDED)));
        h.union(
            4,
            Marriage,
            3,
            10,
            700,
            Some((800, end_event::PARTNER_DIED)),
        );
        h.union(5, Marriage, 3, 12, 900, None); // a widower: a new household again
        let seed = 7;
        let (_, a) = h.start(seed, 1000);
        // in the order the replay made them: 6's own (her daughter is left in it), the
        // household of marriage 1, the separated wife's, the son's first, the son's second
        assert_eq!(a.households.len(), 5);
        assert_eq!(hh(&a, 9), 1);
        assert_eq!([1, 4, 6, 7].map(|p| hh(&a, p)), [2; 4]);
        assert_eq!([2, 5].map(|p| hh(&a, p)), [3; 2]);
        assert_eq!(hh(&a, 11), 4);
        assert_eq!([3, 12].map(|p| hh(&a, p)), [5; 2]);
        assert_eq!([8, 10].map(|p| hh(&a, p)), [0; 2], "the dead have none");
        // the child without a mother: the first draw picks among the five households with a
        // member at her birth, which are the five that last; then one draw for each place
        let mut rng = Rng::new(seed ^ STREAM);
        let pick = (rng.uniform() * 5.0) as u32 + 1;
        assert_eq!(hh(&a, 13), pick);
        for (i, house) in a.households.iter().enumerate() {
            assert_eq!(house.place, rng.uniform(), "household {}", i + 1);
            assert_eq!((house.start_event, house.start_month), (0, 1000));
        }
        assert_eq!(a.draws(), 6);
        let sizes: Vec<u32> = a.households.iter().map(|h| h.size).collect();
        let mut want = vec![1, 4, 2, 1, 2];
        want[pick as usize - 1] += 1;
        assert_eq!(sizes, want);
        assert!(a.moves.is_empty() && a.events.is_empty() && a.home.iter().all(|&h| h == 0));
    }

    /// Section 4.1: lives without a mother who are adults at `t0` each start alone (as adult
    /// newcomers do), and a wedding in the month of an earlier wife's death is not a first.
    #[test]
    fn the_start_of_adults_without_mothers_and_same_month_cases() {
        use Sex::{Female, Male};
        let mut h = History::default();
        h.life(1, Male, 0, None, 0);
        h.life(2, Female, 0, Some(400), 0);
        h.life(3, Female, 0, None, 0);
        h.life(4, Male, 0, None, 0);
        h.life(5, Female, 0, None, 0);
        // the weddings of month 400 come before its deaths: 3 joins 1's household
        h.union(
            1,
            UnionKind::Marriage,
            1,
            2,
            300,
            Some((400, end_event::PARTNER_DIED)),
        );
        h.union(2, UnionKind::Marriage, 1, 3, 400, None);
        let (_, a) = h.start(1, 1000);
        assert_eq!(a.households.len(), 3);
        assert_eq!(hh(&a, 1), hh(&a, 3));
        assert_eq!([hh(&a, 1), hh(&a, 4), hh(&a, 5)], [3, 1, 2]);
        assert_eq!(a.draws(), 3);
    }

    #[test]
    fn poisson_mean() {
        let mut rng = Rng::new(5);
        for m in [0.3, 4.0, 45.0] {
            let n = 20_000;
            let mean = (0..n).map(|_| poisson(&mut rng, m) as f64).sum::<f64>() / n as f64;
            assert!(
                (mean - m).abs() < 5.0 * (m / n as f64).sqrt(),
                "{m}: {mean}"
            );
        }
    }
}
