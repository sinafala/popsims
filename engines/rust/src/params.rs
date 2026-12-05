//! Parameters (contract section 5): the 15 raw tables of the parameter directory, validated and
//! transformed into the arrays the probability functions use.
//!
//! v0.0 uses the period-0 parameters for every month (5.1): the `p0` column of the mortality
//! tables, the `…P0` age-age tables, and the `tblFertility` row with `period = 0`.
//!
//! v0.2 adds a sixteenth table, `tblDemography.csv` (`engines/CONTRACT-v0.2.md` section 2),
//! read when it is in the directory and needed only by the flags that use it. A model reads
//! the parameters through [`Params::for_model`], which applies its flags' substitutions
//! (`SDExponent`, `LittleM`).
//!
//! **Ranges.** Beyond the checks of 5.9, every value must be in its range (see
//! [`Params::validate`]): probabilities from 0 to 1, odds, odds ratios and exponents 0 or more,
//! durations, doubling times, slopes and standard deviations greater than 0, `tblVL.months` at
//! most [`MAX_VL_MONTHS`], and cell ages on the pools' grid. The transformed arrays must be
//! probabilities too. A value out of range is refused with a message that names the table and
//! the field, rather than giving a run in which a mechanism silently never fires.

use std::path::Path;

use crate::csv::{CsvFile, Parsed, Row};
use crate::error::Error;
use crate::model::{Flag, Model};
use crate::prob::{self, LN2, ONE_TWELFTH};

/// Number of five-year age groups in the age-age tables (10–14, …, 110–114, 115).
pub const AGE_GROUPS: usize = 22;

/// An age-age table, indexed `[female group][male group]` (contract 5.6).
pub type AgeAge = [[f64; AGE_GROUPS]; AGE_GROUPS];

/// Number of age groups in the mortality tables (0, 1, 5, 10, …, 115).
pub const MX_GROUPS: usize = 25;

/// Number of rows of `tblSxDurationCoefficients` (durations 0, 1, 5, 10, …, 45 years).
pub const SX_DURATIONS: usize = 11;

/// Rows of `tblNxPairs.csv` (5.8).
pub const NX_CELLS: usize = 331;

/// Rows of `tblAxPairs.csv` (5.8).
pub const AX_CELLS: usize = 98;

/// The largest `tblVL.months` accepted: 12,000 months (1,000 years). No one lives that long,
/// and durations beyond a curve use its last point (5.4), so a longer curve would change
/// nothing; the bound keeps a typing slip from allocating without limit.
pub const MAX_VL_MONTHS: i64 = 12_000;

/// The cells' ages (5.8) are the lower bounds of the pools' age groups: 120, 180, … months, up
/// to 720 for marriage and 780 for affairs.
const CELL_AGE_LOW: i64 = 120;
const CELL_AGE_STEP: i64 = 60;
const NX_AGE_HIGH: i64 = 720;
const AX_AGE_HIGH: i64 = 780;
/// The oldest cell age of `tblNxPairsExtended.csv` (v0.3, M1): 75–79.
const NX_EXT_AGE_HIGH: i64 = 900;
/// The largest odds multiplier of `tblNuptiality.csv`.
const ODDS_MULTIPLIER_MAX: f64 = 10.0;

/// The tables of `Mx[sex]` (5.5), `Nx[w]` and `Sx[k]` (5.6), without `.csv`.
const MX_TABLES: [&str; 2] = ["tblFemaleMxCoefficients", "tblMalelMxCoefficients"];
const NX_TABLES: [&str; 3] = [
    "tblNxMaleUnmarriedCoefficientsP0",
    "tblNxMaleMarriedCoefficientsP0",
    "tblNxMaleTwoPlusWivesCoefficientsP0",
];
const SX_TABLES: [&str; 3] = [
    "tblSxNoKidsCoefficientsP0",
    "tblSxOneTwoKidsCoefficientsP0",
    "tblSxThreePlusKidsCoefficientsP0",
];

/// The range a parameter's value must be in. Every bound also requires a finite value.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Bound {
    /// Any finite number.
    Finite,
    /// 0 or more: odds, odds ratios, exponents.
    NonNegative,
    /// Greater than 0: durations, doubling times, slopes, standard deviations.
    Positive,
    /// From 0 to 1: probabilities.
    Probability,
}

impl Bound {
    fn holds(self, x: f64) -> bool {
        x.is_finite()
            && match self {
                Bound::Finite => true,
                Bound::NonNegative => x >= 0.0,
                Bound::Positive => x > 0.0,
                Bound::Probability => (0.0..=1.0).contains(&x),
            }
    }

    fn text(self) -> &'static str {
        match self {
            Bound::Finite => "a finite number",
            Bound::NonNegative => "0 or more",
            Bound::Positive => "greater than 0",
            Bound::Probability => "from 0 to 1",
        }
    }

    /// `Ok`, or "`name` must be …; it is x".
    fn check(self, name: impl FnOnce() -> String, x: f64) -> Result<(), String> {
        if self.holds(x) {
            Ok(())
        } else {
            Err(format!("{} must be {}; it is {x}", name(), self.text()))
        }
    }
}

/// The table a scalar of 5.2 is read from.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Source {
    Hiv,
    Fertility,
}

/// A scalar of 5.2: its field in [`Params`], its column, and its range.
struct Scalar {
    field: &'static str,
    source: Source,
    column: &'static str,
    bound: Bound,
    get: fn(&Params) -> f64,
}

/// The scalars read from `tblHIV` and `tblFertility`, with their ranges (`SDExponent` is not
/// read, 5.2).
const SCALARS: [Scalar; 31] = {
    use Bound::{Finite, NonNegative, Positive, Probability};
    use Source::{Fertility, Hiv};
    macro_rules! scalar {
        ($field:ident, $source:expr, $column:literal, $bound:expr) => {
            Scalar {
                field: stringify!($field),
                source: $source,
                column: $column,
                bound: $bound,
                get: |p| p.$field,
            }
        };
    }
    [
        scalar!(hk, Hiv, "k", NonNegative),
        scalar!(hf, Hiv, "f", NonNegative),
        scalar!(hm, Hiv, "m", NonNegative),
        scalar!(hn, Hiv, "n", NonNegative),
        scalar!(tm, Hiv, "tm", Probability),
        scalar!(tf, Hiv, "tf", Probability),
        scalar!(vt, Hiv, "vt", NonNegative),
        scalar!(vt_base, Hiv, "vtBase", Probability),
        scalar!(hnup, Hiv, "nup", NonNegative),
        scalar!(hsep, Hiv, "sep", NonNegative),
        scalar!(random_incidence, Hiv, "RandomIncidence", Probability),
        scalar!(k, Fertility, "k", NonNegative),
        scalar!(e, Fertility, "e", Probability),
        scalar!(b, Fertility, "b", Probability),
        scalar!(sr, Fertility, "sr", Positive),
        scalar!(st0, Fertility, "st0", NonNegative),
        scalar!(ssr, Fertility, "ssr", Positive),
        scalar!(sst0, Fertility, "sst0", NonNegative),
        scalar!(prop_male, Fertility, "PropMale", Probability),
        scalar!(little_m, Fertility, "LittleM", NonNegative),
        scalar!(age_assoc_m, Fertility, "AgeAssocM", Finite),
        scalar!(age_assoc_b, Fertility, "AgeAssocB", Finite),
        scalar!(age_assoc_s, Fertility, "AgeAssocS", Positive),
        scalar!(sd_assoc_m, Fertility, "SDAssocM", Finite),
        scalar!(sd_assoc_b, Fertility, "SDAssocB", Finite),
        scalar!(sd_assoc_s, Fertility, "SDAssocS", Positive),
        scalar!(age_exponent, Fertility, "AgeExponent", NonNegative),
        scalar!(sd_coitus_slope, Fertility, "SDCoitusSlope", Probability),
        scalar!(end_affairs_rate, Fertility, "EndAffairsRate", Probability),
        scalar!(
            eligible_sd_exponent,
            Fertility,
            "EligibleSDExponent",
            NonNegative
        ),
        scalar!(eligible_sd_max, Fertility, "EligibleSDMax", Probability),
    ]
};

/// `tblDemography.csv` (`engines/CONTRACT-v0.2.md` section 2): the v0.2 demographic
/// parameters. Ages are in months.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Demography {
    /// `FecundStartMonths`: fecundability is 0 up to this age (B2).
    pub fecund_start: i64,
    /// `FecundFullMonths`: fecundability is full from this age (B2).
    pub fecund_full: i64,
    /// `DebutStartMonths`: affair eligibility is 0 up to this age (B3).
    pub debut_start: i64,
    /// `DebutFullMonths`: affair eligibility is full from this age (B3).
    pub debut_full: i64,
    /// `LittleM`: Coale–Trussell `m` for 7.10 (B4).
    pub little_m: f64,
}

/// The lowest and highest ages (months) of the ramps' knots.
const RAMP_LOW: i64 = 120;
const RAMP_HIGH: i64 = 600;
/// The largest `tblDemography.LittleM`.
const LITTLE_M_MAX: f64 = 3.0;

impl Demography {
    /// `Ok`, or the first value out of range, by field.
    fn check(&self) -> Result<(), String> {
        for (start_name, start, full_name, full) in [
            (
                "FecundStartMonths",
                self.fecund_start,
                "FecundFullMonths",
                self.fecund_full,
            ),
            (
                "DebutStartMonths",
                self.debut_start,
                "DebutFullMonths",
                self.debut_full,
            ),
        ] {
            if !(RAMP_LOW <= start && start < full && full <= RAMP_HIGH) {
                return Err(format!(
                    "`{start_name}` and `{full_name}` (tblDemography) must satisfy                      {RAMP_LOW} <= {start_name} < {full_name} <= {RAMP_HIGH}; they are                      {start} and {full}"
                ));
            }
        }
        if !(self.little_m.is_finite() && (0.0..=LITTLE_M_MAX).contains(&self.little_m)) {
            return Err(format!(
                "`LittleM` (tblDemography) must be from 0 to {LITTLE_M_MAX}; it is {}",
                self.little_m
            ));
        }
        Ok(())
    }
}

/// `tblNuptiality.csv` (v0.3, M2): multipliers of the annual odds of marriage (5.6), by the
/// woman's age group (10–14, 15–19, 20–24, 25–29, 30 and over) and the man's (10–14, 15–19;
/// 1 for older men). A cell takes the product of its woman's and its man's multipliers.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Nuptiality {
    /// `OddsWomen10` … `OddsWomen30`: the woman's age groups 10–14, 15–19, 20–24, 25–29, 30+.
    pub odds_women: [f64; 5],
    /// `OddsMen10`, `OddsMen15`: the man's age groups 10–14 and 15–19.
    pub odds_men: [f64; 2],
}

/// The columns of `tblNuptiality.csv`, in the order of `odds_women` then `odds_men`.
const NUPTIALITY_COLUMNS: [&str; 7] = [
    "OddsWomen10",
    "OddsWomen15",
    "OddsWomen20",
    "OddsWomen25",
    "OddsWomen30",
    "OddsMen10",
    "OddsMen15",
];

impl Nuptiality {
    fn values(&self) -> [(&'static str, f64); 7] {
        let v = [
            self.odds_women[0],
            self.odds_women[1],
            self.odds_women[2],
            self.odds_women[3],
            self.odds_women[4],
            self.odds_men[0],
            self.odds_men[1],
        ];
        std::array::from_fn(|i| (NUPTIALITY_COLUMNS[i], v[i]))
    }

    fn check(&self) -> Result<(), String> {
        for (name, x) in self.values() {
            if !(x.is_finite() && (0.0..=ODDS_MULTIPLIER_MAX).contains(&x)) {
                return Err(format!(
                    "`{name}` (tblNuptiality) must be from 0 to {ODDS_MULTIPLIER_MAX}; it is {x}"
                ));
            }
        }
        Ok(())
    }

    /// The multiplier of the cell with female age group `r` and male age group `j` (0 is
    /// 10–14, 1 is 15–19, …).
    pub fn of(&self, r: usize, j: usize) -> f64 {
        let f = self.odds_women[r.min(4)];
        let m = if j < 2 { self.odds_men[j] } else { 1.0 };
        f * m
    }
}

/// `tblAffairs.csv` (v0.3, N1–N4): the affairs module's parameters. Ages are in years.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Affairs {
    /// `CasualShare`: the share of new affairs that are casual (N1).
    pub casual_share: f64,
    /// `CasualEnd`: a casual affair's monthly probability of ending (N1).
    pub casual_end: f64,
    /// `RegularEnd`: a regular affair's monthly probability of ending (N1).
    pub regular_end: f64,
    /// `MarriedWomen`: the eligibility multiplier for married women (N2).
    pub married_women: f64,
    /// `MarriedMen`: the eligibility multiplier for married men (N2).
    pub married_men: f64,
    /// `PeakWomen`: the age (years) up to which women's age curve is 1 (N3).
    pub peak_women: f64,
    /// `PeakMen`: the same for men (N3).
    pub peak_men: f64,
    /// `DeclineWomen`: years for women's curve to fall by a factor e after the peak (N3).
    pub decline_women: f64,
    /// `DeclineMen`: the same for men (N3).
    pub decline_men: f64,
    /// `GapMean`: the affair age ridge's offset, years, the man older (N4; 7.3's `b`, slope 1).
    pub gap_mean: f64,
    /// `GapSpread`: the ridge's `s` (7.3). The spread of the age gap itself is about `s·√2`.
    pub gap_spread: f64,
    /// `LevelWomen`: women's eligibility multiplier (N5).
    pub level_women: f64,
    /// `LevelMen`: men's eligibility multiplier (N5).
    pub level_men: f64,
    /// `ExponentWomen`: women's sex-drive exponent, in place of `EligibleSDExponent` (N5).
    pub exponent_women: f64,
    /// `ExponentMen`: men's sex-drive exponent (N5).
    pub exponent_men: f64,
}

/// The columns of `tblAffairs.csv`.
const AFFAIRS_COLUMNS: [&str; 15] = [
    "CasualShare",
    "CasualEnd",
    "RegularEnd",
    "MarriedWomen",
    "MarriedMen",
    "PeakWomen",
    "PeakMen",
    "DeclineWomen",
    "DeclineMen",
    "GapMean",
    "GapSpread",
    "LevelWomen",
    "LevelMen",
    "ExponentWomen",
    "ExponentMen",
];

impl Affairs {
    fn values(&self) -> [f64; 15] {
        [
            self.casual_share,
            self.casual_end,
            self.regular_end,
            self.married_women,
            self.married_men,
            self.peak_women,
            self.peak_men,
            self.decline_women,
            self.decline_men,
            self.gap_mean,
            self.gap_spread,
            self.level_women,
            self.level_men,
            self.exponent_women,
            self.exponent_men,
        ]
    }

    fn check(&self) -> Result<(), String> {
        for (i, (name, x)) in AFFAIRS_COLUMNS.iter().zip(self.values()).enumerate() {
            let (lo, hi, open_lo) = match i {
                0..=2 => (0.0, 1.0, false),
                3 | 4 => (0.0, 10.0, false),
                5 | 6 => (10.0, 80.0, false),
                7 | 8 => (0.0, 200.0, true),
                9 => (-20.0, 30.0, false),
                10 => (0.0, 30.0, true),
                11 | 12 => (0.0, 20.0, false),
                _ => (0.0, 10.0, false),
            };
            let ok = x.is_finite() && x <= hi && if open_lo { x > lo } else { x >= lo };
            if !ok {
                let low = if open_lo { "greater than" } else { "from" };
                return Err(format!(
                    "`{name}` (tblAffairs) must be {low} {lo} and at most {hi}; it is {x}"
                ));
            }
        }
        if self.casual_end <= 0.0 && self.regular_end <= 0.0 {
            return Err("`CasualEnd` and `RegularEnd` (tblAffairs) cannot both be 0".into());
        }
        Ok(())
    }

    /// N5: the eligibility for sex drive `sd` (1 to 5), sex `male`: `EligibleSDMax` times
    /// the sex's level, times `((sd − 1)/4)^exponent` (7.6 with the sex's exponent).
    pub fn eligibility(&self, eligible_max: f64, sd: i64, male: bool) -> f64 {
        let (level, exponent) = if male {
            (self.level_men, self.exponent_men)
        } else {
            (self.level_women, self.exponent_women)
        };
        (eligible_max * level) * ((sd - 1) as f64 / 4.0).powf(exponent)
    }

    /// N3: the age curve at age `a` months for `sex`: 1 up to the peak, then
    /// `exp(-(years - peak) / decline)`.
    pub fn age_curve(&self, a: i64, male: bool) -> f64 {
        let (peak, decline) = if male {
            (self.peak_men, self.decline_men)
        } else {
            (self.peak_women, self.decline_women)
        };
        let years = a as f64 / 12.0;
        if years <= peak {
            1.0
        } else {
            (-(years - peak) / decline).exp()
        }
    }
}

/// One marriage cell of `tblNxPairs` (5.8): which pools the month's marriage step pairs.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct NxCell {
    /// `ID`.
    pub id: i64,
    /// `Wives`: the men's wives category, 0, 1 or 2.
    pub wives: usize,
    /// `MaleAge`: the lower bound of the men's age group, in months.
    pub male_age: i64,
    /// `FemaleAge`: the lower bound of the women's age group, in months.
    pub female_age: i64,
}

/// One affair cell of `tblAxPairs` (5.8).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct AxCell {
    /// `ID`.
    pub id: i64,
    /// `MaleAge`, in months.
    pub male_age: i64,
    /// `FemaleAge`, in months.
    pub female_age: i64,
}

/// All parameters of a run, after the transforms of section 5.
///
/// The scalar names follow the contract's table in 5.2, in snake case. The fields are public,
/// so a caller can change a loaded value (as a teaching app would); [`Simulation`] checks the
/// result with [`Params::validate`] before it runs.
///
/// [`Simulation`]: crate::Simulation
#[derive(Clone, Debug, PartialEq)]
pub struct Params {
    /// `Hk` (`tblHIV.k`): HIV effect on miscarriage (7.11).
    pub hk: f64,
    /// `Hf` (`tblHIV.f`): HIV effect on fecundability (7.10).
    pub hf: f64,
    /// `Hm` (`tblHIV.m`): HIV effect on mortality (7.1).
    pub hm: f64,
    /// `Hn` (`tblHIV.n`): HIV effect on coital frequency (7.9).
    pub hn: f64,
    /// `Tm` (`tblHIV.tm`): per-act transmission probability from an infected man. Used from
    /// v0.1 (F16, `CONTRACT-v0.1.md`); never in v0.0 (section 15).
    pub tm: f64,
    /// `Tf` (`tblHIV.tf`): per-act transmission probability from an infected woman; in v0.0
    /// used in both directions (7.13).
    pub tf: f64,
    /// `VT` (`tblHIV.vt`): vertical transmission exponent (7.14).
    pub vt: f64,
    /// `VTBase` (`tblHIV.vtBase`): base vertical transmission probability (7.14).
    pub vt_base: f64,
    /// `Hnup` (`tblHIV.nup`): HIV effect on union formation (7.2, 7.5).
    pub hnup: f64,
    /// `Hsep` (`tblHIV.sep`): HIV effect on separation (7.8).
    pub hsep: f64,
    /// `RandomIncidence` (`tblHIV.RandomIncidence`): monthly random infection probability (8.7).
    pub random_incidence: f64,
    /// `K` (`tblFertility.k`): miscarriage odds at conception (7.11).
    pub k: f64,
    /// `E` (`tblFertility.e`) (7.10).
    pub e: f64,
    /// `B` (`tblFertility.b`) (7.13).
    pub b: f64,
    /// `SR` (`tblFertility.sr`): logistic slope after a birth (7.12).
    pub sr: f64,
    /// `ST0` (`tblFertility.st0`): logistic midpoint after a birth (7.12).
    pub st0: f64,
    /// `SSR` (`tblFertility.ssr`): logistic slope after a miscarriage (7.12).
    pub ssr: f64,
    /// `SST0` (`tblFertility.sst0`): logistic midpoint after a miscarriage (7.12).
    pub sst0: f64,
    /// `PropMale` (`tblFertility.PropMale`): probability a newborn is male (8.5.7).
    pub prop_male: f64,
    /// `LittleM`: Coale–Trussell `m` (7.10). `tblFertility.LittleM`, or
    /// `tblDemography.LittleM` in [`Params::for_model`] with B4.
    pub little_m: f64,
    /// `AgeAssocM` (7.4).
    pub age_assoc_m: f64,
    /// `AgeAssocB` (7.4).
    pub age_assoc_b: f64,
    /// `AgeAssocS` (7.4).
    pub age_assoc_s: f64,
    /// `SDAssocM` (7.4).
    pub sd_assoc_m: f64,
    /// `SDAssocB` (7.4).
    pub sd_assoc_b: f64,
    /// `SDAssocS` (7.4).
    pub sd_assoc_s: f64,
    /// `AgeExponent` (7.4).
    pub age_exponent: f64,
    /// `SDExponent` as 7.4 uses it: 0 as loaded, because Access never loads it (5.2);
    /// [`Params::for_model`] sets it to `sd_exponent_table` with A5.
    pub sd_exponent: f64,
    /// `tblFertility.SDExponent`, the table's value (0.5), used from v0.2 (A5).
    pub sd_exponent_table: f64,
    /// `SDCoitusSlope` (7.9).
    pub sd_coitus_slope: f64,
    /// `EndAffairsRate` (7.8).
    pub end_affairs_rate: f64,
    /// `EligibleSDExponent` (7.6).
    pub eligible_sd_exponent: f64,
    /// `EligibleSDMax` (7.6).
    pub eligible_sd_max: f64,
    /// `VA`: the adult viral-load curve, indices 0 to `NA` (5.4).
    pub va: Vec<f64>,
    /// `VC`: the child viral-load curve, indices 0 to `NC` (5.4).
    pub vc: Vec<f64>,
    /// `Mx[sex][group]`: monthly mortality by sex (0 female, 1 male) and age group (5.5).
    pub mx: [[f64; MX_GROUPS]; 2],
    /// `Nx[wives]`: monthly marriage probabilities for men with 0, 1, or 2+ wives (5.6).
    pub nx: [AgeAge; 3],
    /// The annual odds behind `nx` (`c0 · raw`, and `c0` in cell (0, 0); 5.6), from which
    /// [`Params::for_model`] recomputes `nx` with M2's multipliers.
    pub nx_odds: [AgeAge; 3],
    /// `Sx[kids]`: monthly separation probabilities for 0, 1–2, or 3+ kids (5.6).
    pub sx: [AgeAge; 3],
    /// `Coitus`: daily coital probability, raw (5.6).
    pub coitus: AgeAge,
    /// `SxDur[row][kids group]`: separation duration odds ratios, raw (5.7).
    pub sx_dur: [[f64; 3]; SX_DURATIONS],
    /// `tblNxPairs`, in ascending ID (5.8).
    pub nx_cells: Vec<NxCell>,
    /// `tblAxPairs`, in ascending ID (5.8).
    pub ax_cells: Vec<AxCell>,
    /// `tblDemography.csv`, if the directory has it (v0.2).
    pub demography: Option<Demography>,
    /// `tblNxPairsExtended.csv`, if the directory has it (v0.3, M1): the marriage cells to age
    /// 79, in ascending ID.
    pub nx_cells_extended: Option<Vec<NxCell>>,
    /// `tblNuptiality.csv`, if the directory has it (v0.3, M2).
    pub nuptiality: Option<Nuptiality>,
    /// `tblAffairs.csv`, if the directory has it (v0.3, N1–N4).
    pub affairs: Option<Affairs>,
    /// Migration rates for the add-on's H2 (`--migration FILE`; `engines/CONTRACT-households.md`
    /// section 2). Never in the parameter directory.
    pub migration: Option<crate::addon::Migration>,
}

impl Params {
    /// Reads and validates the 15 parameter tables in `dir` (5.9) and applies the transforms of
    /// section 5. Every value must be in its range ([`Params::validate`]); the error names the
    /// file, the line and the column of the first that is not.
    pub fn load(dir: &Path) -> Result<Params, Error> {
        let hiv = CsvFile::read(&dir.join("tblHIV.csv"))?;
        let hiv = hiv.parse()?;
        if hiv.rows.len() != 1 {
            return Err(hiv.error(
                None,
                format!("must have exactly one row; it has {}", hiv.rows.len()),
            ));
        }
        let h = |name: &str| hiv.real(&hiv.rows[0], hiv.column(name)?);

        let fert = CsvFile::read(&dir.join("tblFertility.csv"))?;
        let fert = fert.parse()?;
        let period = fert.column("period")?;
        let mut period0 = Vec::new();
        for row in &fert.rows {
            if fert.int(row, period)? == 0 {
                period0.push(row);
            }
        }
        if period0.len() != 1 {
            return Err(fert.error(
                None,
                format!(
                    "must have exactly one row with period = 0; it has {}",
                    period0.len()
                ),
            ));
        }
        let fr = period0[0];
        let f = |name: &str| fert.real(fr, fert.column(name)?);

        let (va, vc) = load_viral_load(&dir.join("tblVL.csv"))?;
        let table = |name: &str| dir.join(format!("{name}.csv"));
        let nx_raw = [
            load_age_age(&table(NX_TABLES[0]), Bound::NonNegative)?,
            load_age_age(&table(NX_TABLES[1]), Bound::NonNegative)?,
            load_age_age(&table(NX_TABLES[2]), Bound::NonNegative)?,
        ];

        let params = Params {
            hk: h("k")?,
            hf: h("f")?,
            hm: h("m")?,
            hn: h("n")?,
            tm: h("tm")?,
            tf: h("tf")?,
            vt: h("vt")?,
            vt_base: h("vtBase")?,
            hnup: h("nup")?,
            hsep: h("sep")?,
            random_incidence: h("RandomIncidence")?,
            k: f("k")?,
            e: f("e")?,
            b: f("b")?,
            sr: f("sr")?,
            st0: f("st0")?,
            ssr: f("ssr")?,
            sst0: f("sst0")?,
            prop_male: f("PropMale")?,
            little_m: f("LittleM")?,
            age_assoc_m: f("AgeAssocM")?,
            age_assoc_b: f("AgeAssocB")?,
            age_assoc_s: f("AgeAssocS")?,
            sd_assoc_m: f("SDAssocM")?,
            sd_assoc_b: f("SDAssocB")?,
            sd_assoc_s: f("SDAssocS")?,
            age_exponent: f("AgeExponent")?,
            sd_exponent: 0.0,
            sd_exponent_table: f("SDExponent")?,
            sd_coitus_slope: f("SDCoitusSlope")?,
            end_affairs_rate: f("EndAffairsRate")?,
            eligible_sd_exponent: f("EligibleSDExponent")?,
            eligible_sd_max: f("EligibleSDMax")?,
            va,
            vc,
            mx: [
                load_mortality(&table(MX_TABLES[0]))?,
                load_mortality(&table(MX_TABLES[1]))?,
            ],
            nx: [
                age_age_monthly(&nx_raw[0]),
                age_age_monthly(&nx_raw[1]),
                age_age_monthly(&nx_raw[2]),
            ],
            nx_odds: [
                age_age_odds(&nx_raw[0]),
                age_age_odds(&nx_raw[1]),
                age_age_odds(&nx_raw[2]),
            ],
            sx: [
                age_age_monthly(&load_age_age(&table(SX_TABLES[0]), Bound::NonNegative)?),
                age_age_monthly(&load_age_age(&table(SX_TABLES[1]), Bound::NonNegative)?),
                age_age_monthly(&load_age_age(&table(SX_TABLES[2]), Bound::NonNegative)?),
            ],
            coitus: load_age_age(&table("tblCoitusCoefficients"), Bound::Probability)?,
            sx_dur: load_sx_duration(&table("tblSxDurationCoefficients"))?,
            nx_cells: load_nx_cells(&table("tblNxPairs"), Some(NX_CELLS), NX_AGE_HIGH)?,
            ax_cells: load_ax_cells(&table("tblAxPairs"))?,
            demography: load_demography(&table("tblDemography"))?,
            nx_cells_extended: {
                let path = table("tblNxPairsExtended");
                if path.exists() {
                    Some(load_nx_cells(&path, None, NX_EXT_AGE_HIGH)?)
                } else {
                    None
                }
            },
            nuptiality: load_nuptiality(&table("tblNuptiality"))?,
            affairs: load_affairs(&table("tblAffairs"))?,
            migration: None,
        };

        // The scalars' ranges, reported against the row each was read from.
        for s in &SCALARS {
            let (t, row) = match s.source {
                Source::Hiv => (&hiv, &hiv.rows[0]),
                Source::Fertility => (&fert, fr),
            };
            s.bound
                .check(|| format!("`{}`", s.column), (s.get)(&params))
                .map_err(|m| t.error(Some(row.line), m))?;
        }
        Bound::NonNegative
            .check(|| "`SDExponent`".into(), params.sd_exponent_table)
            .map_err(|m| fert.error(Some(fr.line), m))?;
        // The transformed values, which can leave their range although every raw value is in
        // its own (an odds ratio so large that a probability rounds to 1, say).
        params.validate().map_err(|e| match e {
            Error::Params(m) => Error::input(dir, None, m),
            e => e,
        })?;
        Ok(params)
    }

    /// Checks that every value is in its range and every table has its shape (5.2–5.8), as
    /// [`Params::load`] leaves them. [`Simulation`](crate::Simulation) calls this, so a value
    /// built or changed in memory is checked as one read from a file is:
    ///
    /// - the scalars of 5.2: probabilities from 0 to 1; odds and exponents 0 or more; the
    ///   recovery slopes and the association functions' standard deviations greater than 0
    ///   (`SDExponent`, which Access never loads, 0 or more);
    /// - the viral-load curves: 1 to [`MAX_VL_MONTHS`] + 1 points, each from 0 to 1;
    /// - `Mx`, `Nx`, `Sx` and `Coitus`: probabilities; `SxDur`: odds ratios, 0 or more;
    /// - the cells: ascending, unique IDs; `Wives` 0, 1 or 2; ages on the pools' grid;
    /// - the functions that combine tables over a finite domain: every monthly separation
    ///   probability of a marriage (7.7, from `SxDur` and `Sx`) and every affair base (7.4, for
    ///   each affair cell and pair of sex drives 1 to 5) must be from 0 to 1.
    ///
    /// The other probability functions of section 7 stay from 0 to 1 whenever these hold.
    pub fn validate(&self) -> Result<(), Error> {
        self.check().map_err(Error::Params)
    }

    /// The parameters as `model` reads them: with A5 (`f2_sd_exponent_read`), `sd_exponent`
    /// is `sd_exponent_table`; with B4 (`fecundability_age_gwembe`), `little_m` is
    /// `tblDemography.LittleM`. Every other value is unchanged.
    ///
    /// Fails if a flag on in `model` needs `tblDemography.csv` and it was not loaded.
    pub fn for_model(&self, model: &Model) -> Result<Params, Error> {
        for (table, loaded, folder) in [
            ("tblDemography.csv", self.demography.is_some(), "v0.2"),
            (
                "tblNxPairsExtended.csv",
                self.nx_cells_extended.is_some(),
                "v0.3",
            ),
            ("tblNuptiality.csv", self.nuptiality.is_some(), "v0.3"),
            ("tblAffairs.csv", self.affairs.is_some(), "v0.3"),
        ] {
            let needs = model.flags_reading(table);
            if !needs.is_empty() && !loaded {
                let names: Vec<&str> = needs.iter().map(|f| f.name()).collect();
                return Err(Error::Params(format!(
                    "model {} needs {table} in the parameter directory (for {}); \
                     engines/data/{folder}/params has it",
                    model.name(),
                    names.join(", ")
                )));
            }
        }
        if model.has(Flag::Migration) && self.migration.is_none() {
            return Err(Error::Params(
                "the migration feature needs migration rates (--migration FILE)".into(),
            ));
        }
        let mut p = self.clone();
        if model.has(Flag::MarriageCellsTo80)
            && let Some(cells) = &p.nx_cells_extended
        {
            p.nx_cells = cells.clone();
        }
        if model.has(Flag::MarriageOddsByAge)
            && let Some(n) = p.nuptiality
        {
            for w in 0..3 {
                for r in 0..AGE_GROUPS {
                    for j in 0..AGE_GROUPS {
                        p.nx[w][r][j] = monthly_from_annual_odds(p.nx_odds[w][r][j] * n.of(r, j));
                    }
                }
            }
        }
        if model.has(Flag::SdExponentRead) {
            p.sd_exponent = p.sd_exponent_table;
        }
        if model.has(Flag::AffairAgeRidge)
            && let Some(a) = p.affairs
        {
            p.age_assoc_b = a.gap_mean;
            p.age_assoc_s = a.gap_spread;
        }
        if model.has(Flag::FecundabilityAgeGwembe)
            && let Some(d) = &p.demography
        {
            p.little_m = d.little_m;
        }
        Ok(p)
    }

    fn check(&self) -> Result<(), String> {
        use Bound::{NonNegative, Probability};
        for s in &SCALARS {
            let table = match s.source {
                Source::Hiv => "tblHIV",
                Source::Fertility => "tblFertility",
            };
            s.bound.check(
                || format!("`{}` ({table}.{})", s.field, s.column),
                (s.get)(self),
            )?;
        }
        NonNegative.check(
            || "`sd_exponent` (SDExponent, 0 in Access)".into(),
            self.sd_exponent,
        )?;
        NonNegative.check(
            || "`sd_exponent_table` (tblFertility.SDExponent)".into(),
            self.sd_exponent_table,
        )?;
        if let Some(d) = &self.demography {
            d.check()?;
        }

        for (field, table, curve) in [
            ("va", "tblVL, adult = 1", &self.va),
            ("vc", "tblVL, adult = 0", &self.vc),
        ] {
            let most = MAX_VL_MONTHS as usize + 1;
            if curve.is_empty() || curve.len() > most {
                return Err(format!(
                    "`{field}` ({table}) must have from 1 to {most} points; it has {}",
                    curve.len()
                ));
            }
            for (k, &x) in curve.iter().enumerate() {
                Probability.check(|| format!("`{field}[{k}]` ({table})"), x)?;
            }
        }
        for (sex, table) in MX_TABLES.iter().enumerate() {
            for (i, &x) in self.mx[sex].iter().enumerate() {
                Probability.check(|| format!("`mx[{sex}][{i}]` ({table})"), x)?;
            }
        }
        let age_age = |field: String, table: &str, a: &AgeAge, bound: Bound| {
            for (r, row) in a.iter().enumerate() {
                for (c, &x) in row.iter().enumerate() {
                    bound.check(|| format!("`{field}[{r}][{c}]` ({table})"), x)?;
                }
            }
            Ok::<(), String>(())
        };
        for (w, table) in NX_TABLES.iter().enumerate() {
            age_age(format!("nx[{w}]"), table, &self.nx[w], Probability)?;
        }
        for (k, table) in SX_TABLES.iter().enumerate() {
            age_age(format!("sx[{k}]"), table, &self.sx[k], Probability)?;
        }
        age_age(
            "coitus".into(),
            "tblCoitusCoefficients",
            &self.coitus,
            Probability,
        )?;
        for (r, row) in self.sx_dur.iter().enumerate() {
            for (k, &x) in row.iter().enumerate() {
                NonNegative.check(
                    || format!("`sx_dur[{r}][{k}]` (tblSxDurationCoefficients)"),
                    x,
                )?;
            }
        }

        check_cells(
            "nx_cells",
            "tblNxPairs",
            self.nx_cells
                .iter()
                .map(|c| (c.id, c.male_age, c.female_age)),
            NX_EXT_AGE_HIGH,
        )?;
        if let Some(cells) = &self.nx_cells_extended {
            check_cells(
                "nx_cells_extended",
                "tblNxPairsExtended",
                cells.iter().map(|c| (c.id, c.male_age, c.female_age)),
                NX_EXT_AGE_HIGH,
            )?;
            if let Some(c) = cells.iter().find(|c| c.wives > 2) {
                return Err(format!(
                    "`nx_cells_extended` (tblNxPairsExtended): cell {} has `wives` {}; it must \
                     be 0, 1 or 2",
                    c.id, c.wives
                ));
            }
        }
        if let Some(n) = &self.nuptiality {
            n.check()?;
        }
        if let Some(a) = &self.affairs {
            a.check()?;
        }
        if let Some(c) = self.nx_cells.iter().find(|c| c.wives > 2) {
            return Err(format!(
                "`nx_cells` (tblNxPairs): cell {} has `wives` {}; it must be 0, 1 or 2",
                c.id, c.wives
            ));
        }
        check_cells(
            "ax_cells",
            "tblAxPairs",
            self.ax_cells
                .iter()
                .map(|c| (c.id, c.male_age, c.female_age)),
            AX_AGE_HIGH,
        )?;

        // 7.8's base for a marriage, for every duration row, kids group and pair of ages.
        for (r, row) in self.sx_dur.iter().enumerate() {
            for (k, &odds_ratio) in row.iter().enumerate() {
                for (i, ages) in self.sx[k].iter().enumerate() {
                    for (j, &q) in ages.iter().enumerate() {
                        let p = prob::transform_or(odds_ratio, q);
                        Probability.check(
                            || {
                                format!(
                                    "the separation probability from `sx_dur[{r}][{k}]` \
                                     (tblSxDurationCoefficients) = {odds_ratio} and \
                                     `sx[{k}][{i}][{j}]` ({}) = {q}",
                                    SX_TABLES[k]
                                )
                            },
                            p,
                        )?;
                    }
                }
            }
        }
        // 7.4 for every affair cell and pair of sex drives.
        for c in &self.ax_cells {
            for sdf in 1..=5 {
                for sdm in 1..=5 {
                    let p = prob::affair_base(self, c.female_age, c.male_age, sdf, sdm);
                    Probability.check(
                        || {
                            format!(
                                "the affair base (from tblFertility's AgeAssoc and SDAssoc \
                                 values) for cell {}, sex drives {sdf} and {sdm},",
                                c.id
                            )
                        },
                        p,
                    )?;
                }
            }
        }
        Ok(())
    }
}

/// The cells' IDs must ascend without repeats, and their ages lie on the pools' grid (5.8).
fn check_cells(
    field: &str,
    table: &str,
    cells: impl Iterator<Item = (i64, i64, i64)>,
    high: i64,
) -> Result<(), String> {
    let mut last = None;
    for (id, male_age, female_age) in cells {
        if last.is_some_and(|l| id <= l) {
            return Err(format!(
                "`{field}` ({table}): IDs must ascend without repeats; {id} follows {}",
                last.unwrap_or_default()
            ));
        }
        last = Some(id);
        for (name, age) in [("male_age", male_age), ("female_age", female_age)] {
            if !is_cell_age(age, high) {
                return Err(format!(
                    "`{field}` ({table}): cell {id} has `{name}` {age}; {}",
                    cell_age_rule(high)
                ));
            }
        }
    }
    Ok(())
}

fn is_cell_age(age: i64, high: i64) -> bool {
    (CELL_AGE_LOW..=high).contains(&age) && (age - CELL_AGE_LOW) % CELL_AGE_STEP == 0
}

fn cell_age_rule(high: i64) -> String {
    format!(
        "it must be one of {CELL_AGE_LOW}, {}, …, {high} months",
        CELL_AGE_LOW + CELL_AGE_STEP
    )
}

/// A real in column `col` of `row`, which must be within `bound`.
fn bounded_real(t: &Parsed<'_>, row: &Row<'_>, col: usize, bound: Bound) -> Result<f64, Error> {
    let x = t.real(row, col)?;
    bound
        .check(|| format!("`{}`", t.header[col]), x)
        .map_err(|m| t.error(Some(row.line), m))?;
    Ok(x)
}

/// `sglftnAnnualToMonthlyHazard(sglftnOddsToProbability(odds))` (5.3).
pub fn monthly_from_annual_odds(odds: f64) -> f64 {
    let prob = odds / (1.0 + odds);
    1.0 - (1.0 - prob).powf(ONE_TWELFTH)
}

/// A viral-load curve of `n + 1` points (5.4, `mdlViralLoad.bas:5-79`).
pub fn vl_curve(n: usize, dt1: f64, dt2: f64, p1: f64, p2: f64, c: f64) -> Vec<f64> {
    #[expect(clippy::neg_multiply, reason = "the contract's operations, as written")]
    let rate1 = (-1.0 * LN2) / dt1;
    let rate2 = LN2 / dt2;
    let mut raw1: Vec<f64> = (0..=n).map(|k| (rate1 * k as f64).exp()).collect();
    let mut raw2: Vec<f64> = (0..=n).map(|k| (rate2 * k as f64).exp()).collect();
    let mut max1 = 0.0;
    let mut max2 = 0.0;
    for k in 0..=n {
        if raw1[k] > max1 {
            max1 = raw1[k];
        }
        if raw2[k] > max2 {
            max2 = raw2[k];
        }
    }
    for x in &mut raw1 {
        *x /= max1;
    }
    for x in &mut raw2 {
        *x /= max2;
    }
    let comb: Vec<f64> = raw1
        .iter()
        .zip(&raw2)
        .map(|(a, b)| p1 * a + p2 * b)
        .collect();
    let mut maxc = 0.0;
    for &x in &comb {
        if x > maxc {
            maxc = x;
        }
    }
    comb.iter().map(|&x| (x / maxc) * (1.0 - c) + c).collect()
}

/// `tblVL.csv`: the adult curve (`adult = 1`) and the child curve (`adult = 0`).
fn load_viral_load(path: &Path) -> Result<(Vec<f64>, Vec<f64>), Error> {
    let file = CsvFile::read(path)?;
    let t = file.parse()?;
    let adult = t.column("adult")?;
    let dt1 = t.column("DT1")?;
    let dt2 = t.column("DT2")?;
    let p1 = t.column("P1")?;
    let p2 = t.column("P2")?;
    let c = t.column("C")?;
    let months = t.column("months")?;
    if t.rows.len() != 2 {
        return Err(t.error(
            None,
            format!(
                "must have two rows (adult and child); it has {}",
                t.rows.len()
            ),
        ));
    }
    let mut curves: [Option<Vec<f64>>; 2] = [None, None];
    for row in &t.rows {
        let slot = match t.int(row, adult)? {
            1 => 0,
            0 => 1,
            _ => return Err(t.error(Some(row.line), "`adult` must be 1 or 0")),
        };
        let n = t.int(row, months)?;
        if !(0..=MAX_VL_MONTHS).contains(&n) {
            return Err(t.error(
                Some(row.line),
                format!("`months` must be from 0 to {MAX_VL_MONTHS}; it is {n}"),
            ));
        }
        let (dt1, dt2) = (
            bounded_real(&t, row, dt1, Bound::Positive)?,
            bounded_real(&t, row, dt2, Bound::Positive)?,
        );
        let (p1, p2) = (
            bounded_real(&t, row, p1, Bound::NonNegative)?,
            bounded_real(&t, row, p2, Bound::NonNegative)?,
        );
        let c = bounded_real(&t, row, c, Bound::Probability)?;
        if p1 == 0.0 && p2 == 0.0 {
            return Err(t.error(Some(row.line), "`P1` and `P2` must not both be 0"));
        }
        let curve = vl_curve(n as usize, dt1, dt2, p1, p2, c);
        if let Some((k, x)) = curve
            .iter()
            .enumerate()
            .find(|&(_, &x)| !Bound::Probability.holds(x))
        {
            return Err(t.error(
                Some(row.line),
                format!(
                    "this row's curve is {x} at month {k}; it must be from 0 to 1 \
                     (`DT1` or `DT2` is too small for `months`)"
                ),
            ));
        }
        if curves[slot].replace(curve).is_some() {
            return Err(t.error(Some(row.line), "two rows with the same `adult` value"));
        }
    }
    let [Some(va), Some(vc)] = curves else {
        return Err(t.error(None, "needs one row with adult = 1 and one with adult = 0"));
    };
    Ok((va, vc))
}

/// A mortality table (5.5): 25 rows of ages 0, 1, 5, …, 115; returns `Mx[sex]`.
fn load_mortality(path: &Path) -> Result<[f64; MX_GROUPS], Error> {
    let file = CsvFile::read(path)?;
    let t = file.parse()?;
    let age = t.column("age")?;
    let p0 = t.column("p0")?;
    check_rows(&t, MX_GROUPS)?;
    let mut raw = [0.0; MX_GROUPS];
    for (i, row) in t.rows.iter().enumerate() {
        let expected = match i {
            0 => 0,
            1 => 1,
            _ => 5 * (i as i64 - 1),
        };
        if t.int(row, age)? != expected {
            return Err(t.error(Some(row.line), format!("`age` must be {expected}")));
        }
        raw[i] = bounded_real(&t, row, p0, Bound::NonNegative)?;
    }
    let c = raw[0];
    let mut mx = [0.0; MX_GROUPS];
    mx[0] = monthly_from_annual_odds(c);
    for i in 1..MX_GROUPS {
        mx[i] = monthly_from_annual_odds(c * raw[i]);
    }
    Ok(mx)
}

/// The header of every age-age table: `ID`, `FemaleAge`, `10-14`, …, `110-114`, `115`.
fn age_age_header() -> Vec<String> {
    let mut h = vec!["ID".to_string(), "FemaleAge".to_string()];
    for g in 0..AGE_GROUPS as i64 - 1 {
        h.push(format!("{}-{}", 10 + 5 * g, 14 + 5 * g));
    }
    h.push("115".to_string());
    h
}

/// An age-age table, raw (5.6): 22 rows of female ages 10, 15, …, 115. Each value must be in
/// `bound`: odds and odds ratios for `Nx` and `Sx`, probabilities for `Coitus`.
fn load_age_age(path: &Path, bound: Bound) -> Result<AgeAge, Error> {
    let file = CsvFile::read(path)?;
    let t = file.parse()?;
    let header = age_age_header();
    let header: Vec<&str> = header.iter().map(String::as_str).collect();
    t.expect_header(&header)?;
    check_rows(&t, AGE_GROUPS)?;
    let mut raw = [[0.0; AGE_GROUPS]; AGE_GROUPS];
    for (r, row) in t.rows.iter().enumerate() {
        let expected = 10 + 5 * r as i64;
        if t.int(row, 1)? != expected {
            return Err(t.error(Some(row.line), format!("`FemaleAge` must be {expected}")));
        }
        for (c, cell) in raw[r].iter_mut().enumerate() {
            *cell = bounded_real(&t, row, 2 + c, bound)?;
        }
    }
    Ok(raw)
}

/// The annual odds of an Nx or Sx table (5.6): `c0 · raw`, and `c0` in cell (0, 0).
pub fn age_age_odds(raw: &AgeAge) -> AgeAge {
    let c0 = raw[0][0];
    let mut a = [[0.0; AGE_GROUPS]; AGE_GROUPS];
    for (r, row) in raw.iter().enumerate() {
        for (j, &x) in row.iter().enumerate() {
            a[r][j] = c0 * x;
        }
    }
    a[0][0] = c0;
    a
}

/// `subFillAgeAgeArray`, period-0 branch (5.6): every cell is `c0 · raw`, as annual odds, except
/// the constant cell (0, 0), which is `c0` itself.
pub fn age_age_monthly(raw: &AgeAge) -> AgeAge {
    let c0 = raw[0][0];
    let mut a = [[0.0; AGE_GROUPS]; AGE_GROUPS];
    for (r, row) in raw.iter().enumerate() {
        for (j, &x) in row.iter().enumerate() {
            a[r][j] = monthly_from_annual_odds(c0 * x);
        }
    }
    a[0][0] = monthly_from_annual_odds(c0);
    a
}

/// `tblSxDurationCoefficients.csv` (5.7), raw.
fn load_sx_duration(path: &Path) -> Result<[[f64; 3]; SX_DURATIONS], Error> {
    let file = CsvFile::read(path)?;
    let t = file.parse()?;
    t.expect_header(&["ID", "duration", "NoKids", "OneTwoKids", "ThreePlusKids"])?;
    check_rows(&t, SX_DURATIONS)?;
    let mut out = [[0.0; 3]; SX_DURATIONS];
    for (i, row) in t.rows.iter().enumerate() {
        let expected = match i {
            0 => 0,
            1 => 1,
            _ => 5 * (i as i64 - 1),
        };
        if t.int(row, 1)? != expected {
            return Err(t.error(Some(row.line), format!("`duration` must be {expected}")));
        }
        for (k, cell) in out[i].iter_mut().enumerate() {
            *cell = bounded_real(&t, row, 2 + k, Bound::NonNegative)?;
        }
    }
    Ok(out)
}

/// `tblNxPairs.csv` (5.8), in ascending ID.
fn load_nx_cells(path: &Path, rows: Option<usize>, high: i64) -> Result<Vec<NxCell>, Error> {
    let file = CsvFile::read(path)?;
    let t = file.parse()?;
    t.expect_header(&["ID", "Wives", "MaleAge", "FemaleAge"])?;
    match rows {
        Some(n) => check_rows(&t, n)?,
        None if t.rows.is_empty() => return Err(t.error(None, "has no rows")),
        None => {}
    }
    let mut cells = Vec::with_capacity(t.rows.len());
    for row in &t.rows {
        let wives = t.int(row, 1)?;
        let wives = match wives {
            0..=2 => wives as usize,
            _ => return Err(t.error(Some(row.line), "`Wives` must be 0, 1 or 2")),
        };
        cells.push(NxCell {
            id: t.int(row, 0)?,
            wives,
            male_age: cell_age(&t, row, 2, high)?,
            female_age: cell_age(&t, row, 3, high)?,
        });
    }
    cells.sort_unstable_by_key(|c| c.id);
    check_unique(&t, cells.iter().map(|c| c.id))?;
    Ok(cells)
}

/// `tblAxPairs.csv` (5.8), in ascending ID.
fn load_ax_cells(path: &Path) -> Result<Vec<AxCell>, Error> {
    let file = CsvFile::read(path)?;
    let t = file.parse()?;
    t.expect_header(&["ID", "MaleAge", "FemaleAge"])?;
    check_rows(&t, AX_CELLS)?;
    let mut cells = Vec::with_capacity(AX_CELLS);
    for row in &t.rows {
        cells.push(AxCell {
            id: t.int(row, 0)?,
            male_age: cell_age(&t, row, 1, AX_AGE_HIGH)?,
            female_age: cell_age(&t, row, 2, AX_AGE_HIGH)?,
        });
    }
    cells.sort_unstable_by_key(|c| c.id);
    check_unique(&t, cells.iter().map(|c| c.id))?;
    Ok(cells)
}

/// A cell's age in column `col`: 120, 180, …, `high` months (5.8).
fn cell_age(t: &Parsed<'_>, row: &Row<'_>, col: usize, high: i64) -> Result<i64, Error> {
    let age = t.int(row, col)?;
    if is_cell_age(age, high) {
        Ok(age)
    } else {
        Err(t.error(
            Some(row.line),
            format!("`{}` is {age}; {}", t.header[col], cell_age_rule(high)),
        ))
    }
}

fn check_rows(t: &Parsed<'_>, n: usize) -> Result<(), Error> {
    if t.rows.len() == n {
        Ok(())
    } else {
        Err(t.error(None, format!("must have {n} rows; it has {}", t.rows.len())))
    }
}

/// Fails if an ID repeats; `ids` must be in ascending order.
fn check_unique(t: &Parsed<'_>, ids: impl Iterator<Item = i64>) -> Result<(), Error> {
    let mut last = None;
    for id in ids {
        if last == Some(id) {
            return Err(t.error(None, format!("ID {id} appears twice")));
        }
        last = Some(id);
    }
    Ok(())
}

/// Reads `tblDemography.csv` (`engines/CONTRACT-v0.2.md` section 2) if it exists: one row,
/// integer ramp ages and a real `LittleM`, each in range.
fn load_demography(path: &Path) -> Result<Option<Demography>, Error> {
    if !path.exists() {
        return Ok(None);
    }
    let file = CsvFile::read(path)?;
    let t = file.parse()?;
    if t.rows.len() != 1 {
        return Err(t.error(
            None,
            format!("must have exactly one row; it has {}", t.rows.len()),
        ));
    }
    let row = &t.rows[0];
    let int = |name: &str| t.int(row, t.column(name)?);
    let d = Demography {
        fecund_start: int("FecundStartMonths")?,
        fecund_full: int("FecundFullMonths")?,
        debut_start: int("DebutStartMonths")?,
        debut_full: int("DebutFullMonths")?,
        little_m: t.real(row, t.column("LittleM")?)?,
    };
    d.check().map_err(|m| t.error(Some(row.line), m))?;
    Ok(Some(d))
}

/// Reads `tblNuptiality.csv` (v0.3, M2) if it exists: one row of seven odds multipliers, each
/// from 0 to 10.
fn load_nuptiality(path: &Path) -> Result<Option<Nuptiality>, Error> {
    if !path.exists() {
        return Ok(None);
    }
    let file = CsvFile::read(path)?;
    let t = file.parse()?;
    if t.rows.len() != 1 {
        return Err(t.error(
            None,
            format!("must have exactly one row; it has {}", t.rows.len()),
        ));
    }
    let row = &t.rows[0];
    let real = |name: &str| t.real(row, t.column(name)?);
    let mut v = [0.0; 7];
    for (x, name) in v.iter_mut().zip(NUPTIALITY_COLUMNS) {
        *x = real(name)?;
    }
    let n = Nuptiality {
        odds_women: [v[0], v[1], v[2], v[3], v[4]],
        odds_men: [v[5], v[6]],
    };
    n.check().map_err(|m| t.error(Some(row.line), m))?;
    Ok(Some(n))
}

/// Reads `tblAffairs.csv` (v0.3, N1–N4) if it exists: one row, the columns of
/// [`AFFAIRS_COLUMNS`] by name, each in its range.
fn load_affairs(path: &Path) -> Result<Option<Affairs>, Error> {
    if !path.exists() {
        return Ok(None);
    }
    let file = CsvFile::read(path)?;
    let t = file.parse()?;
    if t.rows.len() != 1 {
        return Err(t.error(
            None,
            format!("must have exactly one row; it has {}", t.rows.len()),
        ));
    }
    let row = &t.rows[0];
    let mut v = [0.0; 15];
    for (x, name) in v.iter_mut().zip(AFFAIRS_COLUMNS) {
        *x = t.real(row, t.column(name)?)?;
    }
    let a = Affairs {
        casual_share: v[0],
        casual_end: v[1],
        regular_end: v[2],
        married_women: v[3],
        married_men: v[4],
        peak_women: v[5],
        peak_men: v[6],
        decline_women: v[7],
        decline_men: v[8],
        gap_mean: v[9],
        gap_spread: v[10],
        level_women: v[11],
        level_men: v[12],
        exponent_women: v[13],
        exponent_men: v[14],
    };
    a.check().map_err(|m| t.error(Some(row.line), m))?;
    Ok(Some(a))
}
