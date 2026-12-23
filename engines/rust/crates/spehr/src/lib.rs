//! # spehr
//!
//! The SPEHR databases of a SPEHS run (`docs/design/spehs-tab-rust.md`): the complete history
//! (the *truth*) and what the household HDSS recorded (*observed*), in the tables of the
//! Structured Population Event History Register (Clark 2006, 2007). **This is the reference
//! implementation** (Sam's decision, 2026-12-03, `docs/decisions.md`): it began as an exact port
//! of the teaching app's `spehs/output.py` and the table definitions and builder of
//! `spehs/spehr.py`, and now fixes the Python's oddities (below). The SPEHR analyses run in Rust
//! ([`analysis`], the reference); their SQL equivalents (`spehr_sql.py`, DuckDB) are kept equal
//! by test, as Sam's rule requires of every analytical extract (`CLAUDE.md`, SPEHR).
//!
//! | Module | What | Was |
//! |---|---|---|
//! | [`schema`] | The metadata tables (`*_Types`, attributes) and the codes of states, events, influences, memberships and attributes | `spehr.py`: `STATE_TYPES` … `META`, `DATA_COLUMNS` |
//! | [`tables`] | The data tables, the builder that numbers and fills them, ISO dates and timestamps | `spehr.Builder`, `spehr.timestamps` |
//! | [`input`] | A run's [`Record`] and an [`Observed`] HDSS, checked | the simulation object, `hdss.observe`'s dict |
//! | [`truth`] | The complete history | `output.build_truth` |
//! | [`observed`] | What the HDSS recorded, and A_Rounds | `output.build_observed`, `output.rounds_table` |
//! | [`codes`] | The run record's codes (event types, roles, …) | `spehs/population.py` |
//! | [`analysis`] | The SPEHR analyses, the reference (`docs/spec/spehr-analysis.md`) | the SQL, `spehr_sql.py`, kept equal by test |
//!
//! # The General Temporal Data Model (from `spehr.py`)
//!
//! - **States** are things that last (a person, a household, a marriage, a residence);
//!   **events** are instants of change (a birth, a death, a wedding, a move, an observation);
//!   **influences** link an event to a state: it starts it, stops it, or happens during it, and
//!   it changes the state's observation status (start, stop-start, stop, no change).
//! - **Memberships** tie a collection (a household, a marriage) to a member (a person) through a
//!   membership state (a residence, the marriage itself). Only events carry timestamps.
//! - Metadata tables define every kind of state, event, influence, membership and attribute, so
//!   the schema never changes when new kinds are added.
//!
//! # Fixes to the Python
//!
//! Numbered after the `hdss` crate's five (`hdss::households`), whose observation these tables
//! read. Fixes 6 to 11 are the observed database's; the truth database has only the last, 12,
//! and but for it equals the Python's.
//!
//! 6. **"Visit missed the household"** (influence 17) is written only for a miss after the
//!    household's first successful visit: the HDSS cannot know of a household before it finds
//!    it. The Python wrote it for every miss of a household ever found.
//! 7. **No one observed** gives valid tables (the start, the visits, any households found, no
//!    people), not an error as in the Python.
//! 8. **Influence 45** ("Separation, stops, household") is never written by a run: a woman
//!    leaves at a separation only a household her husband shares, and he stays. Its metadata
//!    row is kept ([`truth`], `HH_STOP`, says why).
//! 9. **"Move kind"** in the observed database is what the HDSS knows: a returner it never saw
//!    before is a "first arrival" to it (the truth says "return"). Intended, as in the Python;
//!    documented where [`observed`] sets it.
//! 10. **A period with a single observation** (and no birth, death or departure recorded)
//!     gets a Stop as well as a Start at that visit, so every Start is followed by a Stop and
//!     the period is the instant the HDSS's period is; likewise a residence observed once. The
//!     SQL's observed intervals are unchanged (an instant adds no time), but no person's or
//!     residence's observation is left open. The Python wrote only the Start.
//! 11. **A household's observation** starts at the first visit that found it (Start) and stops
//!     at the last (Stop), with Stop-Start between, as a person's does. The Python wrote a
//!     Stop-Start at every visit, so a household's observation began with a stop and was never
//!     closed: found by the metadata checks ([`check`]). The SQL's observed intervals are the
//!     same (the first visit to the last).
//! 12. **Earlier marriages** (Sam, 2026-12-07; the audit of 1.0.4, F1). The complete history
//!     holds every marriage of every person in the record, also one that ended before the
//!     record began: a union state with its partners who are in the record, its wedding and
//!     the separation or the spouse's death that ended it, at their true dates before the
//!     record, recorded at its start ([`truth`], "Earlier marriages"). The Python wrote only
//!     the unions current at the start or begun in the record, so a person widowed or
//!     separated before it counted as never married, "formerly married" began at zero, and
//!     the singulate mean age at marriage rose by four years in fifteen. The observed database
//!     is unchanged: an HDSS cannot know of a marriage that ended before it first saw either
//!     spouse. The engine's record carries the marriages its unions lack (`Record::e_person`:
//!     the other partner died before the run). The partners and networks extracts leave out a
//!     union that stopped before the record began (spec 4.12), so they are still of the record.
//!
//! 13. (2026-12-23) A person living at the start of the record whose mother had died before it
//!     has her death in the truth database ([`truth`], "Mothers who died before the record"), so
//!     that the extract of the mothers (spec 4.16) counts her as dead and not as unknown.
//!
//! # Roles, counterparts and context (`docs/design/spehr-metadata.md`)
//!
//! - Each role has its own influence type: the mother (70) and the father (71) at a birth, the
//!   wife (72, 74) and the husband (73, 75) at a wedding and a separation, the mother (76) and
//!   the father (77) at a conception. The shared types 8, 32, 41 and 55 are retired.
//! - A birth is linked to the union it was conceived in by "Birth, conceived in, union" (78),
//!   and by "Birth, happens in, union" (18) only while that union is current. A union that ended
//!   before the record but in which a child born in it was conceived is a state, with its
//!   partners who are in the record as members: a marriage as every earlier marriage is (fix
//!   12), an affair recorded at that birth, with no start or stop.
//! - Both builders end by checking the tables against the metadata ([`check::checked`]).
//! - In the truth database, the births of people born before the record carry their parents'
//!   influences (70, 71) where the run knows the parents and they are in the record, as in the
//!   observed database (found by the graph review, `docs/reviews/2026-12-03_spehr-graph.md`).
//!
//! Also, as in the `hdss` crate, the observations are searched by (person, time) exactly, not
//! by the Python's double keys `person · BIG + t` (where a marriage is recorded at a spouse's
//! first observation).
//!
//! # How it is built
//!
//! The builders make rows table by table in the order of the Python they were ported from
//! (each vectorised step of the Python is a loop here, in its array order), with its sorts' and
//! set operations' orders and tie rules (`np.unique`, `np.union1d`, `np.lexsort`, `np.isin`)
//! and numpy's order of doubles; negative indices count from the end, as in numpy. Timestamps
//! are numpy's: the start date's seconds plus `t · 365.25 · 86400` rounded half to even. The
//! households, moves, residences and periods in the area come from the `hdss` crate. Where an
//! input is inconsistent (an index out of range), the builders return an error; they never
//! panic.
//!
//! Times are in years since the record's start; indices 0-based, -1 for none.

#![forbid(unsafe_code)]
// The browser build (Pyodide 0.27.7) uses Rust nightly-2025-02-01, before `if let … && …`
// was stable; the gate enables it there (docs/design/app-rust.md).
#![cfg_attr(target_os = "emscripten", feature(let_chains))]

pub mod analysis;
pub mod check;
pub mod codes;
pub mod input;
pub mod observed;
pub mod schema;
pub mod tables;
pub mod truth;
pub mod twin;

pub use input::{Observed, Record};
pub use observed::{Rounds, RoundsTable, build_observed, rounds_table};
pub use tables::{Builder, NAT, Tables, Text, parse_date, timestamp, timestamps};
pub use truth::{StateIds, build_truth};
pub use twin::{TwinObserved, TwinRecord, build_twin_observed, build_twin_truth};
