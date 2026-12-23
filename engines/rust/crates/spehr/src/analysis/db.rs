//! The analyses' input (spec section 2): a SPEHR database's data tables and its metadata; the
//! codes by ID [Q17], and the analysis concepts and counterparts from the database's own
//! metadata (`docs/design/spehr-metadata.md`); the influence rows the analyses use, those whose
//! every reference exists, and a report of the others (`A_Dropped_Influences`) [Q18].

use std::collections::HashMap;
use std::hash::{BuildHasherDefault, Hasher};

use super::time::{Ts, US_PER_SECOND, to_second};
use crate::schema;
use crate::tables::{NAT, Tables};

// ---------------------------------------------------------------------------------- tables

/// `States`.
#[derive(Clone, Debug, Default)]
pub struct States {
    /// `State_ID`.
    pub id: Vec<i64>,
    /// `State_Type_ID`.
    pub type_id: Vec<i64>,
}

/// `Events`: the columns the analyses read.
#[derive(Clone, Debug, Default)]
pub struct Events {
    /// `Event_ID`.
    pub id: Vec<i64>,
    /// `Event_Type_ID`.
    pub type_id: Vec<i64>,
    /// `Observation_Event_ID`.
    pub obs_event: Vec<i64>,
    /// `Event_Timestamp`; `None` for missing.
    pub timestamp: Vec<Option<Ts>>,
}

/// `Influences`: the columns the analyses read (`Observation_Event_ID` is not used).
#[derive(Clone, Debug, Default)]
pub struct Influences {
    /// `Influence_Type_ID`.
    pub type_id: Vec<i64>,
    /// `Event_ID`.
    pub event: Vec<i64>,
    /// `State_ID`.
    pub state: Vec<i64>,
    /// `Observation_Action_ID`.
    pub obs_action: Vec<i64>,
}

/// `State_Numbers`.
#[derive(Clone, Debug, Default)]
pub struct StateNumbers {
    /// `State_ID`.
    pub state: Vec<i64>,
    /// `State_Type_ID` of the row.
    pub state_type: Vec<i64>,
    /// `Attribute_Type_ID`.
    pub attribute: Vec<i64>,
    /// `Observation_Event_ID`: the event that recorded the value; `None` for missing [Q16].
    pub obs_event: Vec<Option<i64>>,
    /// `State_Number`.
    pub value: Vec<i64>,
}

/// `State_Texts`.
#[derive(Clone, Debug, Default)]
pub struct StateTexts {
    /// `State_ID`.
    pub state: Vec<i64>,
    /// `State_Type_ID` of the row.
    pub state_type: Vec<i64>,
    /// `Attribute_Type_ID`.
    pub attribute: Vec<i64>,
    /// `Observation_Event_ID`; `None` for missing [Q16].
    pub obs_event: Vec<Option<i64>>,
    /// `State_Text`; `None` for missing.
    pub value: Vec<Option<String>>,
}

/// `Event_Texts` (`Event_Type_ID` and `Observation_Event_ID` are not used).
#[derive(Clone, Debug, Default)]
pub struct EventTexts {
    /// `Event_ID`.
    pub event: Vec<i64>,
    /// `Attribute_Type_ID`.
    pub attribute: Vec<i64>,
    /// `Event_Text`; `None` for missing.
    pub value: Vec<Option<String>>,
}

/// `Memberships`: the columns the graph and structure extracts read (spec 4.12, 4.15).
#[derive(Clone, Debug, Default)]
pub struct Memberships {
    /// `Collection_State_ID`.
    pub collection: Vec<i64>,
    /// `Membership_State_ID`: a residence, or the union itself.
    pub membership: Vec<i64>,
    /// `Member_State_ID`.
    pub member: Vec<i64>,
    /// `Membership_Type_ID`.
    pub type_id: Vec<i64>,
}

/// A metadata row: an ID and its name (`State_Types`, `Event_Types`, `Influence_Actions`,
/// `Observation_Actions`, `Attribute_Types`).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Named {
    /// The ID.
    pub id: i64,
    /// The name.
    pub name: String,
}

/// A row of `Influence_Types`: the columns the analyses read.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct InfluenceTypeRow {
    /// `Influence_Type_ID`.
    pub id: i64,
    /// `Influence_Name`.
    pub name: String,
    /// `Influence_Action_ID`.
    pub action: i64,
    /// `Counterpart_Influence_Type_ID`.
    pub counterpart: Option<i64>,
}

/// A row of `Analysis_Concepts`.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ConceptRow {
    /// `Analysis_Concept_ID`.
    pub id: i64,
    /// `Analysis_Concept_Name`.
    pub name: String,
    /// `In_Event_Rates`.
    pub in_event_rates: bool,
}

/// A row of `State_Attributes`: the columns the analyses read.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct StateAttributeRow {
    /// `State_Type_ID`.
    pub state_type: i64,
    /// `Attribute_Type_ID`.
    pub attribute: i64,
    /// `State_Attribute_Name`.
    pub name: String,
}

/// A SPEHR database: the data tables the analyses read (spec 2.1) and the metadata that names
/// the codes (spec 2.2). `Event_Numbers` is not used; `Memberships` only by the graph
/// extracts (spec 4.10–4.13).
#[derive(Clone, Debug, Default)]
pub struct Database {
    /// `States`.
    pub states: States,
    /// `Events`.
    pub events: Events,
    /// `Influences`.
    pub influences: Influences,
    /// `State_Numbers`.
    pub state_numbers: StateNumbers,
    /// `State_Texts`.
    pub state_texts: StateTexts,
    /// `Event_Texts`.
    pub event_texts: EventTexts,
    /// `Memberships`.
    pub memberships: Memberships,
    /// `State_Types`.
    pub state_types: Vec<Named>,
    /// `Event_Types`.
    pub event_types: Vec<Named>,
    /// `Influence_Types`.
    pub influence_types: Vec<InfluenceTypeRow>,
    /// `Influence_Actions`.
    pub influence_actions: Vec<Named>,
    /// `Observation_Actions`.
    pub observation_actions: Vec<Named>,
    /// `Attribute_Types`.
    pub attribute_types: Vec<Named>,
    /// `State_Attributes`.
    pub state_attributes: Vec<StateAttributeRow>,
    /// `Analysis_Concepts`.
    pub analysis_concepts: Vec<ConceptRow>,
    /// `Analysis_Influence_Types`: `(concept, influence type)`.
    pub analysis_influence_types: Vec<(i64, i64)>,
}

fn named<T>(rows: &[T], f: impl Fn(&T) -> (i64, &'static str)) -> Vec<Named> {
    rows.iter()
        .map(|r| {
            let (id, name) = f(r);
            Named {
                id,
                name: name.to_string(),
            }
        })
        .collect()
}

impl Database {
    /// The database of tables built by this crate, with the schema's metadata
    /// ([`schema`]); timestamps from seconds to microseconds.
    pub fn from_tables(t: &Tables) -> Database {
        let texts = |v: &[crate::Text]| v.iter().map(|x| Some(x.to_string())).collect();
        let recorded = |v: &[i64]| v.iter().map(|&e| (e >= 0).then_some(e)).collect();
        Database {
            states: States {
                id: t.states.id.clone(),
                type_id: t.states.type_id.clone(),
            },
            events: Events {
                id: t.events.id.clone(),
                type_id: t.events.type_id.clone(),
                obs_event: t.events.obs_event.clone(),
                timestamp: t
                    .events
                    .timestamp
                    .iter()
                    .map(|&s| (s != NAT).then(|| s * US_PER_SECOND))
                    .collect(),
            },
            influences: Influences {
                type_id: t.influences.type_id.clone(),
                event: t.influences.event.clone(),
                state: t.influences.state.clone(),
                obs_action: t.influences.obs_action.clone(),
            },
            state_numbers: StateNumbers {
                state: t.state_numbers.id.clone(),
                state_type: t.state_numbers.type_id.clone(),
                attribute: t.state_numbers.attribute.clone(),
                obs_event: recorded(&t.state_numbers.obs_event),
                value: t.state_numbers.value.clone(),
            },
            state_texts: StateTexts {
                state: t.state_texts.id.clone(),
                state_type: t.state_texts.type_id.clone(),
                attribute: t.state_texts.attribute.clone(),
                obs_event: recorded(&t.state_texts.obs_event),
                value: texts(&t.state_texts.value),
            },
            event_texts: EventTexts {
                event: t.event_texts.id.clone(),
                attribute: t.event_texts.attribute.clone(),
                value: texts(&t.event_texts.value),
            },
            memberships: Memberships {
                collection: t.memberships.collection.clone(),
                membership: t.memberships.membership.clone(),
                member: t.memberships.member.clone(),
                type_id: t.memberships.type_id.clone(),
            },
            state_types: named(&schema::STATE_TYPES, |r| (r.id, r.name)),
            event_types: named(&schema::EVENT_TYPES, |r| (r.id, r.name)),
            influence_types: schema::INFLUENCE_TYPES
                .iter()
                .map(|r| InfluenceTypeRow {
                    id: r.id,
                    name: r.name.to_string(),
                    action: r.action,
                    counterpart: r.counterpart,
                })
                .collect(),
            influence_actions: named(&schema::INFLUENCE_ACTIONS, |r| (r.id, r.name)),
            observation_actions: named(&schema::OBSERVATION_ACTIONS, |r| (r.id, r.name)),
            attribute_types: named(&schema::ATTRIBUTE_TYPES, |r| (r.id, r.name)),
            state_attributes: schema::STATE_ATTRIBUTES
                .iter()
                .map(|r| StateAttributeRow {
                    state_type: r.state_type,
                    attribute: r.attribute_type,
                    name: r.name.to_string(),
                })
                .collect(),
            analysis_concepts: schema::ANALYSIS_CONCEPTS
                .iter()
                .map(|r| ConceptRow {
                    id: r.id,
                    name: r.name.to_string(),
                    in_event_rates: r.in_event_rates,
                })
                .collect(),
            analysis_influence_types: schema::ANALYSIS_INFLUENCE_TYPES.to_vec(),
        }
    }

    /// An error if a table's columns differ in length.
    pub fn check(&self) -> Result<(), String> {
        let same = |name: &str, lens: &[usize]| {
            if lens.iter().all(|&l| l == lens[0]) {
                Ok(())
            } else {
                Err(format!("{name}: columns of different lengths {lens:?}"))
            }
        };
        let (s, e, i) = (&self.states, &self.events, &self.influences);
        same("States", &[s.id.len(), s.type_id.len()])?;
        same(
            "Events",
            &[
                e.id.len(),
                e.type_id.len(),
                e.obs_event.len(),
                e.timestamp.len(),
            ],
        )?;
        same(
            "Influences",
            &[
                i.type_id.len(),
                i.event.len(),
                i.state.len(),
                i.obs_action.len(),
            ],
        )?;
        let n = &self.state_numbers;
        same(
            "State_Numbers",
            &[
                n.state.len(),
                n.state_type.len(),
                n.attribute.len(),
                n.obs_event.len(),
                n.value.len(),
            ],
        )?;
        let t = &self.state_texts;
        same(
            "State_Texts",
            &[
                t.state.len(),
                t.state_type.len(),
                t.attribute.len(),
                t.obs_event.len(),
                t.value.len(),
            ],
        )?;
        let x = &self.event_texts;
        same(
            "Event_Texts",
            &[x.event.len(), x.attribute.len(), x.value.len()],
        )?;
        let m = &self.memberships;
        same(
            "Memberships",
            &[
                m.collection.len(),
                m.membership.len(),
                m.member.len(),
                m.type_id.len(),
            ],
        )
    }
}

// ---------------------------------------------------------------------------------- ids

/// A hasher for integer keys (FxHash's rotate, xor and multiply): several times faster than
/// the standard library's SipHash on the millions of ID lookups the analyses make. The keys are
/// the database's own IDs, so resistance to adversarial keys is not needed.
#[derive(Clone, Copy, Debug, Default)]
pub struct IdHasher(u64);

impl IdHasher {
    fn add(&mut self, x: u64) {
        self.0 = (self.0.rotate_left(5) ^ x).wrapping_mul(0x51_7c_c1_b7_27_22_0a_95);
    }
}

impl Hasher for IdHasher {
    fn finish(&self) -> u64 {
        self.0
    }

    fn write(&mut self, bytes: &[u8]) {
        for &b in bytes {
            self.add(u64::from(b));
        }
    }

    fn write_u64(&mut self, x: u64) {
        self.add(x);
    }

    fn write_i64(&mut self, x: i64) {
        self.add(x as u64);
    }

    fn write_usize(&mut self, x: usize) {
        self.add(x as u64);
    }
}

/// A hash map keyed by IDs, with [`IdHasher`].
pub type IdMap<V> = HashMap<i64, V, BuildHasherDefault<IdHasher>>;

/// A map from IDs to the position of their first row: a vector when the IDs are dense, a hash
/// map otherwise.
#[derive(Clone, Debug)]
pub struct IdIndex {
    min: i64,
    dense: Vec<u32>,
    sparse: IdMap<u32>,
}

const NONE: u32 = u32::MAX;

impl IdIndex {
    /// The index of `ids` (rows past `u32::MAX - 1` are not indexed).
    pub fn new(ids: &[i64]) -> IdIndex {
        let (lo, hi) = ids
            .iter()
            .fold((i64::MAX, i64::MIN), |(a, b), &x| (a.min(x), b.max(x)));
        let mut ix = IdIndex {
            min: lo,
            dense: Vec::new(),
            sparse: IdMap::default(),
        };
        if ids.is_empty() {
            return ix;
        }
        let span = (hi as i128 - lo as i128) as u128;
        if span <= 4 * ids.len() as u128 + 1024 {
            ix.dense = vec![NONE; span as usize + 1];
            for (k, &id) in ids.iter().enumerate().take(NONE as usize) {
                let slot = &mut ix.dense[(id - lo) as usize];
                if *slot == NONE {
                    *slot = k as u32;
                }
            }
        } else {
            for (k, &id) in ids.iter().enumerate().take(NONE as usize) {
                ix.sparse.entry(id).or_insert(k as u32);
            }
        }
        ix
    }

    /// The first row with `id`.
    pub fn get(&self, id: i64) -> Option<usize> {
        if self.dense.is_empty() {
            return self.sparse.get(&id).map(|&k| k as usize);
        }
        let k = id.checked_sub(self.min)?;
        if k < 0 {
            return None;
        }
        match self.dense.get(k as usize) {
            Some(&r) if r != NONE => Some(r as usize),
            _ => None,
        }
    }

    /// Whether `id` has a row.
    pub fn has(&self, id: i64) -> bool {
        self.get(id).is_some()
    }
}

// ---------------------------------------------------------------------------------- codes

/// What an influence type is to the analyses, from the analysis concepts it belongs to
/// (`Analysis_Influence_Types`).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Role {
    /// Concept "Born": the person's own birth.
    BirthStarts,
    /// Concept "In-migration".
    MoveIn,
    /// Concept "Out-migration".
    MoveOut,
    /// Concept "HIV infection".
    Infection,
    /// Concept "HIV test".
    Test,
    /// Concept "Mother's death": the death of a mother who is not in the record.
    MotherDies,
    /// Any other influence type.
    Other,
}

/// An influence type as the analyses see it.
#[derive(Clone, Debug)]
pub struct IType {
    /// `Influence_Type_ID`.
    pub id: i64,
    /// `Influence_Name`.
    pub name: String,
    /// Its influence action is Start (it gives a DOB, spec 2.5).
    pub starts: bool,
    /// Its influence action is Stop (it gives a DOD).
    pub stops: bool,
    /// Its role, from its analysis concepts.
    pub role: Role,
    /// Its event kind: the analysis concept with `In_Event_Rates` it belongs to, if any.
    pub kind: Option<i64>,
    /// `Counterpart_Influence_Type_ID`.
    pub counterpart: Option<i64>,
    /// Its `Influence_Action_ID` has a row in `Influence_Actions`.
    pub known_action: bool,
}

/// The influence types' concepts and counterparts, and the names the output shows, from the
/// database's own metadata; everything else is matched by ID (`crate::schema`) [Q17].
#[derive(Clone, Debug, Default)]
pub struct Codes {
    /// The influence types, in table order; [`Codes::itype`] finds one by ID.
    pub itypes: Vec<IType>,
    itype_ix: IdMap<usize>,
    /// `Event_Name` by `Event_Type_ID`.
    pub event_names: IdMap<String>,
    /// `Observation_Action_Name` by ID.
    pub action_names: IdMap<String>,
    /// `Attribute_Name` by ID.
    pub attribute_names: IdMap<String>,
    /// The event kinds' names (`Analysis_Concept_Name`) by concept ID, every concept with
    /// `In_Event_Rates`.
    pub kind_names: IdMap<String>,
    state_types: IdMap<()>,
}

fn first_names(rows: &[Named]) -> IdMap<String> {
    let mut m = IdMap::default();
    for r in rows {
        m.entry(r.id).or_insert_with(|| r.name.clone());
    }
    m
}

impl Codes {
    /// The codes of `db`'s metadata. Where an ID appears twice in a metadata table, its first
    /// row is used.
    pub fn resolve(db: &Database) -> Codes {
        use crate::schema::*;
        let rated: IdMap<()> = db
            .analysis_concepts
            .iter()
            .filter(|r| r.in_event_rates)
            .map(|r| (r.id, ()))
            .collect();
        let mut itypes = Vec::new();
        let mut itype_ix = IdMap::default();
        for r in &db.influence_types {
            if itype_ix.contains_key(&r.id) {
                continue;
            }
            let concepts: Vec<i64> = db
                .analysis_influence_types
                .iter()
                .filter(|x| x.1 == r.id)
                .map(|x| x.0)
                .collect();
            let is = |c: i64| concepts.contains(&c);
            let role = if is(C_BORN) {
                Role::BirthStarts
            } else if is(C_IN_MIGRATION) {
                Role::MoveIn
            } else if is(C_OUT_MIGRATION) {
                Role::MoveOut
            } else if is(C_HIV_INFECTION) {
                Role::Infection
            } else if is(C_HIV_TEST) {
                Role::Test
            } else if is(C_MOTHER_DIES) {
                Role::MotherDies
            } else {
                Role::Other
            };
            itype_ix.insert(r.id, itypes.len());
            itypes.push(IType {
                id: r.id,
                name: r.name.clone(),
                starts: r.action == A_START,
                stops: r.action == A_STOP,
                role,
                kind: concepts.iter().copied().find(|c| rated.contains_key(c)),
                counterpart: r.counterpart,
                known_action: db.influence_actions.iter().any(|a| a.id == r.action),
            });
        }
        Codes {
            itypes,
            itype_ix,
            event_names: first_names(&db.event_types),
            action_names: first_names(&db.observation_actions),
            attribute_names: first_names(&db.attribute_types),
            kind_names: db
                .analysis_concepts
                .iter()
                .filter(|r| r.in_event_rates)
                .map(|r| (r.id, r.name.clone()))
                .collect(),
            state_types: db.state_types.iter().map(|r| (r.id, ())).collect(),
        }
    }

    /// The index in [`Codes::itypes`] of influence type `id`.
    pub fn itype(&self, id: i64) -> Option<usize> {
        self.itype_ix.get(&id).copied()
    }
}

// ---------------------------------------------------------------------------------- rows

/// An influence row the analyses use (spec 2.3), with what they need of its event.
#[derive(Clone, Copy, Debug)]
pub struct Inf {
    /// The event's row in `Events`.
    pub event: u32,
    /// `State_ID`.
    pub state: i64,
    /// The influence type's index in [`Codes::itypes`].
    pub itype: u32,
    /// `Observation_Action_ID`.
    pub action: i64,
    /// The event's timestamp, to the second [Q20].
    pub ts: Ts,
}

/// Why an influence row cannot be used (spec 2.3) [Q18]: the first problem found, in this order.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub enum Problem {
    /// No row in `Influence_Types`.
    UnknownInfluenceType,
    /// Its type's `Influence_Action_ID` has no row in `Influence_Actions`.
    UnknownInfluenceAction,
    /// No row in `Events`.
    MissingEvent,
    /// The event's `Event_Type_ID` has no row in `Event_Types`.
    UnknownEventType,
    /// The event has no timestamp.
    NoTimestamp,
    /// No row in `States`.
    MissingState,
    /// The state's `State_Type_ID` has no row in `State_Types`.
    UnknownStateType,
    /// No row in `Observation_Actions`.
    UnknownObservationAction,
}

impl Problem {
    /// The text of `A_Dropped_Influences.Problem`.
    pub fn label(self) -> &'static str {
        match self {
            Problem::UnknownInfluenceType => "unknown influence type",
            Problem::UnknownInfluenceAction => "unknown influence action",
            Problem::MissingEvent => "missing event",
            Problem::UnknownEventType => "unknown event type",
            Problem::NoTimestamp => "event with no timestamp",
            Problem::MissingState => "missing state",
            Problem::UnknownStateType => "unknown state type",
            Problem::UnknownObservationAction => "unknown observation action",
        }
    }
}

/// An influence row the analyses cannot use (`A_Dropped_Influences`) [Q18].
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub struct Dropped {
    /// `Event_ID`.
    pub event: i64,
    /// `State_ID`.
    pub state: i64,
    /// `Influence_Type_ID`.
    pub itype: i64,
    /// `Observation_Action_ID`.
    pub action: i64,
    /// Why.
    pub problem: Problem,
}

/// The influence rows whose influence type, influence action, event, event type, timestamp,
/// state, state type and observation action all exist (spec 2.3), in table order; and the
/// others, each with its first problem, in order of event, state, influence type and
/// observation action [Q18].
pub fn qualified_influences(
    db: &Database,
    codes: &Codes,
    events: &IdIndex,
) -> (Vec<Inf>, Vec<Dropped>) {
    let states = IdIndex::new(&db.states.id);
    let i = &db.influences;
    let mut out = Vec::with_capacity(i.type_id.len());
    let mut dropped = Vec::new();
    for k in 0..i.type_id.len() {
        let it = codes.itype(i.type_id[k]);
        let e = events.get(i.event[k]);
        let s = states.get(i.state[k]);
        let ts = e.and_then(|e| db.events.timestamp[e]).map(to_second);
        let problem = if it.is_none() {
            Some(Problem::UnknownInfluenceType)
        } else if !it.is_some_and(|it| codes.itypes[it].known_action) {
            Some(Problem::UnknownInfluenceAction)
        } else if e.is_none() {
            Some(Problem::MissingEvent)
        } else if !e.is_some_and(|e| codes.event_names.contains_key(&db.events.type_id[e])) {
            Some(Problem::UnknownEventType)
        } else if ts.is_none() {
            Some(Problem::NoTimestamp)
        } else if s.is_none() {
            Some(Problem::MissingState)
        } else if !s.is_some_and(|s| codes.state_types.contains_key(&db.states.type_id[s])) {
            Some(Problem::UnknownStateType)
        } else if !codes.action_names.contains_key(&i.obs_action[k]) {
            Some(Problem::UnknownObservationAction)
        } else {
            None
        };
        match (problem, it, e, ts) {
            (None, Some(it), Some(e), Some(ts)) => out.push(Inf {
                event: e as u32,
                state: i.state[k],
                itype: it as u32,
                action: i.obs_action[k],
                ts,
            }),
            (p, ..) => dropped.push(Dropped {
                event: i.event[k],
                state: i.state[k],
                itype: i.type_id[k],
                action: i.obs_action[k],
                problem: p.unwrap_or(Problem::UnknownInfluenceType),
            }),
        }
    }
    dropped.sort_unstable();
    (out, dropped)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn id_index_dense_and_sparse() {
        let d = IdIndex::new(&[5, 3, 9, 3]);
        assert_eq!(
            (d.get(3), d.get(5), d.get(9), d.get(4), d.get(-1)),
            (Some(1), Some(0), Some(2), None, None)
        );
        let s = IdIndex::new(&[1, 1 << 40, -7]);
        assert_eq!(
            (s.get(1 << 40), s.get(-7), s.get(2)),
            (Some(1), Some(2), None)
        );
        assert!(!IdIndex::new(&[]).has(0));
    }

    #[test]
    fn codes_from_the_schema() {
        let db = Database::from_tables(&Tables::default());
        let c = Codes::resolve(&db);
        let birth = &c.itypes[c.itype(7).unwrap()];
        assert!(birth.starts && !birth.stops && birth.role == Role::BirthStarts);
        let death = &c.itypes[c.itype(9).unwrap()];
        assert!(death.stops && death.kind == Some(crate::schema::C_DEATH));
        assert_eq!(c.itypes[c.itype(66).unwrap()].role, Role::Test);
        assert_eq!(c.itypes[c.itype(5).unwrap()].role, Role::Other);
        // roles have their own types; a birth is a kind for the mother and the father (by sex)
        for t in [70, 71] {
            assert_eq!(
                c.itypes[c.itype(t).unwrap()].kind,
                Some(crate::schema::C_BIRTH)
            );
        }
        assert_eq!(c.itypes[c.itype(7).unwrap()].counterpart, Some(70));
        assert_eq!(c.kind_names[&6], "Marriage");
        assert_eq!(c.event_names[&crate::schema::ET_END], "End of record");
    }

    #[test]
    fn unusable_influences_are_reported() {
        let mut db = Database::from_tables(&Tables::default());
        db.states.id = vec![1, 2];
        db.states.type_id = vec![2, 99];
        db.events.id = vec![1, 2];
        db.events.type_id = vec![2, 2];
        db.events.obs_event = vec![1, 2];
        db.events.timestamp = vec![Some(1_500_000), None];
        let i = &mut db.influences;
        for (t, e, s, a) in [
            (5, 1, 1, 1),
            (999, 1, 1, 1),
            (5, 7, 1, 1),
            (5, 2, 1, 1),
            (5, 1, 3, 1),
            (5, 1, 2, 1),
            (5, 1, 1, 9),
        ] {
            i.type_id.push(t);
            i.event.push(e);
            i.state.push(s);
            i.obs_action.push(a);
        }
        let codes = Codes::resolve(&db);
        let (used, dropped) = qualified_influences(&db, &codes, &IdIndex::new(&db.events.id));
        assert_eq!(used.len(), 1);
        assert_eq!(used[0].ts, 1_000_000); // to the second [Q20]
        let p: Vec<Problem> = dropped.iter().map(|d| d.problem).collect();
        use Problem::*;
        assert_eq!(
            p,
            [
                UnknownObservationAction,
                UnknownInfluenceType,
                UnknownStateType,
                MissingState,
                NoTimestamp,
                MissingEvent
            ]
        );
    }
}
