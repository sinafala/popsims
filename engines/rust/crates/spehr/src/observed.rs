//! What the household HDSS recorded (`output.build_observed`, `output.rounds_table`): every
//! recorded event points to the visit that recorded it (`Observation_Event_ID`); deaths carry
//! the verbal autopsy's cause; HIV tests are events with their result. Affairs, conceptions and
//! infections are not observed.
//!
//! Observation actions sit on the person states: an interval starts at birth (a baby born
//! inside one of its mother's observed intervals) or at the first observation (enrollment, or
//! the first observation after moving in), and stops at a recorded death, a recorded
//! out-migration (its reported date) or the last observation. Every Start is followed by a Stop
//! (fix 10 in the crate's docs): a period with a single observation, and no birth, death or
//! departure recorded, gets both at that visit, so it is the instant [t, t] the HDSS's period
//! is. The SQL analyses (`spehr_sql.py`) pair a Start or Stop-Start with the next Stop-Start or
//! Stop at a *later* time, so such an interval adds no time, as in the HDSS's rates; without the
//! Stop, the person's observation would be left open. A residence observed once gets the same
//! Start and Stop.
//!
//! The rows are made table by table, in the order of the Python they were ported from.
//! Searches over the observations compare (person, time) exactly (fix 2 of the `hdss` crate's
//! `households` module; the Python searched double keys `person · BIG + t`).

use std::cmp::Ordering;
use std::collections::{BTreeMap, HashMap};

use hdss::households::{VA_AIDS, VA_OTHER};

use crate::codes::*;
use crate::input::{Observed, Record, at, ok_index};
use crate::schema::*;
use crate::tables::{Builder, Tables, Text, timestamps};
use crate::truth::{StateIds, record_unions};

/// numpy's `<` for sorting and searching doubles: NaN after every number.
fn lt(a: f64, b: f64) -> bool {
    a < b || (b.is_nan() && !a.is_nan())
}

/// numpy's order of doubles.
fn order(a: f64, b: f64) -> Ordering {
    if lt(a, b) {
        Ordering::Less
    } else if lt(b, a) {
        Ordering::Greater
    } else {
        Ordering::Equal
    }
}

/// `np.maximum`: NaN if either is.
fn maximum(a: f64, b: f64) -> f64 {
    if a >= b || a.is_nan() { a } else { b }
}

/// `np.minimum`: NaN if either is.
fn minimum(a: f64, b: f64) -> f64 {
    if a <= b || a.is_nan() { a } else { b }
}

/// Per round: the A_Rounds table (`output.rounds_table`). Times in years since the start.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Rounds {
    /// The round, 0 (the initial census) on.
    pub round: Vec<i64>,
    /// Start of the round's fieldwork.
    pub start: Vec<f64>,
    /// Its end.
    pub end: Vec<f64>,
    /// Its found rate.
    pub found_rate: Vec<f64>,
    /// Households visited.
    pub households_visited: Vec<i64>,
    /// Households found.
    pub households_found: Vec<i64>,
    /// People observed.
    pub people_observed: Vec<i64>,
    /// HIV tests offered.
    pub tests_offered: Vec<i64>,
    /// HIV tests done (not refused).
    pub tests_done: Vec<i64>,
}

/// `np.bincount(rounds, minlength=r_count)[:r_count]` for rounds known to be non-negative.
fn count_rounds(rounds: impl Iterator<Item = i64>, r_count: usize) -> Vec<i64> {
    let mut k = vec![0i64; r_count];
    for r in rounds {
        if let Some(c) = k.get_mut(r as usize) {
            *c += 1;
        }
    }
    k
}

/// The rounds of an observation (`output.rounds_table`). Errors where numpy would: a negative
/// round, or a visit out of range.
pub fn rounds_table(ob: &Observed) -> Result<Rounds, String> {
    let v = &ob.visits;
    let nv = v.round.len();
    if v.found.len() != nv || ob.tests.result.len() != ob.tests.visit.len() {
        return Err("the visits' or tests' columns differ in length".into());
    }
    if ob
        .obs
        .visit
        .iter()
        .chain(ob.tests.visit)
        .any(|&i| !ok_index(i, nv))
    {
        return Err("an observation's or test's visit is out of range".into());
    }
    if v.round.iter().any(|&r| r < 0) {
        return Err("a visit's round is negative".into());
    }
    let r_count = ob.p_round.len();
    let round_of = |i: i64| at(v.round, i);
    let tested = ob.tests.visit.iter().zip(ob.tests.result);
    Ok(Rounds {
        round: (0..r_count as i64).collect(),
        start: (0..r_count).map(|r| r as f64 * ob.cycle).collect(),
        end: (0..r_count)
            .map(|r| r as f64 * ob.cycle + ob.fieldwork)
            .collect(),
        found_rate: ob.p_round.to_vec(),
        households_visited: count_rounds(v.round.iter().copied(), r_count),
        households_found: count_rounds(
            (0..nv).filter(|&i| v.found[i]).map(|i| v.round[i]),
            r_count,
        ),
        people_observed: count_rounds(ob.obs.visit.iter().map(|&i| round_of(i)), r_count),
        tests_offered: count_rounds(ob.tests.visit.iter().map(|&i| round_of(i)), r_count),
        tests_done: count_rounds(
            tested.filter(|(_, r)| **r >= 0).map(|(&i, _)| round_of(i)),
            r_count,
        ),
    })
}

/// A_Rounds with its times as timestamps from `start`.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct RoundsTable {
    /// The rounds.
    pub rounds: Rounds,
    /// `Start_Timestamp` (seconds since 1970, [`NAT`](crate::tables::NAT) for none).
    pub start_timestamp: Vec<i64>,
    /// `End_Timestamp`.
    pub end_timestamp: Vec<i64>,
}

/// The rank of each row among the consecutive rows of the same person, from 1
/// (`output._rank_within`).
fn rank_within(pid: &[i64]) -> Vec<i64> {
    let mut rank = Vec::with_capacity(pid.len());
    for i in 0..pid.len() {
        let r = if i > 0 && pid[i] == pid[i - 1] {
            rank[i - 1] + 1
        } else {
            1
        };
        rank.push(r);
    }
    rank
}

/// The observations, sorted by person and time, searchable by (person, time) exactly
/// (`output._first_obs_in`).
struct ObsIndex<'a> {
    pid: &'a [i64],
    t: &'a [f64],
}

impl ObsIndex<'_> {
    /// Index of the first observation of `who` in [t_from, t_to), or -1 (none if `t_from` is
    /// NaN).
    fn first_in(&self, who: i64, t_from: f64, t_to: f64) -> i64 {
        // the first observation at or after (who, t_from), by binary search
        let before = |i: usize| self.pid[i] < who || (self.pid[i] == who && lt(self.t[i], t_from));
        let (mut lo, mut hi) = (0, self.pid.len());
        while lo < hi {
            let mid = lo + (hi - lo) / 2;
            if before(mid) {
                lo = mid + 1;
            } else {
                hi = mid;
            }
        }
        let ok = lo < self.pid.len() && self.pid[lo] == who && self.t[lo] < t_to;
        if ok { lo as i64 } else { -1 }
    }

    /// The first observation of a woman or a man in [t_from, t_to), the woman's on a tie, or
    /// `None` (the Python's `tw`, `th`, `np.where(tw <= th, jw, jh)`).
    fn first_of_couple(&self, w: i64, h: i64, t_from: f64, t_to: f64) -> Option<usize> {
        let jw = self.first_in(w, t_from, t_to);
        let jh = self.first_in(h, t_from, t_to);
        let time = |j: i64| {
            if j >= 0 {
                self.t[j as usize]
            } else {
                f64::INFINITY
            }
        };
        let (tw, th) = (time(jw), time(jh));
        if !minimum(tw, th).is_finite() {
            return None;
        }
        Some(if tw <= th { jw } else { jh } as usize)
    }
}

/// The SPEHR tables of what the HDSS recorded, with A_Rounds (`output.build_observed`), with
/// timestamps from `start` (seconds since 1970). Errors for an inconsistent record or
/// observation.
pub fn build_observed(
    rec: &Record,
    ob: &Observed,
    start: i64,
) -> Result<(Tables, RoundsTable, StateIds), String> {
    rec.check()?;
    ob.check(rec)?;
    let r = &rec.base;
    let n = rec.people();
    let hz = ob.horizon;
    let (vis, obs, ep, per) = (&ob.visits, &ob.obs, &ob.episodes, &ob.periods);
    let mut b = Builder::new();

    let init = b.event(ET_INITIATE, 0.0, None);
    b.event_text(
        init,
        ET_INITIATE,
        AT_NAME,
        Text::Fixed("Start of HDSS"),
        init,
    );
    let place = b.state(ST_PLACE);
    b.influence(1, init, place, O_NONE, None);
    b.state_text(place, ST_PLACE, AT_NAME, Text::Fixed("Study area"), init);

    let nv = vis.t.len() as i64;
    let v0 = b.next_event();
    for &t in vis.t {
        b.event(ET_OBSERVATION, t, None);
    }
    let v_eid = |i: i64| v0 + if i < 0 { i + nv } else { i };
    for (i, &round) in vis.round.iter().enumerate() {
        let e = v_eid(i as i64);
        b.event_number(e, ET_OBSERVATION, AT_ROUND, round, e);
    }
    for (i, &found) in vis.found.iter().enumerate() {
        let e = v_eid(i as i64);
        b.event_number(e, ET_OBSERVATION, AT_FOUND, found as i64, e);
    }

    let fv: Vec<usize> = (0..vis.found.len()).filter(|&i| vis.found[i]).collect();
    let mut first_fv: BTreeMap<i64, usize> = BTreeMap::new();
    for &i in &fv {
        first_fv.entry(vis.hh[i]).or_insert(i);
    }
    let mut h_state = vec![0i64; rec.households()];
    let first = b.states(ST_HOUSEHOLD, first_fv.len());
    for (i, &h) in first_fv.keys().enumerate() {
        h_state[h as usize] = first + i as i64;
    }
    let hs = |h: i64| at(&h_state, h);
    for (&h, &i) in &first_fv {
        let oe = v_eid(i as i64);
        b.state_text(hs(h), ST_HOUSEHOLD, AT_NAME, Text::Name('H', h), oe);
    }
    for (&h, &i) in &first_fv {
        b.state_number(hs(h), ST_HOUSEHOLD, AT_KEY, h, v_eid(i as i64));
    }
    // a household's observation starts at the first visit that found it and stops at the last,
    // as a person's does; a single visit starts and stops it at once (fix 11)
    let mut last_fv: BTreeMap<i64, usize> = BTreeMap::new();
    for &i in &fv {
        last_fv.insert(vis.hh[i], i);
    }
    for &i in &fv {
        let (h, e) = (vis.hh[i], v_eid(i as i64));
        let starts = first_fv.get(&h) == Some(&i);
        let stops = last_fv.get(&h) == Some(&i);
        match (starts, stops) {
            (true, true) => {
                b.influence(6, e, hs(h), O_START, None);
                b.influence(6, e, hs(h), O_STOP, None);
            }
            (true, false) => b.influence(6, e, hs(h), O_START, None),
            (false, true) => b.influence(6, e, hs(h), O_STOP, None),
            (false, false) => b.influence(6, e, hs(h), O_STOPSTART, None),
        }
    }
    // a missed visit, only after the household's first successful one (fix 6): the HDSS
    // cannot know of a household before it finds it
    for i in 0..vis.hh.len() {
        let known = first_fv
            .get(&vis.hh[i])
            .is_some_and(|&f| lt(vis.t[f], vis.t[i]));
        if !vis.found[i] && known {
            b.influence(17, v_eid(i as i64), hs(vis.hh[i]), O_NONE, None);
        }
    }

    let np_ = per.pid.len();
    let first_p: Vec<usize> = (0..np_)
        .filter(|&i| i == 0 || per.pid[i] != per.pid[i - 1])
        .collect();
    let reg: Vec<i64> = first_p.iter().map(|&i| per.pid[i]).collect();
    let mut p_state = vec![0i64; n];
    let first = b.states(ST_PERSON, reg.len());
    for (i, &p) in reg.iter().enumerate() {
        p_state[p as usize] = first + i as i64;
    }
    let ps = |p: i64| at(&p_state, p);
    let oe: Vec<i64> = first_p
        .iter()
        .map(|&k| {
            let fe = per.first_ep[k];
            v_eid(if per.from_birth[k] {
                at(ep.report_v, fe)
            } else {
                at(ep.first_v, fe)
            })
        })
        .collect();
    for (i, &p) in reg.iter().enumerate() {
        b.state_text(ps(p), ST_PERSON, AT_NAME, Text::Name('P', p), oe[i]);
    }
    for (i, &p) in reg.iter().enumerate() {
        b.state_number(ps(p), ST_PERSON, AT_SEX, at(r.sex, p), oe[i]);
    }
    for (i, &p) in reg.iter().enumerate() {
        b.state_number(ps(p), ST_PERSON, AT_KEY, p, oe[i]);
    }

    let eb = b.next_event();
    for (i, &p) in reg.iter().enumerate() {
        b.event(ET_BIRTH, at(r.dob, p), Some(oe[i]));
    }
    for (i, &p) in reg.iter().enumerate() {
        let fb = per.from_birth[first_p[i]];
        let action = if fb { O_START } else { O_NONE };
        b.influence(7, eb + i as i64, ps(p), action, None);
    }
    for (parents, itype) in [(r.mother, 70), (rec.father, 71)] {
        for (i, &p) in reg.iter().enumerate() {
            let parent = at(parents, p);
            if parent >= 0 && ps(parent) > 0 {
                b.influence(itype, eb + i as i64, ps(parent), O_NONE, None);
            }
        }
    }

    let n_all = ep.period.iter().max().map_or(0, |&m| m as usize + 1);
    let mut row_of = vec![-1i64; n_all];
    for (i, &fe) in per.first_ep.iter().enumerate() {
        row_of[at(ep.period, fe) as usize] = i as i64;
    }
    let o_row: Vec<i64> = obs
        .ep
        .iter()
        .map(|&e| row_of[at(ep.period, e) as usize])
        .collect();
    let no = o_row.len();
    let first_o: Vec<bool> = (0..no)
        .map(|i| i == 0 || o_row[i] != o_row[i - 1])
        .collect();
    for i in 0..no {
        let last = i + 1 == no || first_o[i + 1];
        let row = o_row[i];
        let starts = first_o[i] && !at(per.from_birth, row);
        let stops = last && at(per.stop_kind, row) == EV_OBS;
        let e = v_eid(obs.visit[i]);
        let s = ps(obs.pid[i]);
        match (starts, stops) {
            // a single observation, and nothing else recorded: the period [t, t] (fix 10)
            (true, true) => {
                b.influence(5, e, s, O_START, Some(e));
                b.influence(5, e, s, O_STOP, Some(e));
            }
            (true, false) => b.influence(5, e, s, O_START, Some(e)),
            (false, true) => b.influence(5, e, s, O_STOP, Some(e)),
            (false, false) => b.influence(5, e, s, O_STOPSTART, Some(e)),
        }
    }

    // deaths (with the verbal autopsy cause) and departures, at their dates
    let mut death_event: HashMap<i64, i64> = HashMap::new();
    for (flag, et, itype) in [(per.death, ET_DEATH, 9), (per.out, ET_MOVE, 11)] {
        let k: Vec<usize> = (0..np_).filter(|&i| flag[i]).collect();
        let rv: Vec<i64> = k.iter().map(|&i| v_eid(per.stop_v[i])).collect();
        let ed = b.next_event();
        for (j, &i) in k.iter().enumerate() {
            b.event(et, per.end[i], Some(rv[j]));
        }
        for (j, &i) in k.iter().enumerate() {
            b.influence(itype, ed + j as i64, ps(per.pid[i]), O_STOP, Some(rv[j]));
        }
        if et == ET_DEATH {
            for (j, &i) in k.iter().enumerate() {
                death_event.insert(per.pid[i], ed + j as i64);
            }
            for j in (0..k.len()).filter(|&j| ob.va.done[j]) {
                let cause = match ob.va.cause[j] {
                    VA_AIDS => "AIDS",
                    VA_OTHER => "Other",
                    _ => "",
                };
                b.event_text(ed + j as i64, ET_DEATH, AT_VA, Text::Fixed(cause), rv[j]);
            }
        }
    }

    let k: Vec<usize> = (0..np_)
        .filter(|&i| per.start_kind[i] == EV_IN && !per.from_birth[i])
        .collect();
    let a_vis: Vec<i64> = k
        .iter()
        .map(|&i| v_eid(at(ep.first_v, per.first_ep[i])))
        .collect();
    let ea = b.next_event();
    for (j, &i) in k.iter().enumerate() {
        b.event(ET_MOVE, at(ep.start, per.first_ep[i]), Some(a_vis[j]));
    }
    for (j, &i) in k.iter().enumerate() {
        b.influence(10, ea + j as i64, ps(per.pid[i]), O_NONE, Some(a_vis[j]));
    }
    // "Move kind" is what the HDSS knows (intended, not a bug): an arrival is a return only if
    // the HDSS saw the person in the area before (an earlier observed period). A returner it
    // never saw before is a first arrival to it, though the truth database calls the same
    // move a return.
    let rank = rank_within(per.pid);
    for (j, &i) in k.iter().enumerate() {
        let kind = if rank[i] > 1 {
            "return"
        } else {
            "first arrival"
        };
        b.event_text(
            ea + j as i64,
            ET_MOVE,
            AT_MOVE_KIND,
            Text::Fixed(kind),
            a_vis[j],
        );
    }

    // HIV tests
    let ts = &ob.tests;
    if !ts.pid.is_empty() {
        let tv: Vec<i64> = ts.visit.iter().map(|&v| v_eid(v)).collect();
        let et0 = b.next_event();
        for (j, &t) in ts.t.iter().enumerate() {
            b.event(ET_TEST, t, Some(tv[j]));
        }
        for (j, &p) in ts.pid.iter().enumerate() {
            b.influence(66, et0 + j as i64, ps(p), O_NONE, Some(tv[j]));
        }
        for (j, &res) in ts.result.iter().enumerate() {
            let text = match res {
                1 => "positive",
                0 => "negative",
                _ => "refused",
            };
            b.event_text(et0 + j as i64, ET_TEST, AT_RESULT, Text::Fixed(text), tv[j]);
        }
    }

    // marriages (affairs are not observed): recorded when a spouse is observed
    let idx = ObsIndex {
        pid: obs.pid,
        t: obs.t,
    };
    let female = |u: i64| at(rec.u_female, u);
    let male = |u: i64| at(rec.u_male, u);
    let uns: Vec<i64> = record_unions(rec)
        .into_iter()
        .filter(|&u| at(rec.u_type, u) == MARRIAGE)
        .collect();
    let mut u_ok = Vec::new();
    let mut jfirst = Vec::new();
    for &u in &uns {
        let (us, ue) = (at(rec.u_start, u), at(rec.u_end, u));
        let ue_ = if ue.is_finite() { ue } else { hz };
        if let Some(j) = idx.first_of_couple(female(u), male(u), maximum(us, 0.0), ue_) {
            u_ok.push(u);
            jfirst.push(j);
        }
    }
    let mut u_state = vec![0i64; rec.unions()];
    let first = b.states(ST_UNION, u_ok.len());
    for (i, &u) in u_ok.iter().enumerate() {
        u_state[u as usize] = first + i as i64;
    }
    let ust = |u: i64| at(&u_state, u);
    let rv: Vec<i64> = jfirst.iter().map(|&j| v_eid(obs.visit[j])).collect();
    for (i, &u) in u_ok.iter().enumerate() {
        b.state_text(ust(u), ST_UNION, AT_NAME, Text::Name('U', u), rv[i]);
    }
    for (i, &u) in u_ok.iter().enumerate() {
        b.state_number(ust(u), ST_UNION, AT_KEY, u, rv[i]);
    }
    for (i, &u) in u_ok.iter().enumerate() {
        let t = Text::Fixed("marriage");
        b.state_text(ust(u), ST_UNION, AT_UNION_TYPE, t, rv[i]);
    }
    let ew = b.next_event();
    for (i, &u) in u_ok.iter().enumerate() {
        b.event(ET_WEDDING, at(rec.u_start, u), Some(rv[i]));
    }
    for (i, &u) in u_ok.iter().enumerate() {
        b.influence(34, ew + i as i64, ust(u), O_NONE, Some(rv[i]));
    }
    for (spouse, mtype, itype) in [(rec.u_female, M_WIFE, 72), (rec.u_male, M_HUSBAND, 73)] {
        let k: Vec<usize> = (0..u_ok.len())
            .filter(|&i| ps(at(spouse, u_ok[i])) > 0)
            .collect();
        for &i in &k {
            let s = ps(at(spouse, u_ok[i]));
            b.influence(itype, ew + i as i64, s, O_NONE, Some(rv[i]));
        }
        for &i in &k {
            let (u, s) = (u_ok[i], ps(at(spouse, u_ok[i])));
            b.membership(mtype, ust(u), ust(u), s, rv[i]);
        }
    }
    let end_type = |u: i64| at(rec.u_end_type, u);
    let mut sep = Vec::new();
    for &u in u_ok.iter().filter(|&&u| end_type(u) == SEPARATED) {
        let t_sep = at(rec.u_end, u);
        if let Some(j) = idx.first_of_couple(female(u), male(u), t_sep, hz + 1.0) {
            sep.push((u, t_sep, v_eid(obs.visit[j])));
        }
    }
    let es = b.next_event();
    for &(_, t_sep, rv) in &sep {
        b.event(ET_SEPARATION, t_sep, Some(rv));
    }
    for (i, &(u, _, rv)) in sep.iter().enumerate() {
        b.influence(43, es + i as i64, ust(u), O_NONE, Some(rv));
    }
    for (spouse, itype) in [(rec.u_female, 74), (rec.u_male, 75)] {
        for (i, &(u, _, rv)) in sep.iter().enumerate() {
            let s = ps(at(spouse, u));
            if s > 0 {
                b.influence(itype, es + i as i64, s, O_NONE, Some(rv));
            }
        }
    }
    for &u in &u_ok {
        let dead = match end_type(u) {
            FEMALE_DIED => female(u),
            MALE_DIED => male(u),
            _ => continue,
        };
        if let Some(&e) = death_event.get(&dead) {
            b.influence(22, e, ust(u), O_NONE, None);
        }
    }

    if !obs.res.is_empty() {
        // np.lexsort((t, res)): by residence, then time, stably
        let mut sorted: Vec<usize> = (0..obs.res.len()).collect();
        sorted.sort_by(|&a, &c| {
            obs.res[a]
                .cmp(&obs.res[c])
                .then_with(|| order(obs.t[a], obs.t[c]))
        });
        let rr: Vec<i64> = sorted.iter().map(|&i| obs.res[i]).collect();
        let m = rr.len();
        let f: Vec<bool> = (0..m).map(|i| i == 0 || rr[i] != rr[i - 1]).collect();
        let lst: Vec<bool> = (0..m).map(|i| i + 1 == m || f[i + 1]).collect();
        let rs = &ob.residences;
        let ids: Vec<i64> = (0..m).filter(|&i| f[i]).map(|i| rr[i]).collect();
        let r0 = b.states(ST_RESIDENCE, ids.len());
        let visit_at = |i: usize| v_eid(obs.visit[sorted[i]]);
        let ef: Vec<i64> = (0..m).filter(|&i| f[i]).map(visit_at).collect();
        let el: Vec<i64> = (0..m).filter(|&i| lst[i]).map(visit_at).collect();
        for (j, &id) in ids.iter().enumerate() {
            let hh = hs(at(rs.hh, id));
            b.membership(M_RESIDENCE, hh, r0 + j as i64, ps(at(rs.pid, id)), ef[j]);
        }
        for (j, &e) in ef.iter().enumerate() {
            b.influence(16, e, r0 + j as i64, O_START, Some(e));
        }
        // every residence's observation stops at its last observation, at its first if it
        // was observed once (as a period's, fix 10)
        for (j, &e) in el.iter().enumerate() {
            b.influence(16, e, r0 + j as i64, O_STOP, Some(e));
        }
    }

    let rounds = rounds_table(ob)?;
    let table = RoundsTable {
        start_timestamp: timestamps(&rounds.start, start),
        end_timestamp: timestamps(&rounds.end, start),
        rounds,
    };
    let ids = StateIds {
        person: p_state,
        household: h_state,
        union: u_state,
    };
    let t = b.finish(start);
    crate::check::checked(&t)?;
    Ok((t, table, ids))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ranks_count_consecutive_rows() {
        assert_eq!(rank_within(&[3, 3, 5, 5, 5, 3]), vec![1, 2, 1, 2, 3, 1]);
        assert!(rank_within(&[]).is_empty());
    }

    #[test]
    fn first_observation_in_a_window() {
        // person 1 seen at 0.5 and 1.5, person 2 at 0.2
        let (pid, t) = (vec![1, 1, 2], vec![0.5, 1.5, 0.2]);
        let idx = ObsIndex { pid: &pid, t: &t };
        assert_eq!(idx.first_in(1, 0.0, 2.0), 0);
        assert_eq!(idx.first_in(1, 0.6, 2.0), 1);
        assert_eq!(idx.first_in(1, 0.6, 1.5), -1);
        assert_eq!(idx.first_in(2, 0.0, 1.0), 2);
        assert_eq!(idx.first_in(3, 0.0, 1.0), -1);
        assert_eq!(idx.first_in(1, f64::NAN, 1.0), -1);
        // the woman's on a tie, else the earlier
        assert_eq!(idx.first_of_couple(1, 2, 0.0, 2.0), Some(2));
        assert_eq!(idx.first_of_couple(2, 1, 0.0, 2.0), Some(2));
        assert_eq!(idx.first_of_couple(3, 4, 0.0, 2.0), None);
    }

    // ------------------------------------------------------------ the fixes, one by one

    use crate::truth::build_truth;
    use hdss::fieldwork::Fieldwork;
    use hdss::households::{self, Given, HouseholdObservation, Serosurvey, VerbalAutopsy};

    /// A woman (person 0, household 0 at place 0.5, visited at 0.125 + 0.5 r) who has a baby
    /// (person 3) at 0.6 and dies at 1.3; a man (person 1, household 1 at place 0, visited at
    /// 0.5 r); a man away at the start (person 2) who returns to household 1 at 0.7. Two years.
    struct Fixture {
        mother: Vec<i64>,
        dob: Vec<f64>,
        sex: Vec<i64>,
        hiv: Vec<bool>,
        doi: Vec<f64>,
        cause: Vec<i64>,
        h_pos: Vec<f64>,
        h_start: Vec<f64>,
        h_end: Vec<f64>,
        h_start_ev: Vec<i64>,
        persons0: Vec<i64>,
        hh0: Vec<i64>,
        status0: Vec<i64>,
        households0: Vec<i64>,
        ev_type: Vec<i64>,
        ev_time: Vec<f64>,
        moves: Vec<[i64; 4]>,
        roles: Vec<[i64; 3]>,
        zeros: Vec<i64>,
        father: Vec<i64>,
        entry: Vec<i64>,
        h_end_ev: Vec<i64>,
        ev_cause: Vec<[i64; 2]>,
    }

    fn fixture() -> Fixture {
        Fixture {
            mother: vec![-1, -1, -1, 0],
            dob: vec![-25.0, -30.0, -20.0, 0.6],
            sex: vec![0, 1, 1, 0],
            hiv: vec![false; 4],
            doi: vec![f64::NAN; 4],
            cause: vec![C_OTHER, 0, 0, 0],
            h_pos: vec![0.5, 0.0],
            h_start: vec![-10.0, -5.0],
            h_end: vec![f64::NAN, f64::NAN],
            h_start_ev: vec![-1, -1],
            persons0: vec![0, 1, 2],
            hh0: vec![0, 1, -1, -1],
            status0: vec![RES, RES, 1, RES],
            households0: vec![0, 1],
            // 0 start, 1 birth, 2 return, 3 death
            ev_type: vec![EV_INITIATE, EV_BIRTH, EV_IN, EV_DEATH],
            ev_time: vec![0.0, 0.6, 0.7, 1.3],
            moves: vec![[1, 3, -1, 0], [2, 2, -1, 1], [3, 0, 0, -1]],
            roles: vec![
                [1, 3, R_CHILD],
                [1, 0, R_MOTHER],
                [2, 2, R_RETURNER],
                [3, 0, R_DECEASED],
            ],
            zeros: vec![0; 4],
            father: vec![-1; 4],
            entry: vec![0, 0, 0, 1],
            h_end_ev: vec![-1, -1],
            ev_cause: vec![[3, C_OTHER]],
        }
    }

    impl Fixture {
        fn record(&self) -> Record<'_> {
            Record {
                base: households::Record {
                    horizon: 2.0,
                    mother: &self.mother,
                    dob: &self.dob,
                    sex: &self.sex,
                    hiv: &self.hiv,
                    doi: &self.doi,
                    cause: &self.cause,
                    h_pos: &self.h_pos,
                    h_start: &self.h_start,
                    h_end: &self.h_end,
                    h_start_ev: &self.h_start_ev,
                    persons0: &self.persons0,
                    hh0: &self.hh0,
                    status0: &self.status0,
                    households0: &self.households0,
                    ev_type: &self.ev_type,
                    ev_time: &self.ev_time,
                    moves: &self.moves,
                    roles: &self.roles,
                },
                sex_drive: &self.zeros,
                circ: &self.zeros,
                father: &self.father,
                entry: &self.entry,
                h_end_ev: &self.h_end_ev,
                u_female: &[],
                u_male: &[],
                u_type: &[],
                u_start: &[],
                u_end: &[],
                u_end_type: &[],
                u_start_ev: &[],
                pregnancies: 0,
                uevents: &[],
                ev_cause: &self.ev_cause,
                ev_pregnancy: &[],
                n_persons0: 3,
                unions0: &[],
                pregnancies0: &[],
                hiv0: &[],
                e_person: &[],
                e_partner_id: &[],
                e_start: &[],
                e_end: &[],
                e_end_type: &[],
                m_child: &[],
                m_mother: &[],
                m_mother_id: &[],
                m_died: &[],
            }
        }
    }

    /// Observed with found rates `found` and these visit uniforms (households 0 then 1, rounds
    /// 0 to 3; found if below 0.9 with `found` (0.9, 0.9)); serosurvey and VA off.
    fn observe(rec: &Record, found: (f64, f64), visits: [f64; 8]) -> HouseholdObservation {
        let mut u = vec![0.0; 4];
        u.extend(visits);
        let how = Fieldwork {
            found,
            ..Fieldwork::default()
        };
        let s = Serosurvey {
            enabled: false,
            ..Serosurvey::default()
        };
        let v = VerbalAutopsy {
            enabled: false,
            ..VerbalAutopsy::default()
        };
        households::observe(&rec.base, &how, &s, &v, &mut Given::new(&u)).unwrap()
    }

    /// Household 1's visits at 0.0 and 1.0 missed; every other visit found.
    fn observed() -> (Tables, Vec<i64>, HouseholdObservation) {
        let f = fixture();
        let rec = f.record();
        let ob = observe(&rec, (0.9, 0.9), [0.0, 0.0, 0.0, 0.0, 0.95, 0.0, 0.95, 0.0]);
        let (t, _, ids) = build_observed(&rec, &Observed::from_households(&ob), 0).unwrap();
        (t, ids.person, ob)
    }

    /// The (event's time in years, observation action) of each influence of type `itype` on
    /// state `s`.
    fn actions(t: &Tables, itype: i64, s: i64) -> Vec<(f64, i64)> {
        let inf = &t.influences;
        (0..inf.event.len())
            .filter(|&i| inf.type_id[i] == itype && inf.state[i] == s)
            .map(|i| {
                let ts = t.events.timestamp[inf.event[i] as usize - 1];
                (ts as f64 / (365.25 * 86400.0), inf.obs_action[i])
            })
            .collect()
    }

    fn close(a: &[(f64, i64)], b: &[(f64, i64)]) -> bool {
        a.len() == b.len()
            && a.iter()
                .zip(b)
                .all(|(x, y)| (x.0 - y.0).abs() < 1e-6 && x.1 == y.1)
    }

    #[test]
    fn fix6_a_miss_is_written_only_after_the_first_find() {
        let (t, _, ob) = observed();
        assert_eq!(
            ob.visits.found,
            vec![true, true, true, true, false, true, false, true]
        );
        // household 1 (its state is the second household's): missed at 0.0, before it was
        // ever found (nothing written), and at 1.0, after (written)
        let hh1 = 3; // place 1, households 2 (household 0) and 3 (household 1)
        assert_eq!(t.states.type_id[hh1 as usize - 1], ST_HOUSEHOLD);
        assert!(close(&actions(&t, 17, hh1), &[(1.0, O_NONE)]));
        assert_eq!(t.influences.type_id.iter().filter(|&&x| x == 17).count(), 1);
    }

    #[test]
    fn fix10_a_single_observation_starts_and_stops() {
        let (t, ps, _) = observed();
        // the returner (person 2) is seen once, at 1.5: Start and Stop there
        assert!(close(
            &actions(&t, 5, ps[2]),
            &[(1.5, O_START), (1.5, O_STOP)]
        ));
        // the man (person 1), seen at 0.5 and 1.5: Start, then Stop
        assert!(close(
            &actions(&t, 5, ps[1]),
            &[(0.5, O_START), (1.5, O_STOP)]
        ));
        // the woman: Start, Stop-Start, Stop-Start, then her death's Stop
        let w = [(0.125, O_START), (0.625, O_STOPSTART), (1.125, O_STOPSTART)];
        assert!(close(&actions(&t, 5, ps[0]), &w));
        assert!(close(&actions(&t, 9, ps[0]), &[(1.3, O_STOP)]));
        // the baby, observed from birth: Start at the birth, the last observation stops
        assert!(close(&actions(&t, 7, ps[3]), &[(0.6, O_START)]));
        let b = [(0.625, O_STOPSTART), (1.125, O_STOPSTART), (1.625, O_STOP)];
        assert!(close(&actions(&t, 5, ps[3]), &b));
        // every person's and residence's Starts and Stops alternate, from a Start to a Stop
        for (st, itypes) in [(ST_PERSON, &[5, 7, 9, 11][..]), (ST_RESIDENCE, &[16][..])] {
            for s in
                (1..=t.states.id.len() as i64).filter(|&s| t.states.type_id[s as usize - 1] == st)
            {
                let mut a: Vec<(f64, i64)> =
                    itypes.iter().flat_map(|&i| actions(&t, i, s)).collect();
                a.retain(|x| x.1 != O_NONE);
                a.sort_by(|x, y| x.0.total_cmp(&y.0)); // stable: Start before Stop
                let mut open = false;
                for (_, act) in &a {
                    match *act {
                        O_START => assert!(!open, "state {s}: Start while open"),
                        O_STOPSTART | O_STOP => assert!(open, "state {s}: stop while closed"),
                        _ => unreachable!(),
                    }
                    open = *act != O_STOP;
                }
                assert!(!open, "state {s}: left open");
            }
        }
        // the returner's residence in household 1 is observed once: Start and Stop
        let n_res = t
            .states
            .type_id
            .iter()
            .filter(|&&x| x == ST_RESIDENCE)
            .count();
        assert_eq!(n_res, 4);
    }

    #[test]
    fn fix9_a_returner_never_seen_is_a_first_arrival_to_the_hdss() {
        let f = fixture();
        let rec = f.record();
        let (t, ps, _) = observed();
        let kind = |t: &Tables, s: i64| -> Vec<String> {
            let moves = actions(t, 10, s);
            assert_eq!(moves.len(), 1);
            let x = &t.event_texts;
            let e = t.influences.event[(0..t.influences.event.len())
                .find(|&i| t.influences.type_id[i] == 10 && t.influences.state[i] == s)
                .unwrap()];
            (0..x.len())
                .filter(|&i| x.id[i] == e && x.attribute[i] == AT_MOVE_KIND)
                .map(|i| x.value[i].to_string())
                .collect()
        };
        assert_eq!(kind(&t, ps[2]), vec!["first arrival"]);
        let (truth, ids) = build_truth(&rec, 0).unwrap();
        assert_eq!(kind(&truth, ids.person[2]), vec!["return"]);
    }

    #[test]
    fn fix7_no_one_observed_gives_valid_tables() {
        let f = fixture();
        let rec = f.record();
        let ob = observe(&rec, (0.0, 0.0), [0.0; 8]);
        assert!(ob.visits.found.iter().all(|&x| !x) && ob.periods.pid.is_empty());
        let (t, rounds, ids) = build_observed(&rec, &Observed::from_households(&ob), 0).unwrap();
        // the place, no households, people or residences; the start and the eight visits
        assert_eq!(t.states.type_id, vec![ST_PLACE]);
        assert_eq!(t.events.id.len(), 1 + 8);
        assert!(t.influences.type_id.iter().all(|&x| x == 1));
        assert!(ids.person.iter().all(|&s| s == 0) && ids.household.iter().all(|&s| s == 0));
        assert_eq!(rounds.rounds.households_visited, vec![2, 2, 2, 2]);
        assert_eq!(rounds.rounds.people_observed, vec![0, 0, 0, 0]);
    }
}
