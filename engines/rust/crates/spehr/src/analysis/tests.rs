//! Hand-made databases for the specification's rules and edge cases (section 6). The
//! comparison with the SQL is the app's test (`apps/teaching/tests/test_spehr_analysis.py`),
//! which has a hand-made case for each decided question.

use super::time::{US_PER_SECOND, from_civil};
use super::*;
use crate::Tables;

const INIT: i64 = 1;
const OBS: i64 = 2;
const BIRTH: i64 = 3;
const DEATH: i64 = 4;
const MOVE: i64 = 5;
const TEST: i64 = 13;
const END: i64 = 14;
const ENROL: i64 = 2;
const OBSERVES: i64 = 5;
const BORN: i64 = 7;
/// "Birth, happens to mother, person": the baby's counterpart.
const MOTHER: i64 = 70;
const FATHER: i64 = 71;
const DIES: i64 = 9;
const MOVES_IN: i64 = 10;
const TESTED: i64 = 66;
const ENDS: i64 = 79;
const START: i64 = 1;
const STOP: i64 = 3;
const NONE: i64 = 4;

fn at(y: i64, m: i64, d: i64, h: i64) -> Ts {
    from_civil(y, m, d, h * 3_600 * US_PER_SECOND)
}

/// A database with the schema's metadata.
struct Db(Database);

impl Db {
    fn new() -> Db {
        Db(Database::from_tables(&Tables::default()))
    }

    fn state(&mut self, id: i64, ty: i64) -> &mut Self {
        self.0.states.id.push(id);
        self.0.states.type_id.push(ty);
        self
    }

    fn person(&mut self, id: i64, sex: i64) -> &mut Self {
        self.state(id, 2);
        let n = &mut self.0.state_numbers;
        n.state.extend([id, id]);
        n.state_type.extend([2, 2]);
        n.attribute.extend([2, 6]);
        n.obs_event.extend([Some(1), Some(1)]);
        n.value.extend([sex, 100 + id]);
        let t = &mut self.0.state_texts;
        t.state.push(id);
        t.state_type.push(2);
        t.attribute.push(1);
        t.obs_event.push(Some(1));
        t.value.push(Some(format!("P{id}")));
        self
    }

    fn event(&mut self, id: i64, ty: i64, ts: Ts) -> &mut Self {
        let e = &mut self.0.events;
        e.id.push(id);
        e.type_id.push(ty);
        e.obs_event.push(id);
        e.timestamp.push(Some(ts));
        self
    }

    fn inf(&mut self, ty: i64, event: i64, state: i64, action: i64) -> &mut Self {
        let i = &mut self.0.influences;
        i.type_id.push(ty);
        i.event.push(event);
        i.state.push(state);
        i.obs_action.push(action);
        self
    }

    fn text(&mut self, event: i64, attribute: i64, v: &str) -> &mut Self {
        let x = &mut self.0.event_texts;
        x.event.push(event);
        x.attribute.push(attribute);
        x.value.push(Some(v.to_string()));
        self
    }
}

/// A mother enrolled at the start, her baby born and observed from birth, the end of the
/// record, and a man who dies.
fn family() -> Database {
    let mut d = Db::new();
    d.state(1, 1).person(2, 0).person(3, 0).person(4, 1);
    d.event(1, INIT, at(2025, 1, 1, 0))
        .event(2, END, at(2027, 1, 1, 12)) // 2 × 365.25 days
        .event(3, BIRTH, at(1995, 3, 1, 0))
        .event(4, BIRTH, at(2025, 6, 1, 12))
        .event(5, BIRTH, at(1960, 1, 1, 0))
        .event(6, DEATH, at(2026, 1, 1, 0));
    d.inf(BORN, 3, 2, NONE)
        .inf(ENROL, 1, 2, START)
        .inf(ENDS, 2, 2, STOP)
        .inf(MOTHER, 4, 2, NONE)
        .inf(FATHER, 4, 4, NONE)
        .inf(BORN, 4, 3, START)
        .inf(ENDS, 2, 3, STOP)
        .inf(BORN, 5, 4, NONE)
        .inf(ENROL, 1, 4, START)
        .inf(DIES, 6, 4, STOP);
    d.text(2, 1, "End of record").text(6, 13, "AIDS");
    d.0
}

fn label(a: &Analysis, s: Sym) -> &str {
    a.strings.get(s)
}

fn kinds(a: &Analysis) -> Vec<&str> {
    let mut k: Vec<&str> = a.event_rates.kind.iter().map(|&s| label(a, s)).collect();
    k.sort_unstable();
    k.dedup();
    k
}

fn total(a: &Analysis, kind: &str) -> i64 {
    let e = &a.event_rates;
    (0..e.kind.len())
        .filter(|&k| label(a, e.kind[k]) == kind)
        .map(|k| e.events[k])
        .sum()
}

#[test]
fn a_family() {
    let a = analyse_default(&family(), 1, AgeScheme::Standard).unwrap();
    // calendar periods to the end of the record [Q12]: the 12 hours of 2027 are folded into
    // 2026 (Sam, 2026-12-04)
    let labels: Vec<&str> = a.params.periods.iter().map(|p| &p.label[..]).collect();
    assert_eq!(labels, ["2025", "2026"]);
    assert_eq!(a.params.periods[1].stop, at(2027, 1, 1, 12) + US_PER_SECOND);
    // intervals and their types: the end of the record by its event type [Q17]
    let o = &a.observed_intervals;
    assert_eq!(o.person, vec![2, 3, 4]);
    let types: Vec<(&str, &str)> = (0..3)
        .map(|k| (label(&a, o.start_type[k]), label(&a, o.stop_type[k])))
        .collect();
    assert_eq!(
        types,
        [
            ("enrollment", "end of record"),
            ("birth", "end of record"),
            ("enrollment", "death")
        ]
    );
    assert_eq!(o.mother, vec![None, Some(2), None]);
    assert_eq!(o.key, vec![Some(102), Some(103), Some(104)]);
    // the birth counts for the mother (30) and the father (65, dead later) [Q5]
    let r = &a.rates;
    let row = |t: &str, s: &str, g: &str| {
        (0..r.births.len())
            .find(|&k| {
                label(&a, r.cells.time[k]) == t
                    && label(&a, r.cells.sex[k]) == s
                    && label(&a, r.cells.age[k]) == g
            })
            .unwrap()
    };
    assert_eq!(r.births[row("2025", "Female", "30-34 Years")], 1);
    assert_eq!(r.births[row("2025", "Male", "65-69 Years")], 1);
    assert_eq!(r.deaths[row("2026", "Male", "65-69 Years")], 1);
    // the man's person-years end at his death, 2026-01-01: all of 2025 [Q7]
    let k = row("2025", "Male", "65-69 Years");
    assert_eq!(r.person_years[k], 365.0 * 86_400.0 / 31_557_600.0);
    assert_eq!(r.person_years[row("2026", "Male", "65-69 Years")], 0.0);
    assert_eq!(r.mx[row("2026", "Male", "65-69 Years")], None); // [Q8]
    // every kind is listed [Q22], with the death's cause
    let k = kinds(&a);
    assert_eq!(k.len(), 11);
    assert!(k.contains(&"Death: AIDS") && k.contains(&"Pregnancy loss"));
    assert_eq!(total(&a, "Birth"), 2);
    // no tests and no infections: every source listed, with no time at risk; prevalence by
    // person-time missing
    assert_eq!(a.incidence.source.len(), 3 * a.rates.births.len());
    assert!(a.incidence.incidence.iter().all(|x| x.is_none()));
    assert!(
        a.prevalence
            .prevalence_person_time
            .iter()
            .all(|x| x.is_none())
    );
    // the mother's history: enrolment, the birth (other person: the baby), the end of record
    let h = &a.histories;
    let mine: Vec<usize> = (0..h.person.len()).filter(|&k| h.person[k] == 2).collect();
    assert_eq!(mine.len(), 3);
    assert_eq!(h.other[mine[1]], Some(3));
    assert_eq!(h.kind[mine[1]].map(|s| label(&a, s)), Some("Birth"));
    assert!(h.starts[mine[0]] && h.stops[mine[2]]);
    assert!(a.dropped.event.is_empty());
}

#[test]
fn a_complete_history_with_no_infection_has_no_hiv_not_missing_values() {
    // the same family, in a record that says it holds every HIV infection (the attribute 17 of
    // its Initiate event, "all recorded") [Q2]: no infection is then none, not unknown
    let mut d = Db(family());
    d.text(1, 17, "all recorded");
    let (a, b) = (
        analyse_default(&d.0, 0, AgeScheme::Five).unwrap(),
        analyse_default(&family(), 0, AgeScheme::Five).unwrap(),
    );
    // prevalence by person-time: 0 where there are person-years, missing where there are none
    let p = &a.prevalence;
    assert!(p.person_years.iter().any(|&y| y > 0.0) && p.person_years.contains(&0.0));
    for k in 0..p.person_years.len() {
        let want = (p.person_years[k] > 0.0).then_some(0.0);
        assert_eq!(p.prevalence_person_time[k], want);
        assert_eq!(p.positive_person_years[k], 0.0);
    }
    // recorded infections: everyone at risk for all their observed time, and none infected;
    // the other sources as before
    let inc = &a.incidence;
    let n = p.person_years.len();
    assert_eq!(inc.source.len(), 3 * n);
    for k in 0..inc.source.len() {
        if label(&a, inc.source[k]) == "infections" {
            let y = p.person_years[k % n];
            assert_eq!(inc.person_years[k], y);
            assert_eq!(inc.incidence[k], (y > 0.0).then_some(0.0));
        } else {
            assert_eq!(inc.person_years[k], 0.0);
            assert_eq!(inc.incidence[k], None);
        }
        assert_eq!(inc.new_infections[k], 0);
    }
    // nothing else moves: the tests' columns and every other table's numbers
    assert_eq!(p.person_years, b.prevalence.person_years);
    assert_eq!(p.prevalence_tested, b.prevalence.prevalence_tested);
    assert_eq!(a.rates.person_years, b.rates.person_years);
    assert_eq!(a.event_rates.events, b.event_rates.events);
    // a text of the attribute that is not "all recorded" says nothing
    let mut d = Db(family());
    d.text(1, 17, "some");
    let c = analyse_default(&d.0, 0, AgeScheme::Five).unwrap();
    assert!(
        c.prevalence
            .prevalence_person_time
            .iter()
            .all(|x| x.is_none())
    );
    assert!(c.incidence.incidence.iter().all(|x| x.is_none()));
}

#[test]
fn no_persons_give_empty_tables() {
    let mut d = Db::new();
    d.state(1, 1)
        .event(1, INIT, at(2025, 1, 1, 0))
        .event(2, OBS, at(2026, 1, 1, 0));
    let a = analyse_default(&d.0, 0, AgeScheme::Five).unwrap();
    assert_eq!(a.params.periods.len(), 1);
    assert!(a.person_intervals.person.is_empty());
    assert!(a.rates.births.is_empty() && a.event_rates.kind.is_empty());
    assert!(a.prevalence.offered.is_empty() && a.incidence.source.is_empty());
}

#[test]
fn serosurvey_stops_at_the_first_positive() {
    let mut d = Db::new();
    d.state(1, 1).person(2, 1);
    d.event(1, INIT, at(2025, 1, 1, 0))
        .event(2, OBS, at(2027, 1, 1, 0))
        .event(3, BIRTH, at(1990, 1, 1, 0))
        .event(4, TEST, at(2025, 3, 1, 0))
        .event(5, TEST, at(2025, 9, 1, 0) + 3 * US_PER_SECOND) // positive
        .event(6, TEST, at(2026, 1, 1, 0)) // negative again [Q4]
        .event(7, TEST, at(2026, 3, 1, 0)); // negative
    d.inf(BORN, 3, 2, NONE)
        .inf(ENROL, 1, 2, START)
        .inf(OBSERVES, 2, 2, STOP);
    for e in 4..=7 {
        d.inf(TESTED, e, 2, NONE);
    }
    d.text(4, 15, "negative")
        .text(5, 15, "positive")
        .text(6, 15, "negative")
        .text(7, 15, "negative");
    let a = analyse_default(&d.0, 0, AgeScheme::Five).unwrap();
    let inc = &a.incidence;
    let sero: Vec<usize> = (0..inc.source.len())
        .filter(|&k| label(&a, inc.source[k]) == "serosurvey")
        .collect();
    // one seroconversion, at the midpoint to the whole second below [Q20]; nothing after it
    assert_eq!(sero.iter().map(|&k| inc.new_infections[k]).sum::<i64>(), 1);
    let at_risk: f64 = sero.iter().map(|&k| inc.person_years[k]).sum();
    let half = (at(2025, 9, 1, 0) + 3 * US_PER_SECOND - at(2025, 3, 1, 0)) / US_PER_SECOND / 2;
    assert_eq!(at_risk, half as f64 / time::SECONDS_PER_YEAR);
    let p = &a.prevalence;
    assert_eq!(p.offered.iter().sum::<i64>(), 4);
    assert_eq!(p.positive.iter().sum::<i64>(), 1);
}

#[test]
fn a_birth_in_the_mothers_last_instant_counts() {
    // the mother's interval stops at the birth: one definition, ends included [Q5]
    let mut d = Db::new();
    d.state(1, 1).person(2, 0).person(3, 1);
    d.event(1, INIT, at(2025, 1, 1, 0))
        .event(2, OBS, at(2026, 1, 1, 0))
        .event(3, BIRTH, at(1995, 1, 1, 0))
        .event(4, BIRTH, at(2025, 7, 1, 0));
    d.inf(BORN, 3, 2, NONE)
        .inf(ENROL, 1, 2, START)
        .inf(MOTHER, 4, 2, STOP)
        .inf(BORN, 4, 3, START)
        .inf(OBSERVES, 2, 3, STOP);
    let a = analyse_default(&d.0, 0, AgeScheme::Five).unwrap();
    assert_eq!(a.rates.births.iter().sum::<i64>(), 1);
    assert_eq!(total(&a, "Birth"), 1);
    assert_eq!(a.observed_intervals.mother, vec![None, Some(2)]);
}

#[test]
fn an_in_migration_counts_at_its_first_observation() {
    // moved in on 2025-03-01, first seen on 2025-06-01: counted then, in the history of the
    // interval that follows; a second move exactly at the end of that interval belongs to the
    // next one [Q1, Q23]
    let mut d = Db::new();
    d.state(1, 1).person(2, 0);
    d.event(1, INIT, at(2025, 1, 1, 0))
        .event(2, BIRTH, at(1990, 1, 1, 0))
        .event(3, MOVE, at(2025, 3, 1, 0))
        .event(4, OBS, at(2025, 6, 1, 0))
        .event(5, OBS, at(2025, 9, 1, 0))
        .event(6, MOVE, at(2025, 9, 1, 0))
        .event(7, OBS, at(2025, 12, 1, 0))
        .event(8, OBS, at(2026, 3, 1, 0));
    d.inf(BORN, 2, 2, NONE)
        .inf(MOVES_IN, 3, 2, NONE)
        .inf(OBSERVES, 4, 2, START)
        .inf(OBSERVES, 5, 2, STOP)
        .inf(MOVES_IN, 6, 2, NONE)
        .inf(OBSERVES, 7, 2, START)
        .inf(OBSERVES, 8, 2, STOP);
    let a = analyse_default(&d.0, 0, AgeScheme::Five).unwrap();
    let o = &a.observed_intervals;
    let st: Vec<&str> = o.start_type.iter().map(|&s| label(&a, s)).collect();
    assert_eq!(st, ["first observation after in-migration"; 2]);
    assert_eq!(total(&a, "In-migration"), 2);
    let h = &a.histories;
    let moves: Vec<(i64, i64)> = (0..h.event_id.len())
        .filter(|&k| h.event_id[k] == 3 || h.event_id[k] == 6)
        .map(|k| (h.interval[k], h.event_id[k]))
        .collect();
    assert_eq!(moves, [(1, 3), (2, 6)]);
}

#[test]
fn a_family_as_a_graph() {
    // the family, with a marriage of 2 and 4 (union 5) and an affair of 4 with a person not in
    // P (9, no name or sex), union 6 (spec 4.10–4.13)
    let mut d = Db(family());
    d.state(5, 4).state(6, 4).state(9, 2);
    let m = &mut d.0.memberships;
    for (u, p, t) in [(5, 2, 2), (5, 4, 3), (6, 4, 4), (6, 9, 4), (5, 4, 3)] {
        m.collection.push(u);
        m.membership.push(u);
        m.member.push(p);
        m.type_id.push(t);
    }
    let a = analyse_default(&d.0, 0, AgeScheme::Standard).unwrap();
    // the birth of 3: the mother and the child each way, the father to the child only (the
    // counterpart of "Birth, starts, person" is the mother's influence)
    let r = &a.relations;
    let rows: Vec<(i64, i64, i64, i64, i64)> = (0..r.person.len())
        .map(|k| {
            (
                r.person[k],
                r.event[k],
                r.itype[k],
                r.other[k],
                r.other_itype[k],
            )
        })
        .collect();
    assert_eq!(
        rows,
        [
            (2, 4, MOTHER, 3, BORN),
            (3, 4, BORN, 2, MOTHER),
            (4, 4, FATHER, 3, BORN)
        ]
    );
    assert_eq!(r.timestamp[0], at(2025, 6, 1, 12));
    // 3's parents, by line; no one else has a recorded parent
    let k = &a.kin;
    let kin: Vec<(i64, i64, &str, i64)> = (0..k.person.len())
        .map(|i| {
            (
                k.person[i],
                k.generation[i],
                label(&a, k.line[i]),
                k.ancestor[i],
            )
        })
        .collect();
    assert_eq!(kin, [(3, 1, "F", 2), (3, 1, "M", 4)]);
    // the marriage, both ways and once though recorded twice; the affair has one member in P
    let p = &a.partners;
    assert_eq!(p.person, [2, 4]);
    assert_eq!(
        (p.partner.clone(), p.union.clone()),
        (vec![4, 2], vec![5, 5])
    );
    assert_eq!(
        (p.mtype.clone(), p.partner_mtype.clone()),
        (vec![2, 3], vec![3, 2])
    );
    let n = &a.networks;
    assert_eq!(
        (n.person.clone(), n.network.clone(), n.size.clone()),
        (vec![2, 4], vec![2, 2], vec![2, 2])
    );
}
