//! The complete history (`output.build_truth`): a perfect register of every event, recorded as
//! it happens; affairs, pregnancies and infections included, deaths with their true cause.
//!
//! Observation actions sit on the person states, as in the SPEHR 2.0 example databases: an
//! interval starts at the start of the record (people living in the area then), at birth in the
//! area, or at in-migration, and stops at death, out-migration or the end of the record.
//!
//! The rows are made table by table, in the order of the Python this was ported from
//! (`output.build_truth`), whose comments are kept. None of the fixes 6 to 11 in the crate's
//! docs touches the truth database. Since 2026-12-07 it holds more than the Python's: the
//! earlier marriages, below. Every row the Python makes is still made, with the same IDs (the
//! new states and events come after them), except the event that recorded a marriage known
//! from a birth, which is now the start of the record.
//!
//! # Earlier marriages (Sam, 2026-12-07; fix 12 in the crate's docs)
//!
//! The complete history holds every marriage of every person in the record, also one that
//! ended before the record began, so that a person widowed or separated before it is formerly
//! married from the record's first instant, not never married ([`earlier_marriages`]). Such a
//! marriage is a union state like any other, with:
//!
//! - its name, key and type, and its partners who are in the record as members (wife,
//!   husband): the other may have died before the record;
//! - a Wedding event at its true date, before the record ("Wedding, starts, union", 34; and
//!   72 or 73 on each partner in the record);
//! - the event that ended it, at its true date, also before the record: a Separation
//!   ("Separation, stops, union", 43; and 74 or 75 on each partner in the record), or the
//!   Death of the spouse ("Death, stops, union", 22; "Death, widows, person", 21, on the
//!   survivor). That spouse is not in the record, so the death stops no person; a man's death
//!   that widowed two wives is one event.
//!
//! All of it is recorded at the start of the record (the events' `Observation_Event_ID`), as
//! the births and the weddings of the people and marriages current then are. No metadata row
//! is new: these are the kinds of state, event and influence the record already had. Nothing
//! here is in a person's observed interval (which begins at the start of the record at the
//! earliest), so no event count, exposure or rate changes; the partners and networks extracts
//! leave out a union that stopped before the record began (spec 4.12).
//!
//! # Mothers who died before the record (Claude, 2026-12-23)
//!
//! A person living at the start of the record whose mother had already died has her death in the
//! complete history, so that their mother is dead there and not unknown. She is not in the
//! record, so the death stops no person: it is a Death event at its true date, recorded at the
//! start of the record, with the influence "Death, takes the mother of, person" (80) on each of
//! her children in the record; the one event that also ended her marriage, if it did. As with
//! the earlier marriages, nothing here is in a person's observed interval; only the extract of
//! the mothers (spec 4.16) reads it.
//!
//! Affairs are not carried: an affair that ended before the record is in the database only if
//! a child conceived in it was born in the record, as before, with no start or stop.

use std::collections::{HashMap, HashSet};

use hdss::households;

use crate::check::checked;
use crate::codes::*;
use crate::input::{Record, at};
use crate::schema::*;
use crate::tables::{Builder, Tables, Text};

/// The log's event type as a SPEHR event type (`output.EV2ET`; 0 for none).
pub fn event_type(ev: i64) -> i64 {
    match ev {
        EV_INITIATE => ET_INITIATE,
        EV_BIRTH => ET_BIRTH,
        EV_DEATH => ET_DEATH,
        EV_WEDDING => ET_WEDDING,
        EV_SEPARATION => ET_SEPARATION,
        EV_OUT | EV_IN => ET_MOVE,
        EV_OBS => ET_OBSERVATION,
        EV_AFFAIR_START => ET_AFFAIR_START,
        EV_AFFAIR_END => ET_AFFAIR_END,
        EV_CONCEPTION => ET_CONCEPTION,
        EV_LOSS => ET_LOSS,
        EV_INFECTION => ET_INFECTION,
        _ => 0,
    }
}

/// Influence types of people's roles (`output.ROLE_INFLUENCE`; births, deaths and moves are
/// handled separately): `(event type, role, influence type)`, in the Python's order. Each role
/// has its own type (the mother 70 and the father 71 at a birth, and so on).
pub const ROLE_INFLUENCE: [(i64, i64, i64); 17] = [
    (EV_BIRTH, R_MOTHER, 70),
    (EV_BIRTH, R_FATHER, 71),
    (EV_DEATH, R_SPOUSE_SURVIVES, 21),
    (EV_DEATH, R_PARTNER_SURVIVES, 53),
    (EV_WEDDING, R_WIFE, 72),
    (EV_WEDDING, R_HUSBAND, 73),
    (EV_WEDDING, R_MOVER, 33),
    (EV_SEPARATION, R_WIFE, 74),
    (EV_SEPARATION, R_HUSBAND, 75),
    (EV_SEPARATION, R_MOVER, 42),
    (EV_AFFAIR_START, R_PARTNER, 50),
    (EV_AFFAIR_END, R_PARTNER, 52),
    (EV_CONCEPTION, R_PREGNANT, 76),
    (EV_CONCEPTION, R_FATHER, 77),
    (EV_LOSS, R_PREGNANT, 59),
    (EV_INFECTION, R_INFECTED, 62),
    (EV_INFECTION, R_SOURCE, 63),
];

/// `(event type, influence type)` tables, in the Python's order (`output.HH_START`, …).
type ByType = &'static [(i64, i64)];
const HH_START: ByType = &[(EV_WEDDING, 35), (EV_SEPARATION, 44), (EV_IN, 26)];
/// Influence 45 ("Separation, stops, household") is never written by a run of the engines:
/// at a separation the woman (and her children) leave only a household she shares with her
/// husband, who stays (`engines/rust/src/addon.rs`, `separation`; `population.py` in the
/// Python), so no household empties at a separation. Its row stays here and in the metadata,
/// so a record in which one did would be described.
const HH_STOP: ByType = &[
    (EV_DEATH, 24),
    (EV_WEDDING, 36),
    (EV_SEPARATION, 45),
    (EV_OUT, 27),
];
const HH_JOIN: ByType = &[(EV_BIRTH, 19), (EV_WEDDING, 37), (EV_IN, 28)];
const HH_LEAVE: ByType = &[
    (EV_DEATH, 23),
    (EV_WEDDING, 38),
    (EV_SEPARATION, 46),
    (EV_OUT, 29),
];
const RES_START: ByType = &[
    (EV_BIRTH, 20),
    (EV_WEDDING, 39),
    (EV_SEPARATION, 47),
    (EV_IN, 30),
];
const RES_STOP: ByType = &[
    (EV_DEATH, 25),
    (EV_WEDDING, 40),
    (EV_SEPARATION, 48),
    (EV_OUT, 31),
];
const UNION_START: ByType = &[(EV_WEDDING, 34), (EV_AFFAIR_START, 49)];
/// A birth's union is the union of the conception: "Birth, conceived in, union" (78) always;
/// "Birth, happens in, union" (18) is added only while that union is current (`build_truth`).
const UNION_DURING: ByType = &[(EV_BIRTH, 78), (EV_CONCEPTION, 56), (EV_INFECTION, 64)];
const UNION_STOP: ByType = &[
    (EV_DEATH, 22),
    (EV_SEPARATION, 43),
    (EV_AFFAIR_END, 51),
    (EV_WEDDING, 69),
];
const PREG_STOP: ByType = &[(EV_BIRTH, 57), (EV_LOSS, 58), (EV_DEATH, 60)];

/// The text of a true cause of death (`output.CAUSE_TEXT`).
fn cause_text(c: i64) -> Text {
    Text::Fixed(if c == C_AIDS { "AIDS" } else { "Other" })
}

/// For each `(event type, influence type)` of `table`, in order, an influence of that type for
/// every row `(log event, state)` whose event has that type (`output._by_type`, with no
/// observation action and the event's observation event).
fn by_type(b: &mut Builder, ev_type: &[i64], table: ByType, rows: &[(i64, i64)]) {
    for &(et, itype) in table {
        for &(e, s) in rows {
            if at(ev_type, e) == et {
                b.influence(itype, e + 1, s, O_NONE, None);
            }
        }
    }
}

/// Sorted, without repeats (`np.union1d`, `np.unique`).
fn sorted_unique(mut v: Vec<i64>) -> Vec<i64> {
    v.sort_unstable();
    v.dedup();
    v
}

/// A marriage that ended before the record began, of a person in the record.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct EarlierMarriage {
    /// Its row in the record's unions; `None` for a row of the record's earlier marriages
    /// (`Record::e_person`: the other partner died before the run).
    pub union: Option<i64>,
    /// Its simulation key: the union's row, or the number of unions plus its row among the
    /// record's earlier marriages.
    pub key: i64,
    /// The wife (a person of the run), if she is among the run's people.
    pub wife: Option<i64>,
    /// The husband, likewise.
    pub husband: Option<i64>,
    /// When it began, years since the record's start.
    pub start: f64,
    /// When it ended (negative).
    pub end: f64,
    /// How: [`SEPARATED`], [`FEMALE_DIED`] or [`MALE_DIED`].
    pub end_type: i64,
    /// Who died, if a death ended it: `(0, person)` or `(1, the run's ID of someone not among
    /// its people)`. Marriages ended by one death (at one time) share one Death event.
    pub dead: (i64, i64),
}

/// The marriages that ended before the record began of which a partner is in the record
/// (`in_record`: a person of the run who has a state), in order: those of the record's unions
/// (a marriage neither current at the start, `current0`, nor begun in the record, that ended
/// before it), then those of its earlier marriages.
pub fn earlier_marriages(
    rec: &Record,
    current0: &[bool],
    in_record: impl Fn(i64) -> bool,
) -> Vec<EarlierMarriage> {
    let n = rec.people() as i64;
    let ends = [SEPARATED, FEMALE_DIED, MALE_DIED];
    let mut out = Vec::new();
    for u in 0..rec.unions() {
        let (f, m) = (rec.u_female[u], rec.u_male[u]);
        let (end, how) = (rec.u_end[u], rec.u_end_type[u]);
        if rec.u_type[u] == MARRIAGE
            && !current0[u]
            && rec.u_start_ev[u] < 0
            && end < 0.0
            && ends.contains(&how)
            && (in_record(f) || in_record(m))
        {
            let dead = if how == FEMALE_DIED { f } else { m };
            out.push(EarlierMarriage {
                union: Some(u as i64),
                key: u as i64,
                wife: Some(f),
                husband: Some(m),
                start: rec.u_start[u],
                end,
                end_type: how,
                dead: (0, if dead < 0 { dead + n } else { dead }),
            });
        }
    }
    for (k, &p) in rec.e_person.iter().enumerate() {
        if rec.e_end[k] < 0.0 && in_record(p) {
            let woman = at(rec.base.sex, p) == FEMALE;
            out.push(EarlierMarriage {
                union: None,
                key: (rec.unions() + k) as i64,
                wife: woman.then_some(p),
                husband: (!woman).then_some(p),
                start: rec.e_start[k],
                end: rec.e_end[k],
                end_type: rec.e_end_type[k],
                dead: (1, rec.e_partner_id[k]),
            });
        }
    }
    out
}

/// The SPEHR state IDs given to the run's people, households and unions (0 for none), indexed
/// by the run's own IDs: the second value the Python returns.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct StateIds {
    /// Each person's state (`person_state`).
    pub person: Vec<i64>,
    /// Each household's (`household_state`).
    pub household: Vec<i64>,
    /// Each union's (`union_state`).
    pub union: Vec<i64>,
}

/// Unions in the record: those current at its start and those begun in it, ascending
/// (`history.record_unions`).
pub fn record_unions(rec: &Record) -> Vec<i64> {
    let mut u = rec.unions0.to_vec();
    u.extend((0..rec.unions() as i64).filter(|&i| rec.u_start_ev[i as usize] >= 0));
    sorted_unique(u)
}

/// People in the record: those alive at its start, then everyone added after it
/// (`history.record_persons`).
pub fn record_persons(rec: &Record) -> Vec<i64> {
    let mut p = rec.base.persons0.to_vec();
    p.extend(rec.n_persons0 as i64..rec.people() as i64);
    p
}

/// The SPEHR tables of the complete history (`output.build_truth`), with timestamps from
/// `start` (seconds since 1970; [`crate::parse_date`]). Errors for an inconsistent record.
pub fn build_truth(rec: &Record, start: i64) -> Result<(Tables, StateIds), String> {
    rec.check()?;
    let r = &rec.base;
    let n = rec.people();
    let ev_type = r.ev_type;
    let roles = r.roles;
    let r_et: Vec<i64> = roles.iter().map(|x| at(ev_type, x[0])).collect();
    let pick = |f: &dyn Fn(usize) -> bool| -> Vec<[i64; 3]> {
        (0..roles.len())
            .filter(|&i| f(i))
            .map(|i| roles[i])
            .collect()
    };
    let eid = |k: i64| -> i64 {
        let n_ev = ev_type.len() as i64;
        (if k < 0 { k + n_ev } else { k }) + 1
    };
    let entry = |p: i64| at(rec.entry, p);
    let mut b = Builder::new();

    // engine event k -> Event_ID k + 1; recorded as it happens, except that a newcomer's
    // birth (elsewhere, before arriving) is recorded at the arrival
    let child_birth = |i: usize| r_et[i] == EV_BIRTH && roles[i][2] == R_CHILD;
    let nb = pick(&|i| child_birth(i) && entry(roles[i][1]) == NEWCOMER);
    let ni = pick(&|i| roles[i][2] == R_NEWCOMER);
    let mut arrive = vec![-1i64; n];
    for x in &ni {
        arrive[x[1] as usize] = x[0];
    }
    let mut ev_obs: Vec<i64> = (1..=ev_type.len() as i64).collect();
    let n_ev = ev_obs.len() as i64;
    for x in &nb {
        let k = if x[0] < 0 { x[0] + n_ev } else { x[0] };
        ev_obs[k as usize] = arrive[x[1] as usize] + 1;
    }
    for (k, &et) in ev_type.iter().enumerate() {
        b.event(event_type(et), r.ev_time[k], Some(ev_obs[k]));
    }
    let init = 1;
    b.event_text(
        init,
        ET_INITIATE,
        AT_NAME,
        Text::Fixed("Start of record"),
        init,
    );
    // a complete history holds every HIV infection of its people: with none, the analyses say
    // prevalence 0 and incidence 0, not missing (Sam, 2026-12-08; spec 4.7, 4.8, Q2)
    b.event_text(
        init,
        ET_INITIATE,
        AT_INFECTIONS,
        Text::Fixed(ALL_RECORDED),
        init,
    );
    let place = b.state(ST_PLACE);
    b.influence(1, init, place, O_NONE, None);
    b.state_text(place, ST_PLACE, AT_NAME, Text::Fixed("Study area"), init);
    let mut causes = rec.ev_cause.to_vec();
    causes.sort_by_key(|c| c[0]);
    for c in &causes {
        let e = eid(c[0]);
        b.event_text(e, ET_DEATH, AT_CAUSE, cause_text(c[1]), e);
    }

    let mv = households::moves(r);
    let ep = households::area_episodes(&mv, ev_type);

    // persons, and the event at which each entered the record
    let pers = record_persons(rec);
    let mut p_state = vec![0i64; n];
    let first = b.states(ST_PERSON, pers.len());
    for (i, &p) in pers.iter().enumerate() {
        p_state[p as usize] = first + i as i64;
    }
    let ps = |p: i64| at(&p_state, p);
    let initial = r.persons0;
    let mut entry_ev = vec![init; n];
    let born_here = pick(&|i| child_birth(i) && entry(roles[i][1]) != NEWCOMER);
    for x in &born_here {
        entry_ev[x[1] as usize] = eid(x[0]);
    }
    for x in &ni {
        entry_ev[x[1] as usize] = eid(x[0]);
    }
    let mut entry_txt = vec!["initial"; n];
    for x in &born_here {
        entry_txt[x[1] as usize] = "born";
    }
    for x in &ni {
        entry_txt[x[1] as usize] = "newcomer";
    }
    let oe = |p: i64| at(&entry_ev, p);
    for &p in &pers {
        b.state_text(ps(p), ST_PERSON, AT_NAME, Text::Name('P', p), oe(p));
    }
    for &p in &pers {
        b.state_number(ps(p), ST_PERSON, AT_SEX, at(r.sex, p), oe(p));
    }
    for &p in &pers {
        b.state_number(ps(p), ST_PERSON, AT_KEY, p, oe(p));
    }
    for &p in &pers {
        let t = Text::Fixed(at(&entry_txt, p));
        b.state_text(ps(p), ST_PERSON, AT_ENTRY, t, oe(p));
    }
    for &p in &pers {
        b.state_number(ps(p), ST_PERSON, AT_SEX_DRIVE, at(rec.sex_drive, p), oe(p));
    }
    for &p in &pers {
        b.state_number(ps(p), ST_PERSON, AT_CIRC, at(rec.circ, p), oe(p));
    }

    // enrolled at the start: observation starts for those living in the area
    for &p in initial {
        let here0 = at(r.status0, p) == RES;
        b.influence(2, init, ps(p), if here0 { O_START } else { O_NONE }, None);
    }
    let eb = b.next_event(); // births before the record
    for &p in initial {
        b.event(ET_BIRTH, at(r.dob, p), Some(init));
    }
    for (i, &p) in initial.iter().enumerate() {
        b.influence(7, eb + i as i64, ps(p), O_NONE, None);
    }
    // and their parents, where the run knows them and they are in the record, as the observed
    // database records them
    for (parents, itype) in [(r.mother, 70), (rec.father, 71)] {
        for (i, &p) in initial.iter().enumerate() {
            let parent = at(parents, p);
            if parent >= 0 && ps(parent) > 0 {
                b.influence(itype, eb + i as i64, ps(parent), O_NONE, None);
            }
        }
    }

    // births during the record: in the area (observation starts), away or elsewhere
    let starts: HashSet<i64> = (0..ep.len())
        .filter(|&i| !ep.start_init[i])
        .map(|i| ep.start_ev[i])
        .collect();
    for x in &born_here {
        let here = starts.contains(&x[0]);
        b.influence(
            7,
            eid(x[0]),
            ps(x[1]),
            if here { O_START } else { O_NONE },
            None,
        );
    }
    for x in &nb {
        b.influence(7, eid(x[0]), ps(x[1]), O_NONE, None);
    }
    // deaths: observation stops for those living in the area
    let d = pick(&|i| r_et[i] == EV_DEATH && roles[i][2] == R_DECEASED);
    let ends: HashSet<i64> = (0..ep.len())
        .filter(|&i| ep.end_kind[i] == EV_DEATH)
        .map(|i| ep.end_ev[i])
        .collect();
    for x in &d {
        let in_area = ends.contains(&x[0]);
        b.influence(
            9,
            eid(x[0]),
            ps(x[1]),
            if in_area { O_STOP } else { O_NONE },
            None,
        );
    }
    // moves out of and into the area
    for x in pick(&|i| roles[i][2] == R_MIGRANT) {
        b.influence(11, eid(x[0]), ps(x[1]), O_STOP, None);
    }
    let mi = pick(&|i| roles[i][2] == R_RETURNER || roles[i][2] == R_NEWCOMER);
    for x in &mi {
        b.influence(10, eid(x[0]), ps(x[1]), O_START, None);
    }
    for x in &mi {
        let kind = if x[2] == R_RETURNER {
            "return"
        } else {
            "first arrival"
        };
        b.event_text(
            eid(x[0]),
            ET_MOVE,
            AT_MOVE_KIND,
            Text::Fixed(kind),
            eid(x[0]),
        );
    }
    // a role played by someone not in the record has no influence: a father who died before
    // the record began (during a burn-in), of a child born in it (found by a stress test,
    // 2026-12-04: the influence named a missing state); as for a union's members, below
    for &(e_t, role, itype) in &ROLE_INFLUENCE {
        for (i, x) in roles.iter().enumerate() {
            if r_et[i] == e_t && x[2] == role && ps(x[1]) > 0 {
                b.influence(itype, eid(x[0]), ps(x[1]), O_NONE, None);
            }
        }
    }
    // the end of the record: its own event type, so the analyses know it by ID (SPEHS-4)
    let end = b.event(ET_END, r.horizon, None);
    b.event_text(end, ET_END, AT_NAME, Text::Fixed("End of record"), end);
    for i in (0..ep.len()).filter(|&i| ep.end[i].is_nan()) {
        b.influence(79, end, ps(ep.pid[i]), O_STOP, None);
    }

    // households
    let hhs = households::record_households(r);
    let mut h_state = vec![0i64; rec.households()];
    let first = b.states(ST_HOUSEHOLD, hhs.len());
    for (i, &h) in hhs.iter().enumerate() {
        h_state[h as usize] = first + i as i64;
    }
    let hs = |h: i64| at(&h_state, h);
    let sev = |h: i64| at(r.h_start_ev, h);
    let h_oe = |h: i64| if sev(h) >= 0 { eid(sev(h)) } else { init };
    for &h in &hhs {
        b.state_text(hs(h), ST_HOUSEHOLD, AT_NAME, Text::Name('H', h), h_oe(h));
    }
    for &h in &hhs {
        b.state_number(hs(h), ST_HOUSEHOLD, AT_KEY, h, h_oe(h));
    }
    for &h in hhs.iter().filter(|&&h| sev(h) < 0) {
        b.influence(3, init, hs(h), O_NONE, None);
    }
    let rows: Vec<(i64, i64)> = hhs
        .iter()
        .filter(|&&h| sev(h) >= 0)
        .map(|&h| (sev(h), hs(h)))
        .collect();
    by_type(&mut b, ev_type, HH_START, &rows);
    let eev = |h: i64| at(rec.h_end_ev, h);
    let rows: Vec<(i64, i64)> = hhs
        .iter()
        .filter(|&&h| eev(h) >= 0)
        .map(|&h| (eev(h), hs(h)))
        .collect();
    by_type(&mut b, ev_type, HH_STOP, &rows);
    if !r.moves.is_empty() {
        let leave = sorted_pairs(
            r.moves
                .iter()
                .filter(|m| m[2] >= 0 && at(rec.h_end_ev, m[2].max(0)) != m[0])
                .map(|m| (m[0], m[2])),
        );
        let rows: Vec<(i64, i64)> = leave.iter().map(|&(e, h)| (e, hs(h))).collect();
        by_type(&mut b, ev_type, HH_LEAVE, &rows);
        let join = sorted_pairs(
            r.moves
                .iter()
                .filter(|m| m[3] >= 0 && at(r.h_start_ev, m[3].max(0)) != m[0])
                .map(|m| (m[0], m[3])),
        );
        let rows: Vec<(i64, i64)> = join.iter().map(|&(e, h)| (e, hs(h))).collect();
        by_type(&mut b, ev_type, HH_JOIN, &rows);
    }

    // partnerships: those current at the start or begun in the record, and those known only
    // from a birth in the record (they ended before it began; the child was conceived in it)
    let n_u = rec.unions();
    let mut in0 = vec![false; n_u];
    for &u in rec.unions0 {
        in0[u as usize] = true;
    }
    let is_birth = |x: &[i64; 3]| x[2] == 1 && at(ev_type, x[0]) == EV_BIRTH;
    let mut first_birth = vec![-1i64; n_u];
    let mut stop_ev = vec![-1i64; n_u];
    for x in rec.uevents {
        let u = x[1] as usize;
        if is_birth(x) && first_birth[u] < 0 {
            first_birth[u] = x[0];
        }
        if x[2] == 2 && stop_ev[u] < 0 {
            stop_ev[u] = x[0];
        }
    }
    let mut uns = record_unions(rec);
    uns.extend((0..n_u as i64).filter(|&u| first_birth[u as usize] >= 0));
    let uns = sorted_unique(uns);
    let mut u_state = vec![0i64; n_u];
    let first = b.states(ST_UNION, uns.len());
    for (i, &u) in uns.iter().enumerate() {
        u_state[u as usize] = first + i as i64;
    }
    let us = |u: i64| at(&u_state, u);
    let use_ = |u: i64| at(rec.u_start_ev, u);
    let current0 = |u: i64| in0[u as usize];
    // marriages that ended before the record began: written at the end, below; those among
    // them known from a birth in the record are states here already
    let earlier = earlier_marriages(rec, &in0, |p| ps(p) > 0);
    let mut is_earlier = vec![false; n_u];
    for x in &earlier {
        if let Some(u) = x.union {
            is_earlier[u as usize] = true;
        }
    }
    // recorded at its start, at the record's start (also an earlier marriage), or at the first
    // birth that reveals it (an affair that ended before the record)
    let u_oe = |u: i64| {
        if use_(u) >= 0 {
            eid(use_(u))
        } else if current0(u) || is_earlier[u as usize] {
            init
        } else {
            eid(first_birth[u as usize])
        }
    };
    let utype = |u: i64| at(rec.u_type, u);
    let female = |u: i64| at(rec.u_female, u);
    let male = |u: i64| at(rec.u_male, u);
    for &u in &uns {
        b.state_text(us(u), ST_UNION, AT_NAME, Text::Name('U', u), u_oe(u));
    }
    for &u in &uns {
        b.state_number(us(u), ST_UNION, AT_KEY, u, u_oe(u));
    }
    for &u in &uns {
        let t = Text::Fixed(if utype(u) == MARRIAGE {
            "marriage"
        } else {
            "affair"
        });
        b.state_text(us(u), ST_UNION, AT_UNION_TYPE, t, u_oe(u));
    }
    // a partner of a union known only from a birth may not be in the record (a father who died
    // before it began): only partners in the record are members
    for (marr, (mf, mm)) in [(true, (M_WIFE, M_HUSBAND)), (false, (M_AFFAIR, M_AFFAIR))] {
        let sel: Vec<i64> = uns
            .iter()
            .copied()
            .filter(|&u| (utype(u) == MARRIAGE) == marr)
            .collect();
        for &u in sel.iter().filter(|&&u| ps(female(u)) > 0) {
            b.membership(mf, us(u), us(u), ps(female(u)), u_oe(u));
        }
        for &u in sel.iter().filter(|&&u| ps(male(u)) > 0) {
            b.membership(mm, us(u), us(u), ps(male(u)), u_oe(u));
        }
    }
    let old: Vec<i64> = uns.iter().copied().filter(|&u| current0(u)).collect();
    for &u in &old {
        b.influence(14, init, us(u), O_NONE, None);
    }
    for (ut, et, itype, wife, husband) in [
        (MARRIAGE, ET_WEDDING, 34, 72, 73),
        (AFFAIR, ET_AFFAIR_START, 49, 50, 50),
    ] {
        let o: Vec<i64> = old.iter().copied().filter(|&u| utype(u) == ut).collect();
        let e0 = b.next_event(); // started before the record
        for &u in &o {
            b.event(et, at(rec.u_start, u), Some(init));
        }
        let ids = (e0..).zip(&o);
        for (e, &u) in ids.clone() {
            b.influence(itype, e, us(u), O_NONE, None);
        }
        for (e, &u) in ids.clone() {
            b.influence(wife, e, ps(female(u)), O_NONE, None);
        }
        for (e, &u) in ids {
            b.influence(husband, e, ps(male(u)), O_NONE, None);
        }
    }
    for (action, table) in [(0, UNION_START), (1, UNION_DURING), (2, UNION_STOP)] {
        let rows: Vec<(i64, i64)> = rec
            .uevents
            .iter()
            .filter(|x| x[2] == action)
            .map(|x| (x[0], us(x[1])))
            .collect();
        by_type(&mut b, ev_type, table, &rows);
    }
    // "Birth, happens in, union" (18): only when the union is current at the birth, that is, it
    // was current at the start or began in the record, and has not stopped before the birth
    let current = |u: i64, e: i64| {
        (current0(u) || use_(u) >= 0) && (stop_ev[u as usize] < 0 || stop_ev[u as usize] > e)
    };
    let rows: Vec<(i64, i64)> = rec
        .uevents
        .iter()
        .filter(|x| is_birth(x) && current(x[1], x[0]))
        .map(|x| (x[0], us(x[1])))
        .collect();
    by_type(&mut b, ev_type, &[(EV_BIRTH, 18)], &rows);

    // residences (household memberships)
    let rs = households::residences(&mv);
    let r0 = b.states(ST_RESIDENCE, rs.len());
    let r_state = |i: usize| r0 + i as i64;
    for i in 0..rs.len() {
        let oe = if rs.start_init[i] {
            init
        } else {
            eid(rs.start_ev[i])
        };
        b.membership(M_RESIDENCE, hs(rs.hh[i]), r_state(i), ps(rs.pid[i]), oe);
    }
    for i in (0..rs.len()).filter(|&i| rs.start_init[i]) {
        b.influence(15, init, r_state(i), O_NONE, None);
    }
    let rows: Vec<(i64, i64)> = (0..rs.len())
        .filter(|&i| !rs.start_init[i])
        .map(|i| (rs.start_ev[i], r_state(i)))
        .collect();
    by_type(&mut b, ev_type, RES_START, &rows);
    let rows: Vec<(i64, i64)> = (0..rs.len())
        .filter(|&i| rs.end_ev[i] >= 0)
        .map(|i| (rs.end_ev[i], r_state(i)))
        .collect();
    by_type(&mut b, ev_type, RES_STOP, &rows);

    // pregnancies
    let g0 = rec.pregnancies0;
    let mut gs = g0.to_vec();
    gs.extend(rec.ev_pregnancy.iter().filter(|x| x[2] == 0).map(|x| x[1]));
    let gs = sorted_unique(gs);
    let mut g_state = vec![0i64; rec.pregnancies.max(1)];
    let first = b.states(ST_PREGNANCY, gs.len());
    for (i, &g) in gs.iter().enumerate() {
        let n_g = g_state.len() as i64;
        g_state[(if g < 0 { g + n_g } else { g }) as usize] = first + i as i64;
    }
    for &g in g0 {
        b.influence(67, init, at(&g_state, g), O_NONE, None);
    }
    for x in rec.ev_pregnancy.iter().filter(|x| x[2] == 0) {
        b.influence(54, eid(x[0]), at(&g_state, x[1]), O_NONE, None);
    }
    let rows: Vec<(i64, i64)> = rec
        .ev_pregnancy
        .iter()
        .filter(|x| x[2] == 2)
        .map(|x| (x[0], at(&g_state, x[1])))
        .collect();
    by_type(&mut b, ev_type, PREG_STOP, &rows);

    // infections: one state per infection event, and for people infected at the start
    let inf_ev = pick(&|i| r_et[i] == EV_INFECTION && roles[i][2] == R_INFECTED);
    let h0 = rec.hiv0;
    let i0 = b.states(ST_INFECTION, h0.len());
    for i in 0..h0.len() as i64 {
        b.influence(68, init, i0 + i, O_NONE, None);
    }
    let e0 = b.next_event();
    for &q in h0 {
        b.event(ET_INFECTION, at(r.doi, q), Some(init));
    }
    for i in 0..h0.len() as i64 {
        b.influence(61, e0 + i, i0 + i, O_NONE, None);
    }
    for (i, &q) in h0.iter().enumerate() {
        b.influence(62, e0 + i as i64, ps(q), O_NONE, None);
    }
    let i1 = b.states(ST_INFECTION, inf_ev.len());
    for (j, x) in inf_ev.iter().enumerate() {
        b.influence(61, eid(x[0]), i1 + j as i64, O_NONE, None);
    }
    let mut last: HashMap<i64, i64> = HashMap::new();
    for (i, &q) in h0.iter().enumerate() {
        last.insert(q, i0 + i as i64);
    }
    for (j, x) in inf_ev.iter().enumerate() {
        last.insert(x[1], i1 + j as i64);
    }
    for x in &d {
        if let Some(&s) = last.get(&x[1]) {
            b.influence(65, eid(x[0]), s, O_NONE, None);
        }
    }

    // earlier marriages (the module's docs): the states of those that have none yet, then the
    // weddings, then the events that ended them; all before the record, recorded at its start.
    // They come last, so that every other state and event keeps its ID
    let mut e_state: Vec<i64> = earlier.iter().map(|x| x.union.map_or(0, us)).collect();
    let fresh: Vec<usize> = (0..earlier.len()).filter(|&i| e_state[i] == 0).collect();
    let first = b.states(ST_UNION, fresh.len());
    for (j, &i) in fresh.iter().enumerate() {
        e_state[i] = first + j as i64;
    }
    let here = |p: Option<i64>| p.map(ps).filter(|&s| s > 0);
    for &i in &fresh {
        let name = Text::Name('U', earlier[i].key);
        b.state_text(e_state[i], ST_UNION, AT_NAME, name, init);
    }
    for &i in &fresh {
        b.state_number(e_state[i], ST_UNION, AT_KEY, earlier[i].key, init);
    }
    for &i in &fresh {
        let t = Text::Fixed("marriage");
        b.state_text(e_state[i], ST_UNION, AT_UNION_TYPE, t, init);
    }
    for &i in &fresh {
        if let Some(w) = here(earlier[i].wife) {
            b.membership(M_WIFE, e_state[i], e_state[i], w, init);
        }
    }
    for &i in &fresh {
        if let Some(h) = here(earlier[i].husband) {
            b.membership(M_HUSBAND, e_state[i], e_state[i], h, init);
        }
    }
    let e0 = b.next_event();
    for x in &earlier {
        b.event(ET_WEDDING, x.start, Some(init));
    }
    let wed = (e0..).zip(&earlier);
    for (e, &s) in (e0..).zip(&e_state) {
        b.influence(34, e, s, O_NONE, None);
    }
    for (e, x) in wed.clone() {
        if let Some(w) = here(x.wife) {
            b.influence(72, e, w, O_NONE, None);
        }
    }
    for (e, x) in wed {
        if let Some(h) = here(x.husband) {
            b.influence(73, e, h, O_NONE, None);
        }
    }
    let mut death: HashMap<(i64, i64, u64), i64> = HashMap::new();
    let mut end_ev = Vec::with_capacity(earlier.len());
    for x in &earlier {
        end_ev.push(if x.end_type == SEPARATED {
            b.event(ET_SEPARATION, x.end, Some(init))
        } else {
            *death
                .entry((x.dead.0, x.dead.1, x.end.to_bits()))
                .or_insert_with(|| b.event(ET_DEATH, x.end, Some(init)))
        });
    }
    for (i, x) in earlier.iter().enumerate() {
        let stops = if x.end_type == SEPARATED { 43 } else { 22 };
        b.influence(stops, end_ev[i], e_state[i], O_NONE, None);
    }
    for (i, x) in earlier.iter().enumerate() {
        // a separation separates each partner in the record; a death widows the survivor
        let (wife, husband) = match x.end_type {
            SEPARATED => (74, 75),
            _ => (21, 21),
        };
        if x.end_type != FEMALE_DIED
            && let Some(w) = here(x.wife)
        {
            b.influence(wife, end_ev[i], w, O_NONE, None);
        }
        if x.end_type != MALE_DIED
            && let Some(h) = here(x.husband)
        {
            b.influence(husband, end_ev[i], h, O_NONE, None);
        }
    }
    // mothers who died before the record (the module's docs), after everything else
    let at_start: HashSet<i64> = initial.iter().copied().collect();
    for (k, &c) in rec.m_child.iter().enumerate() {
        let (m, t) = (rec.m_mother[k], rec.m_died[k]);
        if t < 0.0 && at_start.contains(&c) && (m < 0 || ps(m) == 0) {
            let who = if m < 0 {
                (1, rec.m_mother_id[k])
            } else {
                (0, m)
            };
            let e = *death
                .entry((who.0, who.1, t.to_bits()))
                .or_insert_with(|| b.event(ET_DEATH, t, Some(init)));
            b.influence(80, e, ps(c), O_NONE, None);
        }
    }
    for (x, &s) in earlier.iter().zip(&e_state) {
        if let Some(u) = x.union {
            u_state[u as usize] = s;
        }
    }

    let ids = StateIds {
        person: p_state,
        household: h_state,
        union: u_state,
    };
    let t = b.finish(start);
    checked(&t)?;
    Ok((t, ids))
}

/// `np.unique(np.stack([a, b], 1), axis=0)`: the pairs sorted, without repeats.
fn sorted_pairs(pairs: impl Iterator<Item = (i64, i64)>) -> Vec<(i64, i64)> {
    let mut v: Vec<(i64, i64)> = pairs.collect();
    v.sort_unstable();
    v.dedup();
    v
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::analysis::{self, AgeScheme, Database};
    use crate::check::violations;
    use hdss::households;

    /// Four people in the area at the record's start, in one household: W1 (person 0), M1 (1),
    /// W2 (2) and W3 (3); M2 (4) died a year before it, in the burn-in, so he is a person of the
    /// run but not of the record.
    ///
    /// Unions: 0, W1 and M1 married from -10 to their separation at -4; 1 and 2, M2's
    /// marriages to W2 and W3, both ended by his death at -1; 3, W1 and M1 married again at
    /// -2, current; 4, an affair of W3 and M1 from -3 to -2. And two earlier marriages to people
    /// who died before the run: M1's first wife died at -15; W1 separated at -25 from a man
    /// who has died since.
    struct Fixture {
        none: Vec<i64>,
        dob: Vec<f64>,
        sex: Vec<i64>,
        hiv: Vec<bool>,
        nan: Vec<f64>,
        zeros: Vec<i64>,
        status0: Vec<i64>,
        u_female: Vec<i64>,
        u_male: Vec<i64>,
        u_type: Vec<i64>,
        u_start: Vec<f64>,
        u_end: Vec<f64>,
        u_end_type: Vec<i64>,
    }

    fn fixture() -> Fixture {
        Fixture {
            none: vec![-1; 5],
            dob: vec![-40.0; 5],
            sex: vec![0, 1, 0, 0, 1],
            hiv: vec![false; 5],
            nan: vec![f64::NAN; 5],
            zeros: vec![0; 5],
            status0: vec![RES, RES, RES, RES, 2],
            u_female: vec![0, 2, 3, 0, 3],
            u_male: vec![1, 4, 4, 1, 1],
            u_type: vec![MARRIAGE, MARRIAGE, MARRIAGE, MARRIAGE, AFFAIR],
            u_start: vec![-10.0, -8.0, -6.0, -2.0, -3.0],
            u_end: vec![-4.0, -1.0, -1.0, f64::NAN, -2.0],
            u_end_type: vec![SEPARATED, MALE_DIED, MALE_DIED, -1, SEPARATED],
        }
    }

    impl Fixture {
        fn record(&self) -> Record<'_> {
            Record {
                base: households::Record {
                    horizon: 1.0,
                    mother: &self.none,
                    dob: &self.dob,
                    sex: &self.sex,
                    hiv: &self.hiv,
                    doi: &self.nan,
                    cause: &self.zeros,
                    h_pos: &[0.5],
                    h_start: &[-10.0],
                    h_end: &[f64::NAN],
                    h_start_ev: &[-1],
                    persons0: &[0, 1, 2, 3],
                    hh0: &[0, 0, 0, 0, -1],
                    status0: &self.status0,
                    households0: &[0],
                    ev_type: &[EV_INITIATE],
                    ev_time: &[0.0],
                    moves: &[],
                    roles: &[],
                },
                sex_drive: &self.zeros,
                circ: &self.zeros,
                father: &self.none,
                entry: &self.zeros,
                h_end_ev: &[-1],
                u_female: &self.u_female,
                u_male: &self.u_male,
                u_type: &self.u_type,
                u_start: &self.u_start,
                u_end: &self.u_end,
                u_end_type: &self.u_end_type,
                u_start_ev: &self.none,
                pregnancies: 0,
                uevents: &[],
                ev_cause: &[],
                ev_pregnancy: &[],
                n_persons0: 5,
                unions0: &[3],
                pregnancies0: &[],
                hiv0: &[],
                e_person: &[1, 0],
                e_partner_id: &[77, 88],
                e_start: &[-20.0, -30.0],
                e_end: &[-15.0, -25.0],
                e_end_type: &[FEMALE_DIED, SEPARATED],
                // M1's first wife (77) was W2's mother; W3's mother, not in the run, died at
                // -12, and so did W1's, the same woman
                m_child: &[0, 2, 3],
                m_mother: &[-1, -1, -1],
                m_mother_id: &[99, 77, 99],
                m_died: &[-12.0, -15.0, -12.0],
            }
        }
    }

    /// The states an event of type `et` influences through influence type `it`, per event, in
    /// event order.
    fn through(t: &Tables, et: i64, it: i64) -> Vec<Vec<i64>> {
        let i = &t.influences;
        (0..t.events.id.len())
            .filter(|&e| t.events.type_id[e] == et)
            .map(|e| {
                (0..i.type_id.len())
                    .filter(|&k| i.event[k] == t.events.id[e] && i.type_id[k] == it)
                    .map(|k| i.state[k])
                    .collect()
            })
            .collect()
    }

    #[test]
    fn fix12_marriages_that_ended_before_the_record_are_in_the_complete_history() {
        let f = fixture();
        let (t, ids) = build_truth(&f.record(), 0).unwrap();
        assert_eq!(violations(&t), Vec::<String>::new());
        let p = &ids.person;
        assert!(p[..4].iter().all(|&s| s > 0) && p[4] == 0);
        // unions 0 to 3 are states (the affair is not), and the two earlier marriages to
        // people not in the run, with the keys 5 and 6
        let unions = t.states.type_id.iter().filter(|&&x| x == ST_UNION).count();
        assert_eq!(unions, 6);
        assert!(ids.union[..4].iter().all(|&s| s > 0) && ids.union[4] == 0);
        let last = t.states.id.len() as i64;
        let key = |s: i64| -> i64 {
            let n = &t.state_numbers;
            let k = (0..n.len()).find(|&k| n.id[k] == s && n.attribute[k] == AT_KEY);
            n.value[k.unwrap()]
        };
        assert_eq!((key(last - 1), key(last)), (5, 6));
        // six weddings, all before the record: each starts its union and marries the partners
        // who are in the record (M2 is not: his wives' weddings have no husband)
        assert_eq!(through(&t, ET_WEDDING, 34).concat().len(), 6);
        let wives: Vec<i64> = through(&t, ET_WEDDING, 72).concat();
        let husbands: Vec<i64> = through(&t, ET_WEDDING, 73).concat();
        assert_eq!(wives, vec![p[0], p[0], p[2], p[3], p[0]]);
        assert_eq!(husbands, vec![p[1], p[1], p[1]]);
        // the ends: two separations (74 on the wife, 75 on a husband in the record) and two
        // deaths; M2's one death stops both his marriages and widows both wives
        assert_eq!(
            through(&t, ET_SEPARATION, 43),
            vec![vec![ids.union[0]], vec![last]]
        );
        assert_eq!(through(&t, ET_SEPARATION, 74), vec![vec![p[0]], vec![p[0]]]);
        assert_eq!(through(&t, ET_SEPARATION, 75), vec![vec![p[1]], vec![]]);
        assert_eq!(
            through(&t, ET_DEATH, 22),
            vec![vec![ids.union[1], ids.union[2]], vec![last - 1], vec![]]
        );
        assert_eq!(
            through(&t, ET_DEATH, 21),
            vec![vec![p[2], p[3]], vec![p[1]], vec![]]
        );
        // the mothers who died before the record: the death that widowed M1 took W2's mother;
        // another, of a woman in no marriage of the record, took W1's and W3's
        assert_eq!(
            through(&t, ET_DEATH, 80),
            vec![vec![], vec![p[2]], vec![p[0], p[3]]]
        );
        // no death stops a person: the dead are not in the record
        assert!(through(&t, ET_DEATH, 9).concat().is_empty());
        // every wedding and end is before the record, and recorded at its start (event 1)
        let e = &t.events;
        for k in 0..e.id.len() {
            if [ET_WEDDING, ET_SEPARATION, ET_DEATH].contains(&e.type_id[k]) {
                assert!(e.timestamp[k] < 0 && e.obs_event[k] == 1);
            }
        }
        // members: in the record only (five wives' and three husbands' memberships)
        let m = &t.memberships;
        let of = |ty: i64| m.type_id.iter().filter(|&&x| x == ty).count();
        assert_eq!((of(M_WIFE), of(M_HUSBAND), of(M_AFFAIR)), (5, 3, 0));

        // the analyses: on the first day W1 and M1 are married, W2 and W3 formerly married;
        // the partners are of the current marriage only; nothing before the record is an
        // event of it
        let a = analysis::analyse_default(&Database::from_tables(&t), 0, AgeScheme::Standard);
        let a = a.unwrap();
        let persons = |status: &str, sex: &str| -> i64 {
            (0..a.marital.persons.len())
                .filter(|&k| {
                    a.strings.get(a.marital.status[k]) == status
                        && a.strings.get(a.marital.cells.sex[k]) == sex
                })
                .map(|k| a.marital.persons[k])
                .sum()
        };
        assert_eq!(persons("married, 1 spouse", "Female"), 1);
        assert_eq!(persons("formerly married", "Female"), 2);
        assert_eq!(persons("married, 1 spouse", "Male"), 1);
        assert_eq!(persons("never married", "Female"), 0);
        assert_eq!(a.partners.union, vec![ids.union[3], ids.union[3]]);
        // on the first day the three women's mothers are dead, and M1's is unknown
        let m = &a.mothers;
        let of = |k: usize| m.counts[k].iter().sum::<i64>();
        assert_eq!((of(0), of(3), of(4)), (4, 3, 1));
        assert_eq!(a.event_rates.events.iter().sum::<i64>(), 0);
        assert_eq!(a.rates.deaths.iter().sum::<i64>(), 0);
    }

    #[test]
    fn earlier_marriages_are_those_of_people_in_the_record() {
        let f = fixture();
        let rec = f.record();
        let all = earlier_marriages(&rec, &[false, false, false, true, false], |_| true);
        let unions: Vec<Option<i64>> = all.iter().map(|x| x.union).collect();
        assert_eq!(unions, vec![Some(0), Some(1), Some(2), None, None]);
        assert_eq!(all[1].dead, all[2].dead);
        assert_eq!((all[3].wife, all[3].husband), (None, Some(1)));
        assert_eq!((all[4].wife, all[4].husband), (Some(0), None));
        // with no one in the record there is none; a current marriage is not earlier
        assert!(earlier_marriages(&rec, &[false; 5], |_| false).is_empty());
        let none = earlier_marriages(&rec, &[true; 5], |p| p == 2);
        assert!(none.is_empty());
    }
}
