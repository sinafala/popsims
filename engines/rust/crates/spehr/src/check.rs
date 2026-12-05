//! Checks of a database against its metadata (`docs/design/spehr-metadata.md`, F). The rules
//! are the metadata's; this module only applies them:
//!
//! - every reference resolves (states, events, observation events, types);
//! - each influence joins an event and a state of the kinds its influence type names, and each
//!   membership a collection and a member of the kinds its membership type names;
//! - each attribute is one the metadata give that kind of state or event;
//! - each state is started at most once and stopped at most once, not before it is started
//!   (the influence types' actions); an influence "During" a state falls within its life
//!   (not before its start, nor after its stop); one that may follow its end is "Refers to";
//! - each state's observation opens and closes in turn: a Start only when closed, a Stop-Start
//!   or Stop only when open, closed at the end (in time order, then event, then action).
//!
//! [`violations`] lists every breach; the builders' tests and the app's call it on every
//! database they build. The SQL has the same checks as a view (`spehr_sql.CHECKS`).

use crate::schema::{
    A_DURING, A_START, A_STOP, EVENT_ATTRIBUTES, INFLUENCE_TYPES, MEMBERSHIP_TYPES, O_NONE,
    O_START, O_STOP, STATE_ATTRIBUTES,
};
use crate::tables::{Attributes, Tables};

/// At most this many violations are listed (with a count of the rest).
const MAX_LISTED: usize = 50;

struct Report {
    found: Vec<String>,
    more: usize,
}

impl Report {
    fn add(&mut self, what: String) {
        if self.found.len() < MAX_LISTED {
            self.found.push(what);
        } else {
            self.more += 1;
        }
    }
}

/// Every breach of the metadata's rules in `t`, as text; empty when there is none.
pub fn violations(t: &Tables) -> Vec<String> {
    let mut r = Report {
        found: Vec::new(),
        more: 0,
    };
    let (s, e) = (&t.states, &t.events);
    let ns = s.id.len() as i64;
    let ne = e.id.len() as i64;
    if s.id.iter().enumerate().any(|(i, &id)| id != i as i64 + 1) {
        r.add("States: State_ID is not 1, 2, …".into());
        return r.found;
    }
    if e.id.iter().enumerate().any(|(i, &id)| id != i as i64 + 1) {
        r.add("Events: Event_ID is not 1, 2, …".into());
        return r.found;
    }
    let state_ok = |id: i64| (1..=ns).contains(&id);
    let event_ok = |id: i64| (1..=ne).contains(&id);
    let stype = |id: i64| s.type_id[(id - 1) as usize];
    let etype = |id: i64| e.type_id[(id - 1) as usize];
    let ts = |id: i64| e.timestamp[(id - 1) as usize];
    for (i, &o) in e.obs_event.iter().enumerate() {
        if o >= 0 && !event_ok(o) {
            r.add(format!(
                "Events: event {} recorded by missing event {o}",
                i + 1
            ));
        }
    }

    // influences
    let inf = &t.influences;
    let mut starts = vec![Vec::new(); ns as usize + 1];
    let mut stops = vec![Vec::new(); ns as usize + 1];
    let mut during: Vec<(i64, i64, usize)> = Vec::new(); // (state, event, influence type row)
    let mut obs: Vec<(i64, i64, i64, i64)> = Vec::new(); // (state, time, event, action)
    for k in 0..inf.type_id.len() {
        let (it, ev, st) = (inf.type_id[k], inf.event[k], inf.state[k]);
        let Some(m) = INFLUENCE_TYPES.iter().find(|m| m.id == it) else {
            r.add(format!("Influences: unknown influence type {it}"));
            continue;
        };
        if !event_ok(ev) || !state_ok(st) {
            r.add(format!(
                "Influences: {} (event {ev}, state {st}) refers to a missing row",
                m.name
            ));
            continue;
        }
        if etype(ev) != m.event_type || stype(st) != m.state_type {
            r.add(format!(
                "Influences: {} joins event {ev} of type {} and state {st} of type {}",
                m.name,
                etype(ev),
                stype(st)
            ));
        }
        let o = inf.obs_event[k];
        if o >= 0 && !event_ok(o) {
            r.add(format!(
                "Influences: {} recorded by missing event {o}",
                m.name
            ));
        }
        match m.action {
            A_START => starts[st as usize].push(ev),
            A_STOP => stops[st as usize].push(ev),
            A_DURING => during.push((st, ev, k)),
            _ => {}
        }
        if inf.obs_action[k] != O_NONE {
            obs.push((st, ts(ev), ev, inf.obs_action[k]));
        }
    }
    for st in 1..=ns {
        let (a, b) = (&starts[st as usize], &stops[st as usize]);
        if a.len() > 1 || b.len() > 1 {
            r.add(format!(
                "state {st}: started {} times and stopped {} times",
                a.len(),
                b.len()
            ));
        } else if let (Some(&x), Some(&y)) = (a.first(), b.first())
            && ts(y) < ts(x)
        {
            r.add(format!(
                "state {st}: stopped (event {y}) before it started (event {x})"
            ));
        }
    }
    for &(st, ev, k) in &during {
        let (a, b) = (&starts[st as usize], &stops[st as usize]);
        let before = a.first().is_some_and(|&x| ts(ev) < ts(x));
        let after = b.first().is_some_and(|&y| ts(ev) > ts(y));
        if before || after {
            let name = INFLUENCE_TYPES
                .iter()
                .find(|m| m.id == inf.type_id[k])
                .map_or("?", |m| m.name);
            r.add(format!(
                "state {st}: {name} (event {ev}) {} its life",
                if before { "before" } else { "after" }
            ));
        }
    }
    obs.sort_unstable();
    let mut open = false;
    for (i, &(st, _, ev, act)) in obs.iter().enumerate() {
        if i == 0 || obs[i - 1].0 != st {
            open = false;
        }
        if act == O_START {
            if open {
                r.add(format!(
                    "state {st}: observation started while open (event {ev})"
                ));
            }
            open = true;
        } else {
            if !open {
                r.add(format!(
                    "state {st}: observation stopped while closed (event {ev})"
                ));
            }
            open = act != O_STOP;
        }
        if (i + 1 == obs.len() || obs[i + 1].0 != st) && open {
            r.add(format!("state {st}: observation left open"));
        }
    }

    // memberships
    let mem = &t.memberships;
    for k in 0..mem.type_id.len() {
        let mt = mem.type_id[k];
        let Some(m) = MEMBERSHIP_TYPES.iter().find(|m| m.id == mt) else {
            r.add(format!("Memberships: unknown membership type {mt}"));
            continue;
        };
        let (c, ms, p) = (mem.collection[k], mem.membership[k], mem.member[k]);
        if !(state_ok(c) && state_ok(ms) && state_ok(p)) {
            r.add(format!(
                "Memberships: {} ({c}, {ms}, {p}) refers to a missing state",
                m.name
            ));
        } else if stype(c) != m.collection_type || stype(p) != m.member_type {
            r.add(format!(
                "Memberships: {} joins state {c} of type {} and member {p} of type {}",
                m.name,
                stype(c),
                stype(p)
            ));
        }
    }

    // attributes
    fn attributes<V>(
        r: &mut Report,
        name: &str,
        a: &Attributes<V>,
        ok: impl Fn(i64) -> bool,
        kind: impl Fn(i64) -> i64,
        allowed: impl Fn(i64, i64) -> bool,
    ) {
        for k in 0..a.id.len() {
            let (id, ty, at) = (a.id[k], a.type_id[k], a.attribute[k]);
            if !ok(id) {
                r.add(format!("{name}: missing row {id}"));
            } else if kind(id) != ty || !allowed(ty, at) {
                r.add(format!(
                    "{name}: row {id} of type {} has attribute {at}",
                    kind(id)
                ));
            }
        }
    }
    let state_attr = |ty: i64, at: i64| {
        STATE_ATTRIBUTES
            .iter()
            .any(|x| x.state_type == ty && x.attribute_type == at)
    };
    let event_attr = |ty: i64, at: i64| {
        EVENT_ATTRIBUTES
            .iter()
            .any(|x| x.event_type == ty && x.attribute_type == at)
    };
    attributes(
        &mut r,
        "State_Numbers",
        &t.state_numbers,
        state_ok,
        stype,
        state_attr,
    );
    attributes(
        &mut r,
        "State_Texts",
        &t.state_texts,
        state_ok,
        stype,
        state_attr,
    );
    attributes(
        &mut r,
        "Event_Numbers",
        &t.event_numbers,
        event_ok,
        etype,
        event_attr,
    );
    attributes(
        &mut r,
        "Event_Texts",
        &t.event_texts,
        event_ok,
        etype,
        event_attr,
    );

    if r.more > 0 {
        r.found.push(format!("… and {} more", r.more));
    }
    r.found
}

/// `Ok` if `t` keeps every rule, else the breaches as one error (the builders end with this).
pub fn checked(t: &Tables) -> Result<(), String> {
    let v = violations(t);
    if v.is_empty() {
        Ok(())
    } else {
        Err(format!(
            "the database breaks its metadata's rules:\n{}",
            v.join("\n")
        ))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::schema::{ET_BIRTH, ET_DEATH, ET_OBSERVATION, O_STOPSTART, ST_PERSON, ST_UNION};
    use crate::tables::Builder;

    /// A person born at 0, observed from 1 to 3 (Start, Stop-Start, Stop), who dies at 3.
    fn person() -> Builder {
        let mut b = Builder::new();
        let p = b.states(ST_PERSON, 1);
        let born = b.event(ET_BIRTH, 0.0, None);
        b.influence(7, born, p, O_NONE, None);
        for (t, act) in [(1.0, O_START), (2.0, O_STOPSTART), (3.0, O_STOP)] {
            let e = b.event(ET_OBSERVATION, t, None);
            b.influence(5, e, p, act, None);
        }
        let dies = b.event(ET_DEATH, 3.0, None);
        b.influence(9, dies, p, O_NONE, None);
        b
    }

    #[test]
    fn a_well_formed_database_keeps_every_rule() {
        assert_eq!(violations(&person().finish(0)), Vec::<String>::new());
        assert!(checked(&person().finish(0)).is_ok());
    }

    #[test]
    fn each_kind_of_breach_is_found() {
        let found = |b: Builder| violations(&b.finish(0)).join("\n");
        // an influence joining an event of another type ("Birth, starts" at a death)
        let mut b = person();
        b.influence(7, 5, 1, O_NONE, None);
        assert!(found(b).contains("joins event 5 of type 4"));
        // a person started twice
        let mut b = person();
        let e = b.event(ET_BIRTH, 0.5, None);
        b.influence(7, e, 1, O_NONE, None);
        assert!(found(b).contains("started 2 times"));
        // stopped before started
        let mut b = Builder::new();
        let p = b.states(ST_PERSON, 1);
        let dies = b.event(ET_DEATH, 1.0, None);
        let born = b.event(ET_BIRTH, 2.0, None);
        b.influence(9, dies, p, O_NONE, None);
        b.influence(7, born, p, O_NONE, None);
        assert!(found(b).contains("stopped (event 1) before it started (event 2)"));
        // observation stopped while closed, and left open
        let mut b = Builder::new();
        let p = b.states(ST_PERSON, 1);
        let e = b.event(ET_OBSERVATION, 1.0, None);
        b.influence(5, e, p, O_STOPSTART, None);
        let f = found(b);
        assert!(f.contains("stopped while closed") && f.contains("left open"));
        // During after the state's stop (a death, then the person observed); Refers to is not
        let mut b = person();
        let e = b.event(ET_OBSERVATION, 4.0, None);
        b.influence(5, e, 1, O_NONE, None);
        assert!(found(b).contains("Observation, observes, person (event 6) after its life"));
        let mut b = person();
        let e = b.event(ET_BIRTH, 4.0, None);
        b.influence(71, e, 1, O_NONE, None); // a posthumous father
        assert!(found(b).is_empty());
        // a missing state, an unknown type, a membership of the wrong kinds
        let mut b = person();
        b.influence(5, 2, 99, O_NONE, None);
        b.influence(9999, 2, 1, O_NONE, None);
        let u = b.states(ST_UNION, 1);
        b.membership(crate::schema::M_RESIDENCE, u, u, 1, 1);
        let f = found(b);
        assert!(f.contains("refers to a missing row") && f.contains("unknown influence type"));
        assert!(f.contains("Memberships: Household residence joins state 2 of type 4"));
    }
}
