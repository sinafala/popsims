//! The graph extracts (spec 4.10–4.13; `docs/design/spehr-graph.md`): the relations between
//! persons that events imply, kin through parents, partners through unions, and partner
//! networks. Every relation is declared by the metadata: a pair of counterpart influence types
//! (`Counterpart_Influence_Type_ID`), the concept "Born", and memberships of union states.
//! The SQL equivalents are in `spehr_sql.py` (`A_Relations`, `tmp_Parents`, `A_Kin`,
//! `A_Partners`, `A_Partner_Networks`), kept equal by test.

use std::collections::{HashMap, HashSet};

use super::db::{Codes, Database, IdIndex, IdMap, Inf, Role};
use super::persons::{FEMALE, MALE, Persons};
use super::time::{Ts, to_second};
use super::{Strings, Sym};
use crate::schema::{ET_INITIATE, ST_UNION};

/// How many generations of ancestors `A_Kin` lists: parents, grandparents and
/// great-grandparents.
pub const GENERATIONS: i64 = 3;

// ---------------------------------------------------------------------------------- 5.1

/// `A_Relations` (spec 4.10): one row per pair of counterpart influences in one event.
#[derive(Clone, Debug, Default)]
pub struct RelationsTable {
    /// `Event_ID`.
    pub event: Vec<i64>,
    /// `Event_Timestamp`, to the second.
    pub timestamp: Vec<Ts>,
    /// `Person_ID`: a person in P.
    pub person: Vec<i64>,
    /// `Influence_Type_ID`: the person's influence.
    pub itype: Vec<i64>,
    /// `Other_Person_ID`.
    pub other: Vec<i64>,
    /// `Other_Influence_Type_ID`: the other person's influence, the counterpart of the
    /// person's.
    pub other_itype: Vec<i64>,
}

/// The relations: for each usable influence on a person in P whose type has a counterpart,
/// every other state with an influence of the counterpart type in the same event. In order of
/// `Person_ID`, `Event_Timestamp`, `Event_ID`, `Influence_Type_ID`, `Other_Person_ID`,
/// `Other_Influence_Type_ID`.
pub fn relations(db: &Database, codes: &Codes, inf: &[Inf], persons: &Persons) -> RelationsTable {
    let mut by: HashMap<(u32, i64), Vec<usize>> = HashMap::new();
    for (k, r) in inf.iter().enumerate() {
        by.entry((r.event, codes.itypes[r.itype as usize].id))
            .or_default()
            .push(k);
    }
    let mut rows: Vec<(i64, Ts, i64, i64, i64, i64)> = Vec::new();
    for r in inf {
        let it = &codes.itypes[r.itype as usize];
        let Some(c) = it.counterpart else { continue };
        if persons.get(r.state).is_none() {
            continue;
        }
        for &k in by.get(&(r.event, c)).map_or(&[][..], |v| &v[..]) {
            let o = &inf[k];
            if o.state != r.state {
                let e = db.events.id[r.event as usize];
                rows.push((r.state, r.ts, e, it.id, o.state, c));
            }
        }
    }
    rows.sort_unstable();
    let mut t = RelationsTable::default();
    for (p, ts, e, it, o, ot) in rows {
        t.event.push(e);
        t.timestamp.push(ts);
        t.person.push(p);
        t.itype.push(it);
        t.other.push(o);
        t.other_itype.push(ot);
    }
    t
}

// ---------------------------------------------------------------------------------- 5.2

/// `A_Kin` (spec 4.11): one row per person, ancestor and line of descent.
#[derive(Clone, Debug, Default)]
pub struct KinTable {
    /// `Person_ID`: a person in P.
    pub person: Vec<i64>,
    /// `Ancestor_ID`.
    pub ancestor: Vec<i64>,
    /// `Generation`: 1 a parent, 2 a grandparent, …
    pub generation: Vec<i64>,
    /// `Line`: the sexes along the path from the person, "F", "M" or "?" each.
    pub line: Vec<Sym>,
}

/// Each child's parents, distinct and in order: a relation whose other influence is in the
/// concept "Born" makes the person a parent of the other person (`tmp_Parents`).
pub fn parents(codes: &Codes, rel: &RelationsTable) -> IdMap<Vec<i64>> {
    let mut out: IdMap<Vec<i64>> = IdMap::default();
    for k in 0..rel.person.len() {
        let born = codes
            .itype(rel.other_itype[k])
            .is_some_and(|i| codes.itypes[i].role == Role::BirthStarts);
        if born {
            out.entry(rel.other[k]).or_default().push(rel.person[k]);
        }
    }
    for v in out.values_mut() {
        v.sort_unstable();
        v.dedup();
    }
    out
}

/// The letter of a person's sex in a line of descent: "F", "M", or "?" (another sex; a parent
/// is always in P).
fn letter(persons: &Persons, strings: &Strings, id: i64) -> char {
    match persons.get(id).map(|i| strings.get(persons.rows[i].sex)) {
        Some(FEMALE) => 'F',
        Some(MALE) => 'M',
        _ => '?',
    }
}

/// Each person's ancestors to `generations`, one row per line of descent (a person related to
/// an ancestor by two lines has two rows). In order of `Person_ID`, `Generation`, `Line`,
/// `Ancestor_ID`.
pub fn kin(
    parents: &IdMap<Vec<i64>>,
    persons: &Persons,
    generations: i64,
    strings: &mut Strings,
) -> KinTable {
    let mut rows: Vec<(i64, i64, String, i64)> = Vec::new();
    for p in &persons.rows {
        let mut frontier: Vec<(i64, String)> = vec![(p.id, String::new())];
        for g in 1..=generations {
            let mut next = Vec::new();
            for (x, line) in &frontier {
                for &a in parents.get(x).map_or(&[][..], |v| &v[..]) {
                    let mut l = line.clone();
                    l.push(letter(persons, strings, a));
                    rows.push((p.id, g, l.clone(), a));
                    next.push((a, l));
                }
            }
            if next.is_empty() {
                break;
            }
            frontier = next;
        }
    }
    rows.sort_unstable();
    let mut t = KinTable::default();
    for (p, g, l, a) in rows {
        t.person.push(p);
        t.ancestor.push(a);
        t.generation.push(g);
        t.line.push(strings.intern(&l));
    }
    t
}

// ---------------------------------------------------------------------------------- 5.3

/// `A_Partners` (spec 4.12): one row per union and ordered pair of its members.
#[derive(Clone, Debug, Default)]
pub struct PartnersTable {
    /// `Union_ID`.
    pub union: Vec<i64>,
    /// `Person_ID`: a person in P.
    pub person: Vec<i64>,
    /// `Membership_Type_ID`: the person's membership.
    pub mtype: Vec<i64>,
    /// `Partner_ID`: a person in P.
    pub partner: Vec<i64>,
    /// `Partner_Membership_Type_ID`.
    pub partner_mtype: Vec<i64>,
}

/// The states that stopped before the record began (spec 4.12): those whose Stop (the latest,
/// as a DOD, 2.5) is earlier than the record's start, the earliest Initiate event with a
/// timestamp (3.1). None if the database has no such event.
pub fn stopped_before_record(db: &Database, codes: &Codes, inf: &[Inf]) -> HashSet<i64> {
    let ev = &db.events;
    let Some(t0) = (0..ev.id.len())
        .filter(|&k| ev.type_id[k] == ET_INITIATE)
        .filter_map(|k| ev.timestamp[k].map(to_second))
        .min()
    else {
        return HashSet::new();
    };
    let mut stop: IdMap<Ts> = IdMap::default();
    for r in inf.iter().filter(|r| codes.itypes[r.itype as usize].stops) {
        let e = stop.entry(r.state).or_insert(r.ts);
        *e = (*e).max(r.ts);
    }
    stop.into_iter()
        .filter(|&(_, e)| e < t0)
        .map(|(s, _)| s)
        .collect()
}

/// The partners: the members in P of each union state (a membership whose collection is a
/// state of type Union) that had not stopped before the record began (`before`,
/// [`stopped_before_record`]), paired both ways, distinct. In order of `Person_ID`,
/// `Union_ID`, `Partner_ID`, `Membership_Type_ID`, `Partner_Membership_Type_ID`.
pub fn partners(db: &Database, persons: &Persons, before: &HashSet<i64>) -> PartnersTable {
    let states = IdIndex::new(&db.states.id);
    let m = &db.memberships;
    let mut members: Vec<(i64, i64, i64)> = (0..m.collection.len())
        .filter(|&k| {
            states
                .get(m.collection[k])
                .is_some_and(|s| db.states.type_id[s] == ST_UNION)
                && !before.contains(&m.collection[k])
                && persons.get(m.member[k]).is_some()
        })
        .map(|k| (m.collection[k], m.member[k], m.type_id[k]))
        .collect();
    members.sort_unstable();
    members.dedup();
    let mut rows: Vec<(i64, i64, i64, i64, i64)> = Vec::new();
    for g in members.chunk_by(|a, b| a.0 == b.0) {
        for a in g {
            for b in g {
                if a.1 != b.1 {
                    rows.push((a.1, a.0, b.1, a.2, b.2));
                }
            }
        }
    }
    rows.sort_unstable();
    rows.dedup();
    let mut t = PartnersTable::default();
    for (p, u, q, pt, qt) in rows {
        t.union.push(u);
        t.person.push(p);
        t.mtype.push(pt);
        t.partner.push(q);
        t.partner_mtype.push(qt);
    }
    t
}

// ---------------------------------------------------------------------------------- 5.4

/// `A_Partner_Networks` (spec 4.13): one row per person with a partner.
#[derive(Clone, Debug, Default)]
pub struct NetworksTable {
    /// `Person_ID`.
    pub person: Vec<i64>,
    /// `Network_ID`: the smallest `Person_ID` in the person's network.
    pub network: Vec<i64>,
    /// `Network_Size`: the number of persons in it.
    pub size: Vec<i64>,
}

fn find(parent: &mut [usize], mut x: usize) -> usize {
    while parent[x] != x {
        parent[x] = parent[parent[x]];
        x = parent[x];
    }
    x
}

/// The partner networks: the connected components of the partner pairs, ever over the record
/// (union–find; a union that stopped before the record began is not in `p`). In order of
/// `Person_ID`.
pub fn networks(p: &PartnersTable) -> NetworksTable {
    let mut ids: Vec<i64> = p.person.iter().chain(&p.partner).copied().collect();
    ids.sort_unstable();
    ids.dedup();
    let ix = |id: i64| ids.binary_search(&id).unwrap_or(0);
    let mut parent: Vec<usize> = (0..ids.len()).collect();
    for k in 0..p.person.len() {
        let (a, b) = (
            find(&mut parent, ix(p.person[k])),
            find(&mut parent, ix(p.partner[k])),
        );
        // the root is the smaller index, so the smallest ID in the network
        if a != b {
            let (lo, hi) = (a.min(b), a.max(b));
            parent[hi] = lo;
        }
    }
    let roots: Vec<usize> = (0..ids.len()).map(|k| find(&mut parent, k)).collect();
    let mut size = vec![0i64; ids.len()];
    for &r in &roots {
        size[r] += 1;
    }
    let mut t = NetworksTable::default();
    for (k, &id) in ids.iter().enumerate() {
        t.person.push(id);
        t.network.push(ids[roots[k]]);
        t.size.push(size[roots[k]]);
    }
    t
}

#[cfg(test)]
mod tests {
    use super::*;

    fn pairs(v: &[(i64, i64)]) -> PartnersTable {
        let mut t = PartnersTable::default();
        for &(a, b) in v {
            for (x, y) in [(a, b), (b, a)] {
                t.union.push(0);
                t.person.push(x);
                t.mtype.push(4);
                t.partner.push(y);
                t.partner_mtype.push(4);
            }
        }
        t
    }

    #[test]
    fn networks_are_components_named_by_their_smallest_id() {
        // 9-3-7 a chain joined at its middle; 5-8 apart; 12-2 then 2-9 joins the first
        let t = networks(&pairs(&[(9, 3), (3, 7), (5, 8), (12, 2), (2, 9)]));
        assert_eq!(t.person, [2, 3, 5, 7, 8, 9, 12]);
        assert_eq!(t.network, [2, 2, 5, 2, 5, 2, 2]);
        assert_eq!(t.size, [5, 5, 2, 5, 2, 5, 5]);
        assert!(networks(&PartnersTable::default()).person.is_empty());
    }
}
