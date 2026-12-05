//! The state (contract section 6): the six tables, exactly as Access kept them, held in memory
//! in ascending ID, with the indexes the monthly step uses to evaluate 6.3's derived quantities.
//!
//! The indexes are caches. Each is built from the tables when the state is made and kept equal
//! to its definition as rows are appended or updated, so every derived quantity has the value
//! the contract's definition gives against the tables at that moment.

use std::collections::BTreeMap;
use std::path::Path;

use crate::csv::{self, CsvFile, Parsed, Row};
use crate::error::Error;

/// The engine's range of months: every date in a state, every start month and every month
/// simulated lies within ±2^40 (about ±92 billion years). Within it no age, duration or date
/// computed from two months can overflow a 64-bit integer.
pub const MONTH_LIMIT: i64 = 1 << 40;

/// The sex drives a start state may hold: 1 to 5, the values `sex_drive(u)` gives (7.15).
pub const SEX_DRIVES: std::ops::RangeInclusive<i64> = 1..=5;

/// `Ok` if `t` is within ±[`MONTH_LIMIT`]; else an [`Error::Limit`] about `what`.
pub(crate) fn check_month(what: &str, t: i64) -> Result<(), Error> {
    if (-MONTH_LIMIT..=MONTH_LIMIT).contains(&t) {
        Ok(())
    } else {
        Err(Error::Limit(format!(
            "{what} is {t}; months must be within ±{MONTH_LIMIT} (2^40)"
        )))
    }
}

/// `bytSex`.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum Sex {
    /// 0.
    Female = 0,
    /// 1.
    Male = 1,
}

impl Sex {
    /// The stored code: 0 female, 1 male.
    pub fn code(self) -> i64 {
        self as i64
    }

    /// The sex with stored code `code`, if it is 0 or 1.
    pub fn from_code(code: i64) -> Option<Sex> {
        match code {
            0 => Some(Sex::Female),
            1 => Some(Sex::Male),
            _ => None,
        }
    }
}

/// `bytType` of a union.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum UnionKind {
    /// 0.
    Marriage = 0,
    /// 1.
    Affair = 1,
}

impl UnionKind {
    /// The stored code: 0 marriage, 1 affair.
    pub fn code(self) -> i64 {
        self as i64
    }

    /// The kind with stored code `code`, if it is 0 or 1.
    pub fn from_code(code: i64) -> Option<UnionKind> {
        match code {
            0 => Some(UnionKind::Marriage),
            1 => Some(UnionKind::Affair),
            _ => None,
        }
    }
}

/// `bytEvent` codes of `tblAFertilityEvents` (6.1).
pub mod event {
    /// Birth.
    pub const BIRTH: i64 = 0;
    /// Miscarriage.
    pub const MISCARRIAGE: i64 = 1;
    /// Conception that will end in a birth.
    pub const CONCEPTION_BIRTH: i64 = 2;
    /// Conception that will end in a miscarriage.
    pub const CONCEPTION_MISCARRIAGE: i64 = 3;
    /// End of postpartum infecundity.
    pub const END_POSTPARTUM: i64 = 4;
    /// Recovery after a miscarriage.
    pub const RECOVERY: i64 = 5;
    /// Start of history (a girl is born).
    pub const START: i64 = 7;
}

/// `bytEndEvent` codes of `tblAUnions` (6.1).
pub mod end_event {
    /// The marriage was dissolved.
    pub const SEPARATED: i64 = 0;
    /// A partner died.
    pub const PARTNER_DIED: i64 = 1;
    /// The affair ended.
    pub const AFFAIR_ENDED: i64 = 2;
}

/// A row of `tblALives`. `Village` and `strName` are always Null and not stored.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Life {
    /// `lngID`.
    pub id: i64,
    /// `bytSex`.
    pub sex: Sex,
    /// `lngPregnancyID`.
    pub pregnancy: Option<i64>,
    /// `lngDOB`.
    pub dob: i64,
    /// `lngDOD`.
    pub dod: Option<i64>,
    /// `lngDOI`.
    pub doi: Option<i64>,
    /// `lngInfectedByID`.
    pub infected_by: Option<i64>,
    /// `bytSexDrive`.
    pub sex_drive: i64,
    /// `Original`.
    pub original: bool,
}

/// A row of `tblAUnions`.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Union {
    /// `lngID`.
    pub id: i64,
    /// `bytType`.
    pub kind: UnionKind,
    /// `lngDOU`.
    pub dou: i64,
    /// `lngDOS`.
    pub dos: Option<i64>,
    /// `bytEndEvent`.
    pub end_event: Option<i64>,
    /// `Original`.
    pub original: bool,
}

/// A row of `tblALnkLivesUnions`.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Link {
    /// `lngID`.
    pub id: i64,
    /// `lngLifeID`.
    pub life: i64,
    /// `lngUnionID`.
    pub union: i64,
    /// `Original`.
    pub original: bool,
}

/// A row of `tblAFertilityEvents`.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct FertilityEvent {
    /// `lngID`.
    pub id: i64,
    /// `lngUnionID`.
    pub union: Option<i64>,
    /// `lngFemaleID`.
    pub female: i64,
    /// `bytEvent` (see [`event`]).
    pub code: i64,
    /// `lngDOE`.
    pub doe: i64,
    /// `Original`.
    pub original: bool,
}

/// A row of `tblAPregnancies`.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Pregnancy {
    /// `lngID`.
    pub id: i64,
    /// `lngUnionID`.
    pub union: Option<i64>,
    /// `lngFemaleID`.
    pub female: Option<i64>,
    /// `lngEndEventID`.
    pub end_event: Option<i64>,
    /// `lngDOC`.
    pub doc: Option<i64>,
    /// `lngDOE`.
    pub doe: Option<i64>,
    /// `bytEndType`: 1 birth, 0 miscarriage.
    pub end_type: Option<i64>,
    /// `Original`.
    pub original: bool,
}

/// A row of `tblAHIVInfections`.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct HivInfection {
    /// `ID`.
    pub id: i64,
    /// `lngLifeID`.
    pub life: Option<i64>,
    /// `lngDOI`.
    pub doi: Option<i64>,
    /// `lngInfectedByID`.
    pub infected_by: Option<i64>,
}

/// The six tables (6.1), each in ascending ID.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Tables {
    /// `tblALives`.
    pub lives: Vec<Life>,
    /// `tblAUnions`.
    pub unions: Vec<Union>,
    /// `tblALnkLivesUnions`.
    pub links: Vec<Link>,
    /// `tblAFertilityEvents`.
    pub events: Vec<FertilityEvent>,
    /// `tblAPregnancies`.
    pub pregnancies: Vec<Pregnancy>,
    /// `tblAHIVInfections`.
    pub hiv: Vec<HivInfection>,
}

/// File names (without `.csv`) and headers of the six tables (10.1).
pub const TABLES: [(&str, &[&str]); 6] = [
    ("tblALives", LIVES_HEADER),
    ("tblAUnions", UNIONS_HEADER),
    ("tblALnkLivesUnions", LINKS_HEADER),
    ("tblAFertilityEvents", EVENTS_HEADER),
    ("tblAPregnancies", PREGNANCIES_HEADER),
    ("tblAHIVInfections", HIV_HEADER),
];

const LIVES_HEADER: &[&str] = &[
    "lngID",
    "Village",
    "strName",
    "bytSex",
    "lngPregnancyID",
    "lngDOB",
    "lngDOD",
    "lngDOI",
    "lngInfectedByID",
    "bytSexDrive",
    "Original",
];
const UNIONS_HEADER: &[&str] = &[
    "lngID",
    "bytType",
    "lngDOU",
    "lngDOS",
    "bytEndEvent",
    "Original",
];
const LINKS_HEADER: &[&str] = &["lngID", "lngLifeID", "lngUnionID", "Original"];
const EVENTS_HEADER: &[&str] = &[
    "lngID",
    "lngUnionID",
    "lngFemaleID",
    "bytEvent",
    "lngDOE",
    "Original",
];
const PREGNANCIES_HEADER: &[&str] = &[
    "lngID",
    "lngUnionID",
    "lngFemaleID",
    "lngEndEventID",
    "lngDOC",
    "lngDOE",
    "bytEndType",
    "Original",
];
const HIV_HEADER: &[&str] = &["ID", "lngLifeID", "lngDOI", "lngInfectedByID"];

/// The next ID of each table (6.6).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct NextIds {
    pub life: i64,
    pub union: i64,
    pub link: i64,
    pub event: i64,
    pub pregnancy: i64,
    pub hiv: i64,
}

/// Takes the next ID of `table` from `next`. IDs stop below `i64::MAX`, so that the next ID
/// always exists, as when a state is loaded (6.6).
fn issue(next: &mut i64, table: &str) -> Result<i64, Error> {
    let id = *next;
    *next = id.checked_add(1).ok_or_else(|| no_ids_left(table))?;
    Ok(id)
}

fn no_ids_left(table: &str) -> Error {
    Error::Limit(format!(
        "{table}: no ID is left for a new row (IDs must stay below {})",
        i64::MAX
    ))
}

/// A life's fertility events at its latest `lngDOE` (for `latest(f)`, 6.3). The first is held
/// inline with its code, so the monthly scans need not follow a pointer; a life rarely has
/// more than one event on its latest date.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub(crate) struct Latest {
    /// The largest `lngDOE` among the life's events, whether or not it is living; `None` if it
    /// has no events.
    pub doe: Option<i64>,
    /// The lowest-ID event with that `lngDOE`, and its `bytEvent`.
    pub first: usize,
    pub first_code: i64,
    /// The other events with that `lngDOE`, in ascending ID.
    pub more: Vec<usize>,
}

impl Latest {
    fn note(&mut self, e: usize, doe: i64, code: i64) {
        match self.doe {
            Some(d) if doe < d => {}
            Some(d) if doe == d => self.more.push(e),
            _ => {
                self.doe = Some(doe);
                self.first = e;
                self.first_code = code;
                self.more.clear();
            }
        }
    }

    /// The events at the latest date, in ascending ID.
    pub fn events(&self) -> impl Iterator<Item = usize> + '_ {
        self.doe
            .map(|_| self.first)
            .into_iter()
            .chain(self.more.iter().copied())
    }
}

/// Indexes over the tables. All positions are row positions in [`Tables`], which in each table
/// increase with the ID.
#[derive(Clone, Debug, Default)]
pub(crate) struct Index {
    /// `male(u)` and `female(u)` of every union (6.2).
    pub union_male: Vec<usize>,
    pub union_female: Vec<usize>,
    /// Unions with `lngDOS` Null, ascending.
    pub open: Vec<usize>,
    /// For each union `u`, the lives whose pregnancy `P` has `P.lngUnionID = u.lngID` (for
    /// `kids(u, t)`), in no particular order.
    pub kids: Vec<Vec<usize>>,
    /// Lives with `lngDOD` Null, ascending.
    pub living: Vec<usize>,
    /// `events(f)` of every life, ascending.
    pub events_of: Vec<Vec<usize>>,
    /// Each life's events at its latest `lngDOE`.
    pub latest: Vec<Latest>,
    /// Lives with `lngDOI = lngDOB` (vertically infected) whose infector the monthly update of
    /// 8.5.8 may still change (see [`State::attribute_vertical_infections`]).
    pub vertical: Vec<usize>,
    /// Lives whose pregnancy, or whose pregnancy's union, does not exist yet but may be
    /// appended later (its ID is at or above the table's next ID), by that ID. Empty for any
    /// state the simulation itself writes.
    pending_kids_by_pregnancy: BTreeMap<i64, Vec<usize>>,
    pending_kids_by_union: BTreeMap<i64, Vec<usize>>,
}

/// The fields of a new life (8.5.7, 6.5).
#[derive(Clone, Copy, Debug)]
pub(crate) struct NewLife {
    pub sex: Sex,
    pub pregnancy: i64,
    pub dob: i64,
    pub doi: Option<i64>,
    pub sex_drive: i64,
    pub original: bool,
}

/// The simulation's state: the six tables and their indexes, at the start of a month.
#[derive(Clone, Debug)]
pub struct State {
    pub(crate) tables: Tables,
    pub(crate) next: NextIds,
    pub(crate) ix: Index,
    /// The month at whose start the tables stand: `T0` when validated, advanced by each step.
    pub(crate) month: i64,
}

impl State {
    /// Empty tables, every next ID 1, at the start of month `t0`: the start of founders mode
    /// (6.5).
    pub fn empty(t0: i64) -> Result<State, Error> {
        State::from_tables(Tables::default(), t0)
    }

    /// Reads the six tables of a start-state directory (6.4) and validates them as the state at
    /// the start of month `t0`.
    pub fn load(dir: &Path, t0: i64) -> Result<State, Error> {
        let tables = Tables {
            lives: read_table(dir, 0, parse_life)?,
            unions: read_table(dir, 1, parse_union)?,
            links: read_table(dir, 2, parse_link)?,
            events: read_table(dir, 3, parse_event)?,
            pregnancies: read_table(dir, 4, parse_pregnancy)?,
            hiv: read_table(dir, 5, parse_hiv)?,
        };
        State::from_tables(tables, t0)
    }

    /// Validates `tables` as the state at the start of month `t0` (6.4) and builds the indexes.
    /// Rows may be in any order; each table is sorted into ascending ID.
    ///
    /// Beyond 6.4, `t0` and every date must be within ±[`MONTH_LIMIT`], and every sex drive
    /// from 1 to 5 ([`SEX_DRIVES`]).
    pub fn from_tables(mut tables: Tables, t0: i64) -> Result<State, Error> {
        check_month("the start month", t0)?;
        tables.lives.sort_unstable_by_key(|r| r.id);
        tables.unions.sort_unstable_by_key(|r| r.id);
        tables.links.sort_unstable_by_key(|r| r.id);
        tables.events.sort_unstable_by_key(|r| r.id);
        tables.pregnancies.sort_unstable_by_key(|r| r.id);
        tables.hiv.sort_unstable_by_key(|r| r.id);
        let next = NextIds {
            life: next_id("tblALives", tables.lives.iter().map(|r| r.id))?,
            union: next_id("tblAUnions", tables.unions.iter().map(|r| r.id))?,
            link: next_id("tblALnkLivesUnions", tables.links.iter().map(|r| r.id))?,
            event: next_id("tblAFertilityEvents", tables.events.iter().map(|r| r.id))?,
            pregnancy: next_id("tblAPregnancies", tables.pregnancies.iter().map(|r| r.id))?,
            hiv: next_id("tblAHIVInfections", tables.hiv.iter().map(|r| r.id))?,
        };
        check_dates(&tables, t0)?;
        check_sex_drives(&tables)?;
        let ix = build_index(&tables, &next)?;
        Ok(State {
            tables,
            next,
            ix,
            month: t0,
        })
    }

    /// The month at whose start the state stands: `T0` for a state just loaded or made, and
    /// one more after each simulated month.
    pub fn month(&self) -> i64 {
        self.month
    }

    /// The tables.
    pub fn tables(&self) -> &Tables {
        &self.tables
    }

    /// The number of lives with `lngDOD` Null.
    pub fn living_count(&self) -> usize {
        self.ix.living.len()
    }

    /// Row counts in the order of [`TABLES`].
    pub fn row_counts(&self) -> [usize; 6] {
        let t = &self.tables;
        [
            t.lives.len(),
            t.unions.len(),
            t.links.len(),
            t.events.len(),
            t.pregnancies.len(),
            t.hiv.len(),
        ]
    }

    /// Writes the six tables to `dir` (10.1), replacing any files there. The directory must
    /// exist.
    pub fn write(&self, dir: &Path) -> Result<(), Error> {
        let t = &self.tables;
        let flag = |b: bool| Some(i64::from(b));
        write_table(dir, 0, &t.lives, |r| {
            vec![
                Some(r.id),
                None,
                None,
                Some(r.sex.code()),
                r.pregnancy,
                Some(r.dob),
                r.dod,
                r.doi,
                r.infected_by,
                Some(r.sex_drive),
                flag(r.original),
            ]
        })?;
        write_table(dir, 1, &t.unions, |r| {
            vec![
                Some(r.id),
                Some(r.kind.code()),
                Some(r.dou),
                r.dos,
                r.end_event,
                flag(r.original),
            ]
        })?;
        write_table(dir, 2, &t.links, |r| {
            vec![Some(r.id), Some(r.life), Some(r.union), flag(r.original)]
        })?;
        write_table(dir, 3, &t.events, |r| {
            vec![
                Some(r.id),
                r.union,
                Some(r.female),
                Some(r.code),
                Some(r.doe),
                flag(r.original),
            ]
        })?;
        write_table(dir, 4, &t.pregnancies, |r| {
            vec![
                Some(r.id),
                r.union,
                r.female,
                r.end_event,
                r.doc,
                r.doe,
                r.end_type,
                flag(r.original),
            ]
        })?;
        write_table(dir, 5, &t.hiv, |r| {
            vec![Some(r.id), r.life, r.doi, r.infected_by]
        })
    }

    // ------------------------------------------------------------------ lookups

    /// The row position of the union with ID `id`.
    pub(crate) fn union_index(&self, id: i64) -> Option<usize> {
        self.tables.unions.binary_search_by_key(&id, |r| r.id).ok()
    }

    /// `kids(u, t)` (6.3): the union's children alive at `t`.
    pub(crate) fn kids(&self, u: usize, t: i64) -> i64 {
        self.ix.kids[u]
            .iter()
            .filter(|&&c| alive(&self.tables.lives[c], t))
            .count() as i64
    }

    /// `parents(p)` (`CONTRACT-v0.2.md` 3.3): the (mother, father) of the life at position
    /// `p`, as row positions: the woman and man of its pregnancy's union, if that pregnancy
    /// and union exist; both `None` otherwise (founders, whose pregnancies have union 0).
    pub(crate) fn parents(&self, p: usize) -> (Option<usize>, Option<usize>) {
        let t = &self.tables;
        let union = t.lives[p]
            .pregnancy
            .and_then(|id| t.pregnancies.binary_search_by_key(&id, |r| r.id).ok())
            .and_then(|i| t.pregnancies[i].union)
            .and_then(|id| self.union_index(id));
        match union {
            Some(u) => (Some(self.ix.union_female[u]), Some(self.ix.union_male[u])),
            None => (None, None),
        }
    }

    /// `kin(m, f)` (`CONTRACT-v0.2.md` 3.3): the man at `m` and the woman at `f` are parent
    /// and child, or share a known mother or father.
    pub(crate) fn kin(&self, m: usize, f: usize) -> bool {
        let (mother_f, father_f) = self.parents(f);
        let (mother_m, father_m) = self.parents(m);
        father_f == Some(m)
            || mother_m == Some(f)
            || (mother_m.is_some() && mother_m == mother_f)
            || (father_m.is_some() && father_m == father_f)
    }

    // ------------------------------------------------------------------ updates

    /// A2 (`CONTRACT-v0.2.md` 3.2): every open affair of the man at `m` with the woman at `f`
    /// ends at `t`, with end event 2.
    pub(crate) fn end_affairs_between(&mut self, m: usize, f: usize, t: i64) {
        let ix = &mut self.ix;
        let unions = &mut self.tables.unions;
        ix.open.retain(|&u| {
            let ends = unions[u].kind == UnionKind::Affair
                && ix.union_male[u] == m
                && ix.union_female[u] == f;
            if ends {
                unions[u].dos = Some(t);
                unions[u].end_event = Some(end_event::AFFAIR_ENDED);
            }
            !ends
        });
    }

    /// `new_union` (8.2): a union formed at `t`, then the man's link, then the woman's. Fails,
    /// appending nothing, if either table has no ID left.
    pub(crate) fn append_union(
        &mut self,
        kind: UnionKind,
        male: usize,
        female: usize,
        t: i64,
    ) -> Result<(), Error> {
        if self.next.link.checked_add(2).is_none() {
            return Err(no_ids_left("tblALnkLivesUnions"));
        }
        let id = issue(&mut self.next.union, "tblAUnions")?;
        let u = self.tables.unions.len();
        self.tables.unions.push(Union {
            id,
            kind,
            dou: t,
            dos: None,
            end_event: None,
            original: false,
        });
        self.ix.union_male.push(male);
        self.ix.union_female.push(female);
        self.ix.open.push(u);
        let waiting = self
            .ix
            .pending_kids_by_union
            .remove(&id)
            .unwrap_or_default();
        self.ix.kids.push(waiting);
        for life in [male, female] {
            let link = Link {
                id: issue(&mut self.next.link, "tblALnkLivesUnions")?,
                life: self.tables.lives[life].id,
                union: id,
                original: false,
            };
            self.tables.links.push(link);
        }
        Ok(())
    }

    /// Appends a fertility event of the life at position `female`, dated `doe`.
    pub(crate) fn append_event(
        &mut self,
        union: Option<i64>,
        female: usize,
        code: i64,
        doe: i64,
        original: bool,
    ) -> Result<(), Error> {
        let id = issue(&mut self.next.event, "tblAFertilityEvents")?;
        let e = self.tables.events.len();
        self.tables.events.push(FertilityEvent {
            id,
            union,
            female: self.tables.lives[female].id,
            code,
            doe,
            original,
        });
        self.ix.events_of[female].push(e);
        self.ix.latest[female].note(e, doe, code);
        Ok(())
    }

    /// Appends a pregnancy; returns its ID.
    pub(crate) fn append_pregnancy(&mut self, mut p: Pregnancy) -> Result<i64, Error> {
        p.id = issue(&mut self.next.pregnancy, "tblAPregnancies")?;
        let (id, union) = (p.id, p.union);
        self.tables.pregnancies.push(p);
        if let Some(waiting) = self.ix.pending_kids_by_pregnancy.remove(&id) {
            for c in waiting {
                route_kid_to_union(&self.tables, &self.next, &mut self.ix, c, union);
            }
        }
        Ok(id)
    }

    /// Appends a life with `lngDOD` Null; returns its position.
    pub(crate) fn append_life(&mut self, new: NewLife) -> Result<usize, Error> {
        let id = issue(&mut self.next.life, "tblALives")?;
        let c = self.tables.lives.len();
        self.tables.lives.push(Life {
            id,
            sex: new.sex,
            pregnancy: Some(new.pregnancy),
            dob: new.dob,
            dod: None,
            doi: new.doi,
            infected_by: None,
            sex_drive: new.sex_drive,
            original: new.original,
        });
        self.ix.living.push(c);
        self.ix.events_of.push(Vec::new());
        self.ix.latest.push(Latest::default());
        if new.doi == Some(new.dob) {
            self.ix.vertical.push(c);
        }
        route_kid(
            &self.tables,
            &self.next,
            &mut self.ix,
            c,
            Some(new.pregnancy),
        );
        Ok(c)
    }

    /// Appends a row to `tblAHIVInfections`.
    pub(crate) fn append_hiv(
        &mut self,
        life: i64,
        doi: i64,
        infected_by: i64,
    ) -> Result<(), Error> {
        let id = issue(&mut self.next.hiv, "tblAHIVInfections")?;
        self.tables.hiv.push(HivInfection {
            id,
            life: Some(life),
            doi: Some(doi),
            infected_by: Some(infected_by),
        });
        Ok(())
    }

    /// Records an infection at `t`: sets `lngDOI`, and `lngInfectedByID` when given.
    pub(crate) fn infect(&mut self, life: usize, t: i64, infected_by: Option<i64>) {
        let p = &mut self.tables.lives[life];
        p.doi = Some(t);
        if infected_by.is_some() {
            p.infected_by = infected_by;
        }
        if p.dob == t {
            self.ix.vertical.push(life);
        }
    }

    /// `qrySimUpdateMothersIDInNewlyInfectedInfants` (8.5.8): every life with `lngDOI = lngDOB`
    /// gets as its infector the woman of its pregnancy's union, if that pregnancy and union
    /// exist.
    ///
    /// Access repeats this update every month for every such life. Once a life's pregnancy and
    /// union exist its value is fixed (neither row is ever changed, and nothing else writes the
    /// infector of a life infected at birth), so each life is resolved once and then dropped
    /// from the list. A life whose pregnancy or union can never exist (a Null or an ID below the
    /// table's next ID) is dropped at once; one waiting for a row not yet appended is kept.
    pub(crate) fn attribute_vertical_infections(&mut self) {
        let State {
            tables, next, ix, ..
        } = self;
        ix.vertical.retain(|&c| {
            let Some(pid) = tables.lives[c].pregnancy else {
                return false;
            };
            let Ok(pi) = tables.pregnancies.binary_search_by_key(&pid, |r| r.id) else {
                return pid >= next.pregnancy;
            };
            let Some(uid) = tables.pregnancies[pi].union else {
                return false;
            };
            let Ok(u) = tables.unions.binary_search_by_key(&uid, |r| r.id) else {
                return uid >= next.union;
            };
            tables.lives[c].infected_by = Some(tables.lives[ix.union_female[u]].id);
            false
        });
    }

    /// Separation (8.4): closes the unions at `separating` at `t`.
    pub(crate) fn separate(&mut self, separating: &[usize], t: i64) {
        for &u in separating {
            let union = &mut self.tables.unions[u];
            union.dos = Some(t);
            union.end_event = Some(match union.kind {
                UnionKind::Marriage => end_event::SEPARATED,
                UnionKind::Affair => end_event::AFFAIR_ENDED,
            });
        }
        let unions = &self.tables.unions;
        self.ix.open.retain(|&u| unions[u].dos.is_none());
    }

    /// Death (8.4): the lives at `dying` die at `t`, then every union with `lngDOS` Null and a
    /// partner who died at `t` ends with end event 1.
    pub(crate) fn kill(&mut self, dying: &[usize], t: i64) {
        for &p in dying {
            self.tables.lives[p].dod = Some(t);
        }
        let lives = &self.tables.lives;
        for &u in &self.ix.open {
            let union = &mut self.tables.unions[u];
            if union.dos.is_none()
                && (lives[self.ix.union_male[u]].dod == Some(t)
                    || lives[self.ix.union_female[u]].dod == Some(t))
            {
                union.dos = Some(t);
                union.end_event = Some(end_event::PARTNER_DIED);
            }
        }
        let unions = &self.tables.unions;
        self.ix.open.retain(|&u| unions[u].dos.is_none());
        self.ix.living.retain(|&p| lives[p].dod.is_none());
    }
}

/// `alive(p, t)` (6.3).
#[inline]
pub(crate) fn alive(p: &Life, t: i64) -> bool {
    p.dob < t && p.dod.is_none_or(|dod| dod >= t)
}

/// `d(p, t)`, the HIV duration (6.3): 0 if uninfected or infected at `t`.
#[inline]
pub(crate) fn hiv_duration(p: &Life, t: i64) -> i64 {
    match p.doi {
        Some(doi) if doi < t => t - doi,
        _ => 0,
    }
}

// ---------------------------------------------------------------------- reading

fn read_table<T>(
    dir: &Path,
    which: usize,
    parse: fn(&Parsed<'_>, &Row<'_>) -> Result<T, Error>,
) -> Result<Vec<T>, Error> {
    let (name, header) = TABLES[which];
    let file = CsvFile::read(&dir.join(format!("{name}.csv")))?;
    let t = file.parse()?;
    t.expect_header(header)?;
    t.rows.iter().map(|row| parse(&t, row)).collect()
}

fn original(t: &Parsed<'_>, row: &Row<'_>, col: usize) -> Result<bool, Error> {
    match t.int(row, col)? {
        0 => Ok(false),
        1 => Ok(true),
        _ => Err(t.error(Some(row.line), "`Original` must be 0 or 1")),
    }
}

fn parse_life(t: &Parsed<'_>, row: &Row<'_>) -> Result<Life, Error> {
    for col in [1, 2] {
        if !row.fields[col].is_empty() {
            return Err(t.error(Some(row.line), format!("`{}` must be empty", t.header[col])));
        }
    }
    let sex = Sex::from_code(t.int(row, 3)?)
        .ok_or_else(|| t.error(Some(row.line), "`bytSex` must be 0 or 1"))?;
    Ok(Life {
        id: t.int(row, 0)?,
        sex,
        pregnancy: t.opt_int(row, 4)?,
        dob: t.int(row, 5)?,
        dod: t.opt_int(row, 6)?,
        doi: t.opt_int(row, 7)?,
        infected_by: t.opt_int(row, 8)?,
        sex_drive: t.int(row, 9)?,
        original: original(t, row, 10)?,
    })
}

fn parse_union(t: &Parsed<'_>, row: &Row<'_>) -> Result<Union, Error> {
    let kind = UnionKind::from_code(t.int(row, 1)?)
        .ok_or_else(|| t.error(Some(row.line), "`bytType` must be 0 or 1"))?;
    Ok(Union {
        id: t.int(row, 0)?,
        kind,
        dou: t.int(row, 2)?,
        dos: t.opt_int(row, 3)?,
        end_event: t.opt_int(row, 4)?,
        original: original(t, row, 5)?,
    })
}

fn parse_link(t: &Parsed<'_>, row: &Row<'_>) -> Result<Link, Error> {
    Ok(Link {
        id: t.int(row, 0)?,
        life: t.int(row, 1)?,
        union: t.int(row, 2)?,
        original: original(t, row, 3)?,
    })
}

fn parse_event(t: &Parsed<'_>, row: &Row<'_>) -> Result<FertilityEvent, Error> {
    Ok(FertilityEvent {
        id: t.int(row, 0)?,
        union: t.opt_int(row, 1)?,
        female: t.int(row, 2)?,
        code: t.int(row, 3)?,
        doe: t.int(row, 4)?,
        original: original(t, row, 5)?,
    })
}

fn parse_pregnancy(t: &Parsed<'_>, row: &Row<'_>) -> Result<Pregnancy, Error> {
    Ok(Pregnancy {
        id: t.int(row, 0)?,
        union: t.opt_int(row, 1)?,
        female: t.opt_int(row, 2)?,
        end_event: t.opt_int(row, 3)?,
        doc: t.opt_int(row, 4)?,
        doe: t.opt_int(row, 5)?,
        end_type: t.opt_int(row, 6)?,
        original: original(t, row, 7)?,
    })
}

fn parse_hiv(t: &Parsed<'_>, row: &Row<'_>) -> Result<HivInfection, Error> {
    Ok(HivInfection {
        id: t.int(row, 0)?,
        life: t.opt_int(row, 1)?,
        doi: t.opt_int(row, 2)?,
        infected_by: t.opt_int(row, 3)?,
    })
}

// ---------------------------------------------------------------------- writing

fn write_table<T>(
    dir: &Path,
    which: usize,
    rows: &[T],
    fields: impl Fn(&T) -> Vec<Option<i64>>,
) -> Result<(), Error> {
    let (name, header) = TABLES[which];
    let mut out = Vec::with_capacity(32 * (rows.len() + 1));
    csv::push_header(&mut out, header);
    for row in rows {
        csv::push_row(&mut out, &fields(row));
    }
    csv::write_file(&dir.join(format!("{name}.csv")), &out)
}

// ---------------------------------------------------------------------- validation

/// The next ID of a table whose IDs are `ids` in ascending order; fails on a repeated ID.
fn next_id(table: &str, ids: impl Iterator<Item = i64>) -> Result<i64, Error> {
    let mut last: Option<i64> = None;
    for id in ids {
        if last == Some(id) {
            return Err(Error::State(format!("{table}: ID {id} appears twice")));
        }
        last = Some(id);
    }
    match last {
        None => Ok(1),
        Some(max) => max
            .checked_add(1)
            .ok_or_else(|| Error::State(format!("{table}: ID {max} leaves no room for new IDs"))),
    }
}

/// No date may be `≥ t0` (6.4), nor below −[`MONTH_LIMIT`].
fn check_dates(t: &Tables, t0: i64) -> Result<(), Error> {
    let check = |table: &str, column: &str, id: i64, date: Option<i64>| match date {
        Some(d) if d >= t0 => Err(Error::State(format!(
            "{table} ID {id}: {column} {d} is not before the start month {t0}"
        ))),
        Some(d) if d < -MONTH_LIMIT => Err(Error::State(format!(
            "{table} ID {id}: {column} {d} is below -{MONTH_LIMIT}, the earliest month (2^40)"
        ))),
        _ => Ok(()),
    };
    for r in &t.lives {
        check("tblALives", "lngDOB", r.id, Some(r.dob))?;
        check("tblALives", "lngDOD", r.id, r.dod)?;
        check("tblALives", "lngDOI", r.id, r.doi)?;
    }
    for r in &t.unions {
        check("tblAUnions", "lngDOU", r.id, Some(r.dou))?;
        check("tblAUnions", "lngDOS", r.id, r.dos)?;
    }
    for r in &t.events {
        check("tblAFertilityEvents", "lngDOE", r.id, Some(r.doe))?;
    }
    for r in &t.pregnancies {
        check("tblAPregnancies", "lngDOE", r.id, r.doe)?;
    }
    for r in &t.hiv {
        check("tblAHIVInfections", "lngDOI", r.id, r.doi)?;
    }
    Ok(())
}

/// Every sex drive is from 1 to 5. (Outside that range `affair_eligibility`, 7.6, is not a
/// probability: NaN for 0 or less, so the person is never eligible.)
fn check_sex_drives(t: &Tables) -> Result<(), Error> {
    match t.lives.iter().find(|r| !SEX_DRIVES.contains(&r.sex_drive)) {
        Some(r) => Err(Error::State(format!(
            "tblALives ID {}: bytSexDrive is {}; it must be from 1 to 5",
            r.id, r.sex_drive
        ))),
        None => Ok(()),
    }
}

/// Builds the indexes, checking that every union has exactly two links, one to an existing man
/// and one to an existing woman, and that every link refers to an existing union (6.4).
fn build_index(t: &Tables, next: &NextIds) -> Result<Index, Error> {
    const NONE: usize = usize::MAX;
    let n_unions = t.unions.len();
    let n_lives = t.lives.len();
    let find_union = |id: i64| t.unions.binary_search_by_key(&id, |r| r.id).ok();
    let find_life = |id: i64| t.lives.binary_search_by_key(&id, |r| r.id).ok();

    let mut ix = Index {
        union_male: vec![NONE; n_unions],
        union_female: vec![NONE; n_unions],
        ..Index::default()
    };
    let mut links_per_union = vec![0u32; n_unions];
    for link in &t.links {
        let u = find_union(link.union).ok_or_else(|| {
            Error::State(format!(
                "link {} refers to union {}, which does not exist",
                link.id, link.union
            ))
        })?;
        let p = find_life(link.life).ok_or_else(|| {
            Error::State(format!(
                "link {} refers to life {}, which does not exist",
                link.id, link.life
            ))
        })?;
        links_per_union[u] += 1;
        let slot = match t.lives[p].sex {
            Sex::Male => &mut ix.union_male[u],
            Sex::Female => &mut ix.union_female[u],
        };
        if *slot != NONE {
            return Err(Error::State(format!(
                "union {} has two links to a {}",
                link.union,
                if t.lives[p].sex == Sex::Male {
                    "man"
                } else {
                    "woman"
                }
            )));
        }
        *slot = p;
    }
    for (u, &n) in links_per_union.iter().enumerate() {
        if n != 2 {
            return Err(Error::State(format!(
                "union {} has {n} links; every union must have exactly two, one to a man and one \
                 to a woman",
                t.unions[u].id
            )));
        }
    }

    ix.open = (0..n_unions)
        .filter(|&u| t.unions[u].dos.is_none())
        .collect();
    ix.kids = vec![Vec::new(); n_unions];
    ix.living = (0..n_lives).filter(|&p| t.lives[p].dod.is_none()).collect();
    ix.vertical = (0..n_lives)
        .filter(|&p| t.lives[p].doi == Some(t.lives[p].dob))
        .collect();
    ix.events_of = vec![Vec::new(); n_lives];
    ix.latest = vec![Latest::default(); n_lives];
    // An event whose woman matches no life takes part in nothing: every query joins events to
    // lives. It stays ignored if a life with that ID is appended later (QUESTIONS.md).
    for (e, ev) in t.events.iter().enumerate() {
        if let Some(p) = find_life(ev.female) {
            ix.events_of[p].push(e);
            ix.latest[p].note(e, ev.doe, ev.code);
        }
    }
    for c in 0..n_lives {
        route_kid(t, next, &mut ix, c, t.lives[c].pregnancy);
    }
    Ok(ix)
}

/// Files life `c` as a kid of the union of its pregnancy, or as waiting for that pregnancy or
/// union to be appended.
fn route_kid(t: &Tables, next: &NextIds, ix: &mut Index, c: usize, pregnancy: Option<i64>) {
    let Some(pid) = pregnancy else { return };
    match t.pregnancies.binary_search_by_key(&pid, |r| r.id) {
        Ok(pi) => route_kid_to_union(t, next, ix, c, t.pregnancies[pi].union),
        Err(_) if pid >= next.pregnancy => {
            ix.pending_kids_by_pregnancy.entry(pid).or_default().push(c);
        }
        Err(_) => {}
    }
}

fn route_kid_to_union(t: &Tables, next: &NextIds, ix: &mut Index, c: usize, union: Option<i64>) {
    let Some(uid) = union else { return };
    match t.unions.binary_search_by_key(&uid, |r| r.id) {
        Ok(u) => ix.kids[u].push(c),
        Err(_) if uid >= next.union => {
            ix.pending_kids_by_union.entry(uid).or_default().push(c);
        }
        Err(_) => {}
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn life(id: i64, sex: Sex, dob: i64, pregnancy: Option<i64>) -> Life {
        Life {
            id,
            sex,
            pregnancy,
            dob,
            dod: None,
            doi: None,
            infected_by: None,
            sex_drive: 3,
            original: false,
        }
    }

    fn pregnancy(union: Option<i64>) -> Pregnancy {
        Pregnancy {
            id: 0,
            union,
            female: None,
            end_event: None,
            doc: None,
            doe: Some(0),
            end_type: Some(1),
            original: false,
        }
    }

    /// A man (1) and a woman (2) in union 1; a girl (3) whose pregnancy 5 does not exist yet;
    /// a pregnancy 1 of union 3, which does not exist yet; an event of life 5, which does not
    /// exist yet.
    fn forward_references() -> State {
        let tables = Tables {
            lives: vec![
                life(1, Sex::Male, 0, None),
                life(2, Sex::Female, 0, None),
                life(3, Sex::Female, 100, Some(5)),
                life(4, Sex::Male, 120, Some(1)),
            ],
            unions: vec![Union {
                id: 1,
                kind: UnionKind::Marriage,
                dou: 50,
                dos: None,
                end_event: None,
                original: false,
            }],
            links: vec![
                Link {
                    id: 1,
                    life: 1,
                    union: 1,
                    original: false,
                },
                Link {
                    id: 2,
                    life: 2,
                    union: 1,
                    original: false,
                },
            ],
            events: vec![FertilityEvent {
                id: 1,
                union: None,
                female: 5,
                code: event::START,
                doe: 150,
                original: false,
            }],
            pregnancies: vec![Pregnancy {
                id: 1,
                ..pregnancy(Some(3))
            }],
            hiv: vec![],
        };
        State::from_tables(tables, 200).unwrap()
    }

    #[test]
    fn references_to_rows_not_yet_appended_resolve_when_they_are() {
        let mut s = forward_references();
        assert_eq!(s.kids(0, 200), 0);
        // Pregnancies 2 to 5: the fifth is the girl's.
        for _ in 0..4 {
            s.append_pregnancy(pregnancy(Some(1))).unwrap();
        }
        assert_eq!(s.kids(0, 200), 1, "the girl is now a kid of union 1");
        // Unions 2 and 3: life 4's pregnancy 1 names union 3.
        s.append_union(UnionKind::Affair, 0, 1, 200).unwrap();
        s.append_union(UnionKind::Affair, 0, 1, 200).unwrap();
        assert_eq!(s.kids(2, 201), 1, "life 4 is a kid of union 3");
        assert_eq!(s.kids(1, 201), 0);
        // Life 5 does not take over event 1, whose woman matched no life when it was loaded.
        let p = s
            .append_life(NewLife {
                sex: Sex::Female,
                pregnancy: 2,
                dob: 200,
                doi: None,
                sex_drive: 3,
                original: false,
            })
            .unwrap();
        assert_eq!(s.tables.lives[p].id, 5);
        assert!(s.ix.events_of[p].is_empty());
        assert_eq!(s.ix.latest[p].doe, None);
        assert_eq!(
            s.kids(0, 201),
            2,
            "the new life's pregnancy 2 is of union 1"
        );
    }

    #[test]
    fn latest_tracks_ties_and_later_events() {
        let mut l = Latest::default();
        assert_eq!(l.events().count(), 0);
        l.note(3, 10, 7);
        l.note(4, 10, 2);
        l.note(5, 9, 0);
        assert_eq!((l.doe, l.first_code), (Some(10), 7));
        assert_eq!(l.events().collect::<Vec<_>>(), vec![3, 4]);
        l.note(6, 11, 4);
        assert_eq!((l.doe, l.first_code), (Some(11), 4));
        assert_eq!(l.events().collect::<Vec<_>>(), vec![6]);
    }

    #[test]
    fn deaths_close_open_unions_and_leave_the_living() {
        let mut s = forward_references();
        s.separate(&[], 200);
        s.kill(&[1], 200);
        assert_eq!(s.tables.lives[1].dod, Some(200));
        assert_eq!(s.tables.unions[0].dos, Some(200));
        assert_eq!(s.tables.unions[0].end_event, Some(end_event::PARTNER_DIED));
        assert!(s.ix.open.is_empty());
        assert_eq!(s.ix.living, vec![0, 2, 3]);
        assert!(!alive(&s.tables.lives[1], 201));
        assert!(alive(&s.tables.lives[1], 200));
    }
}
