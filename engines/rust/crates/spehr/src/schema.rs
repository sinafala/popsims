//! The SPEHR schema: the metadata tables (the `*_Types` tables and the attribute definitions),
//! the codes the builders use, and the data tables' column names (`spehs/spehr.py`).
//!
//! The tables, their columns and the metadata with IDs 1-13 (influence types), 1-5 (event types,
//! attribute types) and 1-3 (state types) are those of the SPEHR 2.0 example databases
//! (`SPEHR-Repeated-Demographic-Survey-OR-Population-Register-2.0.mdb`), so the example
//! databases' queries run unchanged. The household simulator's own kinds of state, event,
//! influence and attribute come after them; SPEHS adds partnerships (marriages and affairs),
//! pregnancies and HIV infections (state types 6 and 7), and events for affairs, conceptions,
//! pregnancy losses, infections and HIV tests (event types 8-13).
//!
//! The metadata are data, not code: one CSV file per table in `python/spehs/spehs/data/spehr`
//! (see its README), compiled in here and read by the Python (`spehr.META`) from the same
//! files. They are the only place the database's semantics are defined. The codes below name
//! the IDs the builders use; the tests check them against the files' names.

use std::sync::LazyLock;

// ---------------------------------------------------------------------------------- codes

/// State type: a place.
pub const ST_PLACE: i64 = 1;
/// State type: a person.
pub const ST_PERSON: i64 = 2;
/// State type: a household.
pub const ST_HOUSEHOLD: i64 = 3;
/// State type: a union (marriage or affair).
pub const ST_UNION: i64 = 4;
/// State type: a residence (a person's membership of a household).
pub const ST_RESIDENCE: i64 = 5;
/// State type: a pregnancy.
pub const ST_PREGNANCY: i64 = 6;
/// State type: an HIV infection.
pub const ST_INFECTION: i64 = 7;

/// Event type: the start of a study.
pub const ET_INITIATE: i64 = 1;
/// Event type: an observation (a visit).
pub const ET_OBSERVATION: i64 = 2;
/// Event type: a birth.
pub const ET_BIRTH: i64 = 3;
/// Event type: a death.
pub const ET_DEATH: i64 = 4;
/// Event type: a move (into or out of the study area).
pub const ET_MOVE: i64 = 5;
/// Event type: a wedding.
pub const ET_WEDDING: i64 = 6;
/// Event type: a separation.
pub const ET_SEPARATION: i64 = 7;
/// Event type: an affair begins.
pub const ET_AFFAIR_START: i64 = 8;
/// Event type: an affair ends.
pub const ET_AFFAIR_END: i64 = 9;
/// Event type: a conception.
pub const ET_CONCEPTION: i64 = 10;
/// Event type: a pregnancy loss.
pub const ET_LOSS: i64 = 11;
/// Event type: an HIV infection.
pub const ET_INFECTION: i64 = 12;
/// Event type: an HIV test offered.
pub const ET_TEST: i64 = 13;
/// Event type: the end of the record (the counterpart of Initiate).
pub const ET_END: i64 = 14;

/// Influence action: starts a state.
pub const A_START: i64 = 1;
/// Influence action: during a state.
pub const A_DURING: i64 = 2;
/// Influence action: stops a state.
pub const A_STOP: i64 = 3;
/// Influence action: refers to a state that may have ended (a posthumous father).
pub const A_REFERS: i64 = 6;

/// Observation action: observation of the state starts.
pub const O_START: i64 = 1;
/// Observation action: observation stops and restarts (a routine observation).
pub const O_STOPSTART: i64 = 2;
/// Observation action: observation of the state stops.
pub const O_STOP: i64 = 3;
/// Observation action: no effect on observation.
pub const O_NONE: i64 = 4;

/// Membership type: household residence.
pub const M_RESIDENCE: i64 = 1;
/// Membership type: the wife in a marriage.
pub const M_WIFE: i64 = 2;
/// Membership type: the husband in a marriage.
pub const M_HUSBAND: i64 = 3;
/// Membership type: a partner in an affair.
pub const M_AFFAIR: i64 = 4;

/// Attribute type: name.
pub const AT_NAME: i64 = 1;
/// Attribute type: sex (0 female, 1 male).
pub const AT_SEX: i64 = 2;
/// Attribute type: the simulator's key of a person, household or union.
pub const AT_KEY: i64 = 6;
/// Attribute type: a visit's fieldwork round.
pub const AT_ROUND: i64 = 7;
/// Attribute type: whether a visit found the household.
pub const AT_FOUND: i64 = 8;
/// Attribute type: a move's kind (return or first arrival).
pub const AT_MOVE_KIND: i64 = 9;
/// Attribute type: how a person entered the record.
pub const AT_ENTRY: i64 = 10;
/// Attribute type: sex-drive class.
pub const AT_SEX_DRIVE: i64 = 11;
/// Attribute type: circumcised.
pub const AT_CIRC: i64 = 12;
/// Attribute type: true cause of death.
pub const AT_CAUSE: i64 = 13;
/// Attribute type: cause of death by verbal autopsy.
pub const AT_VA: i64 = 14;
/// Attribute type: HIV test result.
pub const AT_RESULT: i64 = 15;
/// Attribute type: union type (marriage or affair).
pub const AT_UNION_TYPE: i64 = 16;
/// Attribute type: whether a record holds every HIV infection of its people (on its Initiate
/// event, with the text [`ALL_RECORDED`]).
pub const AT_INFECTIONS: i64 = 17;
/// The text of [`AT_INFECTIONS`] on the Initiate event of a record that holds every HIV
/// infection of its people (a complete history): the analyses then count no infection as none,
/// not as unknown (spec 2.2, Q2).
pub const ALL_RECORDED: &str = "all recorded";

/// Analysis concept: the person's own birth (`Analysis_Concepts`).
pub const C_BORN: i64 = 1;
/// Analysis concept: a woman gives birth.
pub const C_BIRTH: i64 = 2;
/// Analysis concept: the person dies.
pub const C_DEATH: i64 = 3;
/// Analysis concept: the person moves into the study area.
pub const C_IN_MIGRATION: i64 = 4;
/// Analysis concept: the person moves out of the study area.
pub const C_OUT_MIGRATION: i64 = 5;
/// Analysis concept: the person is infected with HIV.
pub const C_HIV_INFECTION: i64 = 11;
/// Analysis concept: the person's mother, who is not in the record, dies.
pub const C_MOTHER_DIES: i64 = 13;
/// Analysis concept: the person is offered an HIV test.
pub const C_HIV_TEST: i64 = 12;

// ---------------------------------------------------------------------------------- files

/// The metadata files (`python/spehs/spehs/data/spehr`), compiled in, in the order the tables
/// are written (`spehr.META_TABLES`).
const FILES: [(&str, &str); 12] = [
    (
        "State_Types",
        include_str!("../../../../../python/spehs/spehs/data/spehr/State_Types.csv"),
    ),
    (
        "Event_Types",
        include_str!("../../../../../python/spehs/spehs/data/spehr/Event_Types.csv"),
    ),
    (
        "Influence_Actions",
        include_str!("../../../../../python/spehs/spehs/data/spehr/Influence_Actions.csv"),
    ),
    (
        "Observation_Actions",
        include_str!("../../../../../python/spehs/spehs/data/spehr/Observation_Actions.csv"),
    ),
    (
        "Influence_Types",
        include_str!("../../../../../python/spehs/spehs/data/spehr/Influence_Types.csv"),
    ),
    (
        "Membership_Types",
        include_str!("../../../../../python/spehs/spehs/data/spehr/Membership_Types.csv"),
    ),
    (
        "Attribute_Types",
        include_str!("../../../../../python/spehs/spehs/data/spehr/Attribute_Types.csv"),
    ),
    (
        "State_Attributes",
        include_str!("../../../../../python/spehs/spehs/data/spehr/State_Attributes.csv"),
    ),
    (
        "Event_Attributes",
        include_str!("../../../../../python/spehs/spehs/data/spehr/Event_Attributes.csv"),
    ),
    (
        "Analysis_Concepts",
        include_str!("../../../../../python/spehs/spehs/data/spehr/Analysis_Concepts.csv"),
    ),
    (
        "Analysis_Influence_Types",
        include_str!("../../../../../python/spehs/spehs/data/spehr/Analysis_Influence_Types.csv"),
    ),
    (
        "Metadata_Version",
        include_str!("../../../../../python/spehs/spehs/data/spehr/Metadata_Version.csv"),
    ),
];

/// One parsed metadata file: its header and rows of cells.
struct File {
    header: Vec<&'static str>,
    rows: Vec<Vec<&'static str>>,
}

/// Parse a CSV file (RFC 4180: fields may be quoted, a quote inside one is doubled). A field
/// with a doubled quote is the only one copied (and kept for the program's life).
fn parse(text: &'static str) -> File {
    let mut lines = Vec::new();
    let mut row = Vec::new();
    let b = text.as_bytes();
    let mut i = 0;
    while i < b.len() {
        let (field, next) = if b[i] == b'"' {
            let mut j = i + 1;
            let mut escaped = false;
            loop {
                assert!(j < b.len(), "unterminated quote in a metadata file");
                if b[j] == b'"' {
                    if j + 1 < b.len() && b[j + 1] == b'"' {
                        escaped = true;
                        j += 2;
                        continue;
                    }
                    break;
                }
                j += 1;
            }
            let raw = &text[i + 1..j];
            let f: &'static str = if escaped {
                Box::leak(raw.replace("\"\"", "\"").into_boxed_str())
            } else {
                raw
            };
            (f, j + 1)
        } else {
            let j = text[i..].find([',', '\n', '\r']).map_or(b.len(), |k| i + k);
            (&text[i..j], j)
        };
        row.push(field);
        i = next;
        if i < b.len() && b[i] == b',' {
            i += 1;
            if i < b.len() && b[i] != b'\n' && b[i] != b'\r' {
                continue;
            }
            row.push(""); // the line ends in a comma: its last cell is empty
        }
        while i < b.len() && (b[i] == b'\r' || b[i] == b'\n') {
            i += 1;
        }
        lines.push(std::mem::take(&mut row));
    }
    let mut it = lines.into_iter();
    let header = it.next().expect("a metadata file has a header");
    let rows: Vec<Vec<&str>> = it.collect();
    for r in &rows {
        assert_eq!(
            r.len(),
            header.len(),
            "a metadata row has the wrong number of cells"
        );
    }
    File { header, rows }
}

/// The parsed files, by name.
static PARSED: LazyLock<Vec<(&'static str, File)>> =
    LazyLock::new(|| FILES.iter().map(|&(n, t)| (n, parse(t))).collect());

/// The rows of metadata table `name`, as `f` of a lookup of each row's cells by column name.
fn rows<T>(name: &str, f: impl Fn(&Row) -> T) -> Vec<T> {
    let file = &PARSED
        .iter()
        .find(|(n, _)| *n == name)
        .unwrap_or_else(|| panic!("no metadata table {name}"))
        .1;
    file.rows
        .iter()
        .map(|cells| {
            f(&Row {
                header: &file.header,
                cells,
            })
        })
        .collect()
}

/// A row of a metadata file, its cells looked up by column name.
struct Row<'a> {
    header: &'a [&'static str],
    cells: &'a [&'static str],
}

impl Row<'_> {
    fn text(&self, col: &str) -> &'static str {
        let k = self.header.iter().position(|h| *h == col);
        self.cells[k.unwrap_or_else(|| panic!("no metadata column {col}"))]
    }
    fn int(&self, col: &str) -> i64 {
        self.opt(col)
            .unwrap_or_else(|| panic!("metadata column {col} is empty"))
    }
    fn opt(&self, col: &str) -> Option<i64> {
        let v = self.text(col);
        (!v.is_empty()).then(|| {
            v.parse()
                .unwrap_or_else(|_| panic!("metadata column {col}: {v:?} is not a whole number"))
        })
    }
}

// ---------------------------------------------------------------------------------- rows

/// A row of `State_Types`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct StateType {
    /// `State_Type_ID`.
    pub id: i64,
    /// `State_Name`.
    pub name: &'static str,
    /// `State_Description`.
    pub description: &'static str,
}

/// A row of `Event_Types`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct EventType {
    /// `Event_Type_ID`.
    pub id: i64,
    /// `Event_Name`.
    pub name: &'static str,
    /// `Event_Description`.
    pub description: &'static str,
}

/// A row of `Influence_Actions` or `Observation_Actions`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Action {
    /// `Influence_Action_ID` or `Observation_Action_ID`.
    pub id: i64,
    /// The name.
    pub name: &'static str,
    /// The description.
    pub description: &'static str,
}

/// A row of `Influence_Types`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct InfluenceType {
    /// `Influence_Type_ID`.
    pub id: i64,
    /// `Influence_Name`.
    pub name: &'static str,
    /// `Influence_Description`.
    pub description: &'static str,
    /// `Event_Type_ID`.
    pub event_type: i64,
    /// `State_Type_ID`.
    pub state_type: i64,
    /// `Influence_Action_ID`.
    pub action: i64,
    /// `Counterpart_Influence_Type_ID`: the influence of the person on the other side of this
    /// one in the same event (the baby for a mother at a birth), if any. `Other_Person_ID`.
    pub counterpart: Option<i64>,
}

/// A row of `Membership_Types`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct MembershipType {
    /// `Membership_Type_ID`.
    pub id: i64,
    /// `Membership_Name`.
    pub name: &'static str,
    /// `Membership_Description`.
    pub description: &'static str,
    /// `Collection_State_Type_ID`.
    pub collection_type: i64,
    /// `Member_State_Type_ID`.
    pub member_type: i64,
}

/// A row of `Attribute_Types`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct AttributeType {
    /// `Attribute_Type_ID`.
    pub id: i64,
    /// `Attribute_Name`.
    pub name: &'static str,
    /// `Attribute_Data_Type`.
    pub data_type: &'static str,
    /// `Attribute_Description`.
    pub description: &'static str,
}

/// A row of `State_Attributes`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct StateAttribute {
    /// `State_Type_ID`.
    pub state_type: i64,
    /// `Attribute_Type_ID`.
    pub attribute_type: i64,
    /// `State_Attribute_Name`.
    pub name: &'static str,
    /// `State_Attribute_Description`.
    pub description: &'static str,
}

/// A row of `Event_Attributes`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct EventAttribute {
    /// `Event_Type_ID`.
    pub event_type: i64,
    /// `Attribute_Type_ID`.
    pub attribute_type: i64,
    /// `Event_Attribute_Name`.
    pub name: &'static str,
    /// `Event_Attribute_Description`.
    pub description: &'static str,
}

/// `State_Types`: the kinds of state.
pub static STATE_TYPES: LazyLock<Vec<StateType>> = LazyLock::new(|| {
    rows("State_Types", |r| StateType {
        id: r.int("State_Type_ID"),
        name: r.text("State_Name"),
        description: r.text("State_Description"),
    })
});

/// `Event_Types`: the kinds of event.
pub static EVENT_TYPES: LazyLock<Vec<EventType>> = LazyLock::new(|| {
    rows("Event_Types", |r| EventType {
        id: r.int("Event_Type_ID"),
        name: r.text("Event_Name"),
        description: r.text("Event_Description"),
    })
});

fn actions(table: &str, prefix: &str) -> Vec<Action> {
    let (id, name, desc) = (
        format!("{prefix}_Action_ID"),
        format!("{prefix}_Action_Name"),
        format!("{prefix}_Action_Description"),
    );
    rows(table, |r| Action {
        id: r.int(&id),
        name: r.text(&name),
        description: r.text(&desc),
    })
}

/// `Influence_Actions`: what an influence does to its state.
pub static INFLUENCE_ACTIONS: LazyLock<Vec<Action>> =
    LazyLock::new(|| actions("Influence_Actions", "Influence"));

/// `Observation_Actions`: what an influence does to its state's observation.
pub static OBSERVATION_ACTIONS: LazyLock<Vec<Action>> =
    LazyLock::new(|| actions("Observation_Actions", "Observation"));

/// `Influence_Types`: each kind of influence, with its event type, state type and action.
pub static INFLUENCE_TYPES: LazyLock<Vec<InfluenceType>> = LazyLock::new(|| {
    rows("Influence_Types", |r| InfluenceType {
        id: r.int("Influence_Type_ID"),
        name: r.text("Influence_Name"),
        description: r.text("Influence_Description"),
        event_type: r.int("Event_Type_ID"),
        state_type: r.int("State_Type_ID"),
        action: r.int("Influence_Action_ID"),
        counterpart: r.opt("Counterpart_Influence_Type_ID"),
    })
});

/// `Membership_Types`: the kinds of membership (a collection, its member state type).
pub static MEMBERSHIP_TYPES: LazyLock<Vec<MembershipType>> = LazyLock::new(|| {
    rows("Membership_Types", |r| MembershipType {
        id: r.int("Membership_Type_ID"),
        name: r.text("Membership_Name"),
        description: r.text("Membership_Description"),
        collection_type: r.int("Collection_State_Type_ID"),
        member_type: r.int("Member_State_Type_ID"),
    })
});

/// `Attribute_Types`: the kinds of attribute.
pub static ATTRIBUTE_TYPES: LazyLock<Vec<AttributeType>> = LazyLock::new(|| {
    rows("Attribute_Types", |r| AttributeType {
        id: r.int("Attribute_Type_ID"),
        name: r.text("Attribute_Name"),
        data_type: r.text("Attribute_Data_Type"),
        description: r.text("Attribute_Description"),
    })
});

/// `State_Attributes`: which attributes each state type has.
pub static STATE_ATTRIBUTES: LazyLock<Vec<StateAttribute>> = LazyLock::new(|| {
    rows("State_Attributes", |r| StateAttribute {
        state_type: r.int("State_Type_ID"),
        attribute_type: r.int("Attribute_Type_ID"),
        name: r.text("State_Attribute_Name"),
        description: r.text("State_Attribute_Description"),
    })
});

/// `Event_Attributes`: which attributes each event type has.
pub static EVENT_ATTRIBUTES: LazyLock<Vec<EventAttribute>> = LazyLock::new(|| {
    rows("Event_Attributes", |r| EventAttribute {
        event_type: r.int("Event_Type_ID"),
        attribute_type: r.int("Attribute_Type_ID"),
        name: r.text("Event_Attribute_Name"),
        description: r.text("Event_Attribute_Description"),
    })
});

/// A row of `Analysis_Concepts`: a concept the analyses count (a birth to a mother, a death,
/// an in-migration), defined by the influence types in `Analysis_Influence_Types`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct AnalysisConcept {
    /// `Analysis_Concept_ID`.
    pub id: i64,
    /// `Analysis_Concept_Name`: the event kind in the analyses' tables.
    pub name: &'static str,
    /// `Analysis_Concept_Description`.
    pub description: &'static str,
    /// `In_Event_Rates`: whether it is an event kind of `A_Time_Sex_Age_Event_Rates`.
    pub in_event_rates: bool,
}

/// `Analysis_Concepts`.
pub static ANALYSIS_CONCEPTS: LazyLock<Vec<AnalysisConcept>> = LazyLock::new(|| {
    rows("Analysis_Concepts", |r| AnalysisConcept {
        id: r.int("Analysis_Concept_ID"),
        name: r.text("Analysis_Concept_Name"),
        description: r.text("Analysis_Concept_Description"),
        in_event_rates: r.int("In_Event_Rates") == 1,
    })
});

/// `Analysis_Influence_Types`: `(concept, influence type)`, the influence types that make up
/// each concept.
pub static ANALYSIS_INFLUENCE_TYPES: LazyLock<Vec<(i64, i64)>> = LazyLock::new(|| {
    rows("Analysis_Influence_Types", |r| {
        (r.int("Analysis_Concept_ID"), r.int("Influence_Type_ID"))
    })
});

/// The influence types of concept `id`.
pub fn concept_influence_types(id: i64) -> Vec<i64> {
    ANALYSIS_INFLUENCE_TYPES
        .iter()
        .filter(|r| r.0 == id)
        .map(|r| r.1)
        .collect()
}

/// `Metadata_Version`: the version of these metadata, which every database carries.
pub static METADATA_VERSION: LazyLock<&'static str> =
    LazyLock::new(|| rows("Metadata_Version", |r| r.text("Metadata_Version"))[0]);

// ---------------------------------------------------------------------------------- tables

/// A column of a metadata table.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum MetaColumn {
    /// Whole numbers (numpy int64).
    Ints(Vec<i64>),
    /// Whole numbers, some empty (numpy float64 with NaN; written as NULL).
    OptInts(Vec<Option<i64>>),
    /// Text (numpy object arrays of str).
    Texts(Vec<&'static str>),
}

impl MetaColumn {
    /// The number of rows.
    pub fn len(&self) -> usize {
        match self {
            MetaColumn::Ints(v) => v.len(),
            MetaColumn::OptInts(v) => v.len(),
            MetaColumn::Texts(v) => v.len(),
        }
    }

    /// Whether the column has no rows.
    pub fn is_empty(&self) -> bool {
        self.len() == 0
    }
}

/// A metadata table: its name and its columns, in order.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct MetaTable {
    /// The table's name.
    pub name: &'static str,
    /// The columns: name and values.
    pub columns: Vec<(&'static str, MetaColumn)>,
}

/// The metadata tables, as in the files, in order (`spehr.META`). A column is whole numbers
/// when every cell is one or empty (as the Python's `spehr._cell` reads it), else text.
pub fn meta_tables() -> Vec<MetaTable> {
    PARSED
        .iter()
        .map(|(name, f)| {
            let columns = f
                .header
                .iter()
                .enumerate()
                .map(|(k, &col)| {
                    let cells: Vec<&'static str> = f.rows.iter().map(|r| r[k]).collect();
                    let nums: Option<Vec<Option<i64>>> = cells
                        .iter()
                        .map(|c| {
                            if c.is_empty() {
                                Some(None)
                            } else {
                                c.parse().ok().map(Some)
                            }
                        })
                        .collect();
                    let column = match nums {
                        Some(v) if v.iter().all(Option::is_some) => {
                            MetaColumn::Ints(v.into_iter().flatten().collect())
                        }
                        Some(v) if v.iter().any(Option::is_some) => MetaColumn::OptInts(v),
                        _ => MetaColumn::Texts(cells),
                    };
                    (col, column)
                })
                .collect();
            MetaTable { name, columns }
        })
        .collect()
}

/// The data tables' names and columns, in the Python's order (`spehr.DATA_COLUMNS`).
pub const DATA_COLUMNS: [(&str, &[&str]); 8] = [
    ("States", &["State_ID", "State_Type_ID"]),
    (
        "Events",
        &[
            "Event_ID",
            "Event_Type_ID",
            "Observation_Event_ID",
            "Event_Timestamp",
        ],
    ),
    (
        "Influences",
        &[
            "Influence_Type_ID",
            "Event_ID",
            "State_ID",
            "Observation_Event_ID",
            "Observation_Action_ID",
        ],
    ),
    (
        "Memberships",
        &[
            "Collection_State_ID",
            "Membership_State_ID",
            "Member_State_ID",
            "Membership_Percent",
            "Membership_Type_ID",
            "Observation_Event_ID",
        ],
    ),
    (
        "State_Numbers",
        &[
            "State_ID",
            "State_Type_ID",
            "Attribute_Type_ID",
            "Observation_Event_ID",
            "State_Number",
        ],
    ),
    (
        "State_Texts",
        &[
            "State_ID",
            "State_Type_ID",
            "Attribute_Type_ID",
            "Observation_Event_ID",
            "State_Text",
        ],
    ),
    (
        "Event_Numbers",
        &[
            "Event_ID",
            "Event_Type_ID",
            "Attribute_Type_ID",
            "Observation_Event_ID",
            "Event_Number",
        ],
    ),
    (
        "Event_Texts",
        &[
            "Event_ID",
            "Event_Type_ID",
            "Attribute_Type_ID",
            "Observation_Event_ID",
            "Event_Text",
        ],
    ),
];

/// The name of influence type `id` (`spehr.influence_name`), or `None`.
pub fn influence_name(id: i64) -> Option<&'static str> {
    INFLUENCE_TYPES.iter().find(|r| r.id == id).map(|r| r.name)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parse_reads_quotes_and_empty_cells() {
        let f = parse("A,B,C\n1,\"x, \"\"y\"\"\",\n2,,z\r\n");
        assert_eq!(f.header, ["A", "B", "C"]);
        assert_eq!(f.rows, [vec!["1", "x, \"y\"", ""], vec!["2", "", "z"]]);
    }

    #[test]
    fn ids_are_unique_and_references_resolve() {
        fn unique(ids: impl Iterator<Item = i64>) -> Vec<i64> {
            let v: Vec<i64> = ids.collect();
            let mut s = v.clone();
            s.sort_unstable();
            s.dedup();
            assert_eq!(s.len(), v.len(), "duplicate IDs");
            v
        }
        let st = unique(STATE_TYPES.iter().map(|r| r.id));
        let et = unique(EVENT_TYPES.iter().map(|r| r.id));
        let ia = unique(INFLUENCE_ACTIONS.iter().map(|r| r.id));
        unique(OBSERVATION_ACTIONS.iter().map(|r| r.id));
        unique(INFLUENCE_TYPES.iter().map(|r| r.id));
        unique(MEMBERSHIP_TYPES.iter().map(|r| r.id));
        let at = unique(ATTRIBUTE_TYPES.iter().map(|r| r.id));
        for r in INFLUENCE_TYPES.iter() {
            assert!(
                et.contains(&r.event_type) && st.contains(&r.state_type),
                "{}",
                r.name
            );
            assert!(ia.contains(&r.action), "{}", r.name);
        }
        for r in MEMBERSHIP_TYPES.iter() {
            assert!(st.contains(&r.collection_type) && st.contains(&r.member_type));
        }
        for r in STATE_ATTRIBUTES.iter() {
            assert!(
                st.contains(&r.state_type) && at.contains(&r.attribute_type),
                "{}",
                r.name
            );
        }
        for r in EVENT_ATTRIBUTES.iter() {
            assert!(
                et.contains(&r.event_type) && at.contains(&r.attribute_type),
                "{}",
                r.name
            );
        }
        let it = |id: i64| INFLUENCE_TYPES.iter().find(|r| r.id == id);
        // a counterpart is a person's influence in the same kind of event
        for r in INFLUENCE_TYPES.iter() {
            if let Some(c) = r.counterpart {
                let c = it(c).unwrap_or_else(|| panic!("{}: no counterpart {c}", r.name));
                assert_eq!(c.event_type, r.event_type, "{}", r.name);
                assert_eq!(
                    (r.state_type, c.state_type),
                    (ST_PERSON, ST_PERSON),
                    "{}",
                    r.name
                );
            }
        }
        let cs = unique(ANALYSIS_CONCEPTS.iter().map(|r| r.id));
        for &(c, t) in ANALYSIS_INFLUENCE_TYPES.iter() {
            assert!(cs.contains(&c) && it(t).is_some(), "concept {c}, type {t}");
        }
        // an influence counts as at most one event kind
        let mut kinds: Vec<i64> = ANALYSIS_INFLUENCE_TYPES
            .iter()
            .filter(|(c, _)| {
                ANALYSIS_CONCEPTS
                    .iter()
                    .any(|r| r.id == *c && r.in_event_rates)
            })
            .map(|r| r.1)
            .collect();
        let n = kinds.len();
        kinds.sort_unstable();
        kinds.dedup();
        assert_eq!(kinds.len(), n);
        assert!(!METADATA_VERSION.is_empty());
    }

    #[test]
    fn roles_have_their_own_types_and_counterparts() {
        let it = |id: i64| *INFLUENCE_TYPES.iter().find(|r| r.id == id).unwrap();
        // mother, father, baby at a birth; wife and husband; the deceased
        assert_eq!(it(70).name, "Birth, happens to mother, person");
        assert_eq!((it(70).counterpart, it(71).counterpart), (Some(7), Some(7)));
        assert_eq!(it(7).counterpart, Some(70));
        assert_eq!(
            (it(72).counterpart, it(73).counterpart),
            (Some(73), Some(72))
        );
        assert_eq!(it(33).counterpart, Some(72));
        assert_eq!((it(21).counterpart, it(53).counterpart), (Some(9), Some(9)));
        assert_eq!(it(9).counterpart, None);
        assert_eq!(it(78).state_type, ST_UNION);
        assert_eq!(concept_influence_types(6), [72, 73]);
    }

    #[test]
    fn codes_name_the_rows_they_mean() {
        let name =
            |rows: &[(i64, &'static str)], id: i64| rows.iter().find(|r| r.0 == id).map(|r| r.1);
        let st: Vec<_> = STATE_TYPES.iter().map(|r| (r.id, r.name)).collect();
        for (c, n) in [
            (ST_PLACE, "Place"),
            (ST_PERSON, "Person"),
            (ST_HOUSEHOLD, "Household"),
            (ST_UNION, "Union"),
            (ST_RESIDENCE, "Residence"),
            (ST_PREGNANCY, "Pregnancy"),
            (ST_INFECTION, "Infection"),
        ] {
            assert_eq!(name(&st, c), Some(n));
        }
        let et: Vec<_> = EVENT_TYPES.iter().map(|r| (r.id, r.name)).collect();
        for (c, n) in [
            (ET_INITIATE, "Initiate"),
            (ET_OBSERVATION, "Observation"),
            (ET_BIRTH, "Birth"),
            (ET_DEATH, "Death"),
            (ET_MOVE, "Move"),
            (ET_WEDDING, "Wedding"),
            (ET_SEPARATION, "Separation"),
            (ET_AFFAIR_START, "Affair begins"),
            (ET_AFFAIR_END, "Affair ends"),
            (ET_CONCEPTION, "Conception"),
            (ET_LOSS, "Pregnancy loss"),
            (ET_INFECTION, "HIV infection"),
            (ET_TEST, "HIV test"),
            (ET_END, "End of record"),
        ] {
            assert_eq!(name(&et, c), Some(n));
        }
        let ia: Vec<_> = INFLUENCE_ACTIONS.iter().map(|r| (r.id, r.name)).collect();
        for (c, n) in [
            (A_START, "Start"),
            (A_DURING, "During"),
            (A_STOP, "Stop"),
            (A_REFERS, "Refers to"),
        ] {
            assert_eq!(name(&ia, c), Some(n));
        }
        let oa: Vec<_> = OBSERVATION_ACTIONS.iter().map(|r| (r.id, r.name)).collect();
        for (c, n) in [
            (O_START, "Start"),
            (O_STOPSTART, "Stop-Start"),
            (O_STOP, "Stop"),
            (O_NONE, "No change"),
        ] {
            assert_eq!(name(&oa, c), Some(n));
        }
        let mt: Vec<_> = MEMBERSHIP_TYPES.iter().map(|r| (r.id, r.name)).collect();
        for (c, n) in [
            (M_RESIDENCE, "Household residence"),
            (M_WIFE, "Wife"),
            (M_HUSBAND, "Husband"),
            (M_AFFAIR, "Affair partner"),
        ] {
            assert_eq!(name(&mt, c), Some(n));
        }
        let at: Vec<_> = ATTRIBUTE_TYPES.iter().map(|r| (r.id, r.name)).collect();
        for (c, n) in [
            (AT_NAME, "Name"),
            (AT_SEX, "Sex"),
            (AT_KEY, "Simulation key"),
            (AT_ROUND, "Round"),
            (AT_FOUND, "Found"),
            (AT_MOVE_KIND, "Move kind"),
            (AT_ENTRY, "Entry"),
            (AT_SEX_DRIVE, "Sex drive"),
            (AT_CIRC, "Circumcised"),
            (AT_CAUSE, "Cause of death"),
            (AT_VA, "VA cause"),
            (AT_RESULT, "HIV test result"),
            (AT_UNION_TYPE, "Union type"),
            (AT_INFECTIONS, "HIV infections"),
        ] {
            assert_eq!(name(&at, c), Some(n));
        }
        let cs: Vec<_> = ANALYSIS_CONCEPTS.iter().map(|r| (r.id, r.name)).collect();
        for (c, n) in [
            (C_BORN, "Born"),
            (C_BIRTH, "Birth"),
            (C_DEATH, "Death"),
            (C_IN_MIGRATION, "In-migration"),
            (C_OUT_MIGRATION, "Out-migration"),
            (C_HIV_INFECTION, "HIV infection"),
            (C_HIV_TEST, "HIV test"),
            (C_MOTHER_DIES, "Mother's death"),
        ] {
            assert_eq!(name(&cs, c), Some(n));
        }
        assert_eq!(influence_name(69), Some("Wedding, stops, union"));
        assert_eq!(influence_name(0), None);
    }

    #[test]
    fn meta_tables_are_the_files() {
        let m = meta_tables();
        let names: Vec<&str> = m.iter().map(|t| t.name).collect();
        assert_eq!(names, FILES.map(|f| f.0));
        for t in &m {
            let n = t.columns[0].1.len();
            assert!(
                n > 0 && t.columns.iter().all(|(_, c)| c.len() == n),
                "{}",
                t.name
            );
        }
        let it = &m[4];
        assert_eq!(it.name, "Influence_Types");
        assert!(
            matches!(&it.columns[0].1, MetaColumn::Ints(v) if v.len() == INFLUENCE_TYPES.len())
        );
        assert!(matches!(&it.columns[1].1, MetaColumn::Texts(_)));
    }
}
