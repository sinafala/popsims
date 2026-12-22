//! The codes of a SPEHS run's record (`spehs/population.py`): event types of the log, people's
//! roles in events, statuses, entries, union types and ends, causes of death. The Rust engine's
//! adapter (`apps/teaching/app/popsims/spehs_rust.py`) gives its runs in the same codes.

/// Status at the record's start: living in the area.
pub const RES: i64 = 0;
/// How a person entered the simulation: arrived from outside, born elsewhere.
pub const NEWCOMER: i64 = 2;

/// Sex: female (`P.sex`; male is 1).
pub const FEMALE: i64 = 0;

/// Union type: a marriage.
pub const MARRIAGE: i64 = 0;
/// Union type: an affair.
pub const AFFAIR: i64 = 1;
/// How a union ended: separation (or an affair ended).
pub const SEPARATED: i64 = 0;
/// How a union ended: the woman died.
pub const FEMALE_DIED: i64 = 1;
/// How a union ended: the man died.
pub const MALE_DIED: i64 = 2;

/// Cause of death: other than AIDS.
pub const C_OTHER: i64 = 1;
/// Cause of death: AIDS.
pub const C_AIDS: i64 = 2;

/// Event type of the log: the record's start.
pub const EV_INITIATE: i64 = 1;
/// Event type of the log: a birth.
pub const EV_BIRTH: i64 = 2;
/// Event type of the log: a death.
pub const EV_DEATH: i64 = 3;
/// Event type of the log: a wedding.
pub const EV_WEDDING: i64 = 4;
/// Event type of the log: a separation.
pub const EV_SEPARATION: i64 = 5;
/// Event type of the log: out-migration.
pub const EV_OUT: i64 = 6;
/// Event type of the log: in-migration (a return or a newcomer's arrival).
pub const EV_IN: i64 = 7;
/// Event type of the log: an observation (and an observed period's stop at its last one).
pub const EV_OBS: i64 = 8;
/// Event type of the log: an affair begins.
pub const EV_AFFAIR_START: i64 = 9;
/// Event type of the log: an affair ends.
pub const EV_AFFAIR_END: i64 = 10;
/// Event type of the log: a conception.
pub const EV_CONCEPTION: i64 = 11;
/// Event type of the log: a pregnancy loss.
pub const EV_LOSS: i64 = 12;
/// Event type of the log: an HIV infection.
pub const EV_INFECTION: i64 = 13;
/// Event type of the log: the end (never logged).
pub const EV_END: i64 = 14;

/// Role: the child of a birth.
pub const R_CHILD: i64 = 0;
/// Role: the mother of a birth.
pub const R_MOTHER: i64 = 1;
/// Role: the father of a birth or conception.
pub const R_FATHER: i64 = 2;
/// Role: the person who died.
pub const R_DECEASED: i64 = 3;
/// Role: the woman of a wedding or separation.
pub const R_WIFE: i64 = 4;
/// Role: the man of a wedding or separation.
pub const R_HUSBAND: i64 = 5;
/// Role: the person who left the area.
pub const R_MIGRANT: i64 = 6;
/// Role: a person returning to the area.
pub const R_RETURNER: i64 = 7;
/// Role: a newcomer arriving.
pub const R_NEWCOMER: i64 = 8;
/// Role: the surviving spouse of a death.
pub const R_SPOUSE_SURVIVES: i64 = 9;
/// Role: a child who moves with its mother (wedding, separation).
pub const R_MOVER: i64 = 10;
/// Role: a partner in an affair's start or end.
pub const R_PARTNER: i64 = 11;
/// Role: the surviving affair partner of a death.
pub const R_PARTNER_SURVIVES: i64 = 12;
/// Role: the woman of a conception or pregnancy loss.
pub const R_PREGNANT: i64 = 13;
/// Role: the person infected.
pub const R_INFECTED: i64 = 14;
/// Role: the partner (or mother) who transmitted.
pub const R_SOURCE: i64 = 15;
