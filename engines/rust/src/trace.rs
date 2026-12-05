//! Diagnostics: the monthly trace (`trace.csv`, contract 10.3) and the draw log of a month
//! (`draws-T.csv`, 10.4).

use std::path::Path;

use crate::csv;
use crate::error::Error;

/// The step a draw belongs to: the `step` column of `draws-T.csv` (10.4).
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum Step {
    /// `founder.dob`.
    FounderDob,
    /// `founder.sexdrive`.
    FounderSexDrive,
    /// `marriage.cellkey`.
    MarriageCellKey,
    /// `marriage.mankey`.
    MarriageManKey,
    /// `marriage.womankey`.
    MarriageWomanKey,
    /// `marriage.test`.
    MarriageTest,
    /// `affair.eligible`.
    AffairEligible,
    /// `affair.cellkey`.
    AffairCellKey,
    /// `affair.mankey`.
    AffairManKey,
    /// `affair.womankey`.
    AffairWomanKey,
    /// `affair.test`.
    AffairTest,
    /// `separation`.
    Separation,
    /// `death`.
    Death,
    /// `coitus`.
    Coitus,
    /// `conception1.test`.
    Conception1Test,
    /// `conception1.outcome`.
    Conception1Outcome,
    /// `conceptionN.test`.
    ConceptionNTest,
    /// `conceptionN.outcome`.
    ConceptionNOutcome,
    /// `conceptionN.father` (v0.2, A6).
    ConceptionNFather,
    /// `recovery`.
    Recovery,
    /// `postpartum`.
    Postpartum,
    /// `birth.sex`.
    BirthSex,
    /// `birth.vertical`.
    BirthVertical,
    /// `birth.sexdrive`.
    BirthSexDrive,
    /// `hiv.fm`.
    HivFm,
    /// `hiv.mf`.
    HivMf,
    /// `hiv.random`.
    HivRandom,
}

impl Step {
    /// The name written in `draws-T.csv`.
    pub fn name(self) -> &'static str {
        match self {
            Step::FounderDob => "founder.dob",
            Step::FounderSexDrive => "founder.sexdrive",
            Step::MarriageCellKey => "marriage.cellkey",
            Step::MarriageManKey => "marriage.mankey",
            Step::MarriageWomanKey => "marriage.womankey",
            Step::MarriageTest => "marriage.test",
            Step::AffairEligible => "affair.eligible",
            Step::AffairCellKey => "affair.cellkey",
            Step::AffairManKey => "affair.mankey",
            Step::AffairWomanKey => "affair.womankey",
            Step::AffairTest => "affair.test",
            Step::Separation => "separation",
            Step::Death => "death",
            Step::Coitus => "coitus",
            Step::Conception1Test => "conception1.test",
            Step::Conception1Outcome => "conception1.outcome",
            Step::ConceptionNTest => "conceptionN.test",
            Step::ConceptionNOutcome => "conceptionN.outcome",
            Step::ConceptionNFather => "conceptionN.father",
            Step::Recovery => "recovery",
            Step::Postpartum => "postpartum",
            Step::BirthSex => "birth.sex",
            Step::BirthVertical => "birth.vertical",
            Step::BirthSexDrive => "birth.sexdrive",
            Step::HivFm => "hiv.fm",
            Step::HivMf => "hiv.mf",
            Step::HivRandom => "hiv.random",
        }
    }
}

/// One call to `next()` in a traced month (10.4).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct DrawRecord {
    /// The step.
    pub step: Step,
    /// The first ID (10.4's table says which).
    pub id1: i64,
    /// The second ID, when the step has one.
    pub id2: Option<i64>,
    /// The `next()` value.
    pub raw: u64,
}

/// One month of `trace.csv` (10.3).
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct TraceRow {
    /// The month.
    pub t: i64,
    /// Draws in 8.2.
    pub draws_marriage: u64,
    /// Draws in 8.3.
    pub draws_affairs: u64,
    /// Draws in the separation step of 8.4.
    pub draws_separation: u64,
    /// Draws in the death step of 8.4.
    pub draws_death: u64,
    /// Draws in 8.5.
    pub draws_fertility: u64,
    /// Draws in 8.6 and 8.7.
    pub draws_hiv: u64,
    /// Marriages formed.
    pub marriages: u64,
    /// Affairs formed.
    pub affairs: u64,
    /// Unions closed by separation.
    pub separations: u64,
    /// Lives given `lngDOD = t`.
    pub deaths: u64,
    /// Events 2 or 3 appended.
    pub conceptions: u64,
    /// Events 1 appended.
    pub miscarriages: u64,
    /// Lives appended.
    pub births: u64,
    /// Rows appended to `tblAHIVInfections`.
    pub hiv_rows: u64,
    /// Random infections.
    pub hiv_random: u64,
    /// Lives with `lngDOD` Null at the end of the month.
    pub alive: u64,
}

const TRACE_HEADER: &str = "t,draws_marriage,draws_affairs,draws_separation,draws_death,\
draws_fertility,draws_hiv,marriages,affairs,separations,deaths,conceptions,miscarriages,births,\
hiv_rows,hiv_random,alive";

/// Writes `trace.csv` (10.3).
pub fn write_trace(path: &Path, rows: &[TraceRow]) -> Result<(), Error> {
    let mut out = Vec::with_capacity(80 * (rows.len() + 1));
    out.extend_from_slice(TRACE_HEADER.as_bytes());
    out.push(b'\n');
    for r in rows {
        let counts = [
            r.draws_marriage,
            r.draws_affairs,
            r.draws_separation,
            r.draws_death,
            r.draws_fertility,
            r.draws_hiv,
            r.marriages,
            r.affairs,
            r.separations,
            r.deaths,
            r.conceptions,
            r.miscarriages,
            r.births,
            r.hiv_rows,
            r.hiv_random,
            r.alive,
        ];
        csv::push_int(&mut out, r.t);
        for c in counts {
            out.push(b',');
            out.extend_from_slice(c.to_string().as_bytes());
        }
        out.push(b'\n');
    }
    csv::write_file(path, &out)
}

/// Writes `draws-T.csv` (10.4): the header alone if `draws` is empty.
pub fn write_draws(path: &Path, draws: &[DrawRecord]) -> Result<(), Error> {
    use std::fmt::Write;
    let mut out = String::with_capacity(48 * (draws.len() + 1));
    out.push_str("seq,step,id1,id2,raw\n");
    for (i, d) in draws.iter().enumerate() {
        let _ = write!(out, "{},{},{},", i + 1, d.step.name(), d.id1);
        if let Some(id2) = d.id2 {
            let _ = write!(out, "{id2}");
        }
        let _ = writeln!(out, ",{:016x}", d.raw);
    }
    csv::write_file(path, out.as_bytes())
}
