//! Model versions: each a named preset of feature flags (`--model`, `engines/VERSIONS.md`).
//!
//! A version changes the model by turning on flags, never by branching on the version itself.
//! The simulator reads only the flags, so a later version adds a flag here and one test of it
//! where the behaviour changes. Every earlier version stays runnable from the latest code.
//!
//! The `custom` model turns on any set of flags (`--model custom --features LIST`,
//! `engines/CONTRACT-v0.2.md` section 5). It is recorded as `custom`, never as a version, so a
//! run's label always says what it ran.

use std::fmt;

use crate::error::Error;

/// A named model version.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum Preset {
    /// v0.0: the Access SPEHS exactly (`engines/CONTRACT-v0.0.md`).
    V0_0,
    /// v0.1: v0.0 with F16, transmission by direction (`engines/CONTRACT-v0.1.md`).
    V0_1,
    /// v0.2: v0.1 with sensible demography (`engines/CONTRACT-v0.2.md`).
    V0_2,
    /// v0.3: v0.2 with the partnership network reworked (`engines/CONTRACT-v0.3.md`).
    V0_3,
}

impl Preset {
    /// Every preset, oldest first.
    pub const ALL: [Preset; 4] = [Preset::V0_0, Preset::V0_1, Preset::V0_2, Preset::V0_3];

    /// The newest preset.
    pub const LATEST: Preset = Preset::V0_3;

    /// The default model: v0.1 until the HIV version (v0.4) is calibrated (Sam, 2026-12-03).
    pub const DEFAULT: Preset = Preset::V0_1;

    /// The name used by `--model` and `run_info.json`: `v0.0`, `v0.1`, ….
    pub fn name(self) -> &'static str {
        match self {
            Preset::V0_0 => "v0.0",
            Preset::V0_1 => "v0.1",
            Preset::V0_2 => "v0.2",
            Preset::V0_3 => "v0.3",
        }
    }

    /// The preset called `name`, if there is one.
    pub fn from_name(name: &str) -> Option<Preset> {
        Preset::ALL.into_iter().find(|p| p.name() == name)
    }

    /// The model this preset names. Versions are cumulative: v0.0 is Access exactly, and
    /// each later version keeps every earlier version's flags and turns on its own.
    pub fn model(self) -> Model {
        Model {
            name: Name::Preset(self),
            flags: Flag::ALL
                .iter()
                .filter(|f| f.since().is_some_and(|v| v <= self))
                .fold(0, |bits, f| bits | f.bit()),
        }
    }
}

impl fmt::Display for Preset {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.name())
    }
}

/// A feature flag: one change to the model, named as in `run_info.json`.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum Flag {
    /// F16 (v0.1): the per-act transmission probability is `Tm` when the infected partner is
    /// the man and `Tf` when she is the woman. Off: `Tf` both ways, as Access.
    TransmissionByDirection,
    /// A1 (v0.2): deaths are drawn first each month; the dead take no part in the month.
    DeathsFirst,
    /// A2 (v0.2): a couple holds at most one union at a time (F11).
    NoRepeatPartners,
    /// A3 (v0.2): no union between parent and child, or siblings and half-siblings.
    NoKinUnions,
    /// A4 (v0.2): `wives(m, t)` counts marriages only (F10).
    WivesAreMarriages,
    /// A5 (v0.2): `SDExponent` is read from `tblFertility` (F2).
    SdExponentRead,
    /// A6 (v0.2): paternity is drawn in proportion to the month's acts (F17).
    PaternityByActs,
    /// A7 (v0.2): the man's separation HIV term uses his own viral load (F4).
    SeparationHivByPartner,
    /// A9 (v0.2): marriages can separate in their first 12 months (F1, marriages).
    MarriageFloorRemoved,
    /// A10 (v0.2): pools include the last month of each 5-year age group (F5).
    WholeAgeGroups,
    /// B1 (v0.2): affairs can end from their first month (F1, affairs).
    AffairFloorRemoved,
    /// B2 (v0.2): fecundability ramps up from age 13 to 21 (`tblDemography`).
    AdolescentFecundability,
    /// B3 (v0.2): affair eligibility ramps up from age 13 to 20 (`tblDemography`).
    SexualDebut,
    /// B4 (v0.2): Coale–Trussell `m` from `tblDemography.LittleM` (0.6).
    FecundabilityAgeGwembe,
    /// M1 (v0.3): the marriage cells of `tblNxPairsExtended.csv`, to age 79.
    MarriageCellsTo80,
    /// M2 (v0.3): odds multipliers for marriage by the woman's age group
    /// (10–14, 15–19, 20–24, 25–29, 30+) and the man's (10–14, 15–19) (`tblNuptiality.csv`).
    MarriageOddsByAge,
    /// N1 (v0.3): affairs are casual or regular, so the monthly hazard of an
    /// affair ending falls with its duration (a mixture of two geometric durations,
    /// `tblAffairs.csv`).
    AffairTypes,
    /// N2 (v0.3): affair eligibility times a multiplier for the married.
    AffairMaritalStatus,
    /// N3 (v0.3): affair eligibility times an age curve by sex.
    AffairAgeCurve,
    /// N4 (v0.3): affair probabilities from the partners' own ages, with an
    /// age ridge of their own.
    AffairAgeRidge,
    /// N5 (v0.3): affair eligibility's level and sex-drive exponent by sex.
    AffairActivityBySex,
    /// H1 (add-on): households, residence, moves, an event log and causes of death
    /// (`engines/CONTRACT-households.md`). Recording only: the six tables are unchanged.
    Households,
    /// H2 (add-on): out-migration, return and newcomers; people away take no part in
    /// partnership formation or coital acts. Needs H1.
    Migration,
    /// H3 (add-on): a time within the month for every event of the log. Needs H1.
    EventTimes,
}

impl Flag {
    /// Every flag, in the order of `run_info.json`.
    pub const ALL: [Flag; 24] = [
        Flag::TransmissionByDirection,
        Flag::DeathsFirst,
        Flag::NoRepeatPartners,
        Flag::NoKinUnions,
        Flag::WivesAreMarriages,
        Flag::SdExponentRead,
        Flag::PaternityByActs,
        Flag::SeparationHivByPartner,
        Flag::MarriageFloorRemoved,
        Flag::WholeAgeGroups,
        Flag::AffairFloorRemoved,
        Flag::AdolescentFecundability,
        Flag::SexualDebut,
        Flag::FecundabilityAgeGwembe,
        Flag::MarriageCellsTo80,
        Flag::MarriageOddsByAge,
        Flag::AffairTypes,
        Flag::AffairMaritalStatus,
        Flag::AffairAgeCurve,
        Flag::AffairAgeRidge,
        Flag::AffairActivityBySex,
        Flag::Households,
        Flag::Migration,
        Flag::EventTimes,
    ];

    /// The flag's name in `run_info.json` and `--features`.
    pub fn name(self) -> &'static str {
        match self {
            Flag::TransmissionByDirection => "f16_transmission_by_direction",
            Flag::DeathsFirst => "deaths_first",
            Flag::NoRepeatPartners => "f11_no_repeat_partners",
            Flag::NoKinUnions => "no_kin_unions",
            Flag::WivesAreMarriages => "f10_wives_are_marriages",
            Flag::SdExponentRead => "f2_sd_exponent_read",
            Flag::PaternityByActs => "f17_paternity_by_acts",
            Flag::SeparationHivByPartner => "f4_separation_hiv_by_partner",
            Flag::MarriageFloorRemoved => "f1_marriage_floor_removed",
            Flag::WholeAgeGroups => "f5_whole_age_groups",
            Flag::AffairFloorRemoved => "f1_affair_floor_removed",
            Flag::AdolescentFecundability => "adolescent_fecundability",
            Flag::SexualDebut => "sexual_debut",
            Flag::FecundabilityAgeGwembe => "fecundability_age_gwembe",
            Flag::MarriageCellsTo80 => "marriage_cells_to_80",
            Flag::MarriageOddsByAge => "marriage_odds_by_age",
            Flag::AffairTypes => "affair_types",
            Flag::AffairMaritalStatus => "affair_marital_status",
            Flag::AffairAgeCurve => "affair_age_curve",
            Flag::AffairAgeRidge => "affair_age_ridge",
            Flag::AffairActivityBySex => "affair_activity_by_sex",
            Flag::Households => "households",
            Flag::Migration => "migration",
            Flag::EventTimes => "event_times",
        }
    }

    /// The flag called `name`, if there is one.
    pub fn from_name(name: &str) -> Option<Flag> {
        Flag::ALL.into_iter().find(|f| f.name() == name)
    }

    /// The version that turned the flag on; `None` for a flag still in development or an
    /// add-on outside the versions (H1–H3), which only `custom` models can use.
    pub fn since(self) -> Option<Preset> {
        match self {
            Flag::Households | Flag::Migration | Flag::EventTimes => None,
            Flag::TransmissionByDirection => Some(Preset::V0_1),
            Flag::MarriageCellsTo80
            | Flag::MarriageOddsByAge
            | Flag::AffairTypes
            | Flag::AffairMaritalStatus
            | Flag::AffairAgeCurve
            | Flag::AffairAgeRidge
            | Flag::AffairActivityBySex => Some(Preset::V0_3),
            _ => Some(Preset::V0_2),
        }
    }

    /// The parameter table the flag reads beyond Access's fifteen, if any.
    pub fn table(self) -> Option<&'static str> {
        match self {
            Flag::AdolescentFecundability | Flag::SexualDebut | Flag::FecundabilityAgeGwembe => {
                Some("tblDemography.csv")
            }
            Flag::MarriageCellsTo80 => Some("tblNxPairsExtended.csv"),
            Flag::MarriageOddsByAge => Some("tblNuptiality.csv"),
            Flag::AffairTypes
            | Flag::AffairMaritalStatus
            | Flag::AffairAgeCurve
            | Flag::AffairAgeRidge
            | Flag::AffairActivityBySex => Some("tblAffairs.csv"),
            _ => None,
        }
    }

    fn bit(self) -> u32 {
        1 << self as u32
    }
}

/// What a model is called: a preset's name, or `custom`.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
enum Name {
    Preset(Preset),
    Custom,
}

/// The model a simulation runs: its name, and its feature flags.
///
/// A `Model` comes only from a preset ([`Preset::model`], [`Model::default_model`],
/// [`Model::from_name`]) or from a list of flags ([`Model::custom`]), which is named `custom`.
/// So `run_info.json` cannot label a run with one version while it runs another's behaviour.
/// The fields are private:
///
/// ```compile_fail,E0451
/// use spehs::{Model, Preset};
/// let m = Model { name: Preset::V0_0, flags: 1 };
/// ```
///
/// ```compile_fail,E0616
/// let mut m = spehs::Model::from_name("v0.0").unwrap();
/// m.flags = 1;
/// ```
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub struct Model {
    name: Name,
    /// Bit `f as u32` is flag `f`.
    flags: u32,
}

impl Model {
    /// The default model ([`Preset::DEFAULT`]).
    pub fn default_model() -> Model {
        Preset::DEFAULT.model()
    }

    /// The model of the preset called `name` (`v0.0`, `v0.1`, …). An unknown name is an
    /// error that lists the models.
    pub fn from_name(name: &str) -> Result<Model, Error> {
        Preset::from_name(name).map(Preset::model).ok_or_else(|| {
            let names: Vec<&str> = Preset::ALL.iter().map(|p| p.name()).collect();
            Error::Usage(format!(
                "no model `{name}`; the models are {} and custom",
                names.join(", ")
            ))
        })
    }

    /// The `custom` model of `features`: a comma-separated list read left to right, starting
    /// with every flag off. A model name (`v0.2`) turns on its flags, a flag name turns that
    /// flag on, and `-` before a flag name turns it off. An empty list turns nothing on.
    pub fn custom(features: &str) -> Result<Model, Error> {
        let mut flags = 0;
        for item in features.split(',').map(str::trim).filter(|s| !s.is_empty()) {
            if let Some(p) = Preset::from_name(item) {
                flags |= p.model().flags;
            } else if let Some(f) = item.strip_prefix('-').and_then(Flag::from_name) {
                flags &= !f.bit();
            } else if let Some(f) = Flag::from_name(item) {
                flags |= f.bit();
            } else {
                let names: Vec<&str> = Flag::ALL.iter().map(|f| f.name()).collect();
                return Err(Error::Usage(format!(
                    "no feature `{item}`; the features are {}, and the model names",
                    names.join(", ")
                )));
            }
        }
        let on = |f: Flag| flags & f.bit() != 0;
        for f in [Flag::Migration, Flag::EventTimes] {
            if on(f) && !on(Flag::Households) {
                return Err(Error::Usage(format!(
                    "feature `{}` needs `households` (engines/CONTRACT-households.md)",
                    f.name()
                )));
            }
        }
        Ok(Model {
            name: Name::Custom,
            flags,
        })
    }

    /// The preset the model was made from; `None` for `custom`.
    pub fn preset(&self) -> Option<Preset> {
        match self.name {
            Name::Preset(p) => Some(p),
            Name::Custom => None,
        }
    }

    /// Whether `flag` is on.
    #[inline]
    pub fn has(&self, flag: Flag) -> bool {
        self.flags & flag.bit() != 0
    }

    /// F16 (v0.1): whether male-to-female transmission uses `Tm` (on) or `Tf` (off, as Access).
    pub fn transmission_by_direction(&self) -> bool {
        self.has(Flag::TransmissionByDirection)
    }

    /// The flags that are on and read `table` (`Flag::table`).
    pub fn flags_reading(&self, table: &str) -> Vec<Flag> {
        Flag::ALL
            .into_iter()
            .filter(|f| f.table() == Some(table) && self.has(*f))
            .collect()
    }

    /// The model's name: its preset's, or `custom`.
    pub fn name(&self) -> &'static str {
        match self.name {
            Name::Preset(p) => p.name(),
            Name::Custom => "custom",
        }
    }

    /// The contract the model follows, as `run_info.json` records it: `SPEHS v0.1`, …,
    /// `SPEHS custom`.
    pub fn contract(&self) -> String {
        format!("SPEHS {}", self.name())
    }

    /// The feature flags by name, in the order of [`Flag::ALL`], for `run_info.json`.
    pub fn features(&self) -> [(&'static str, bool); Flag::ALL.len()] {
        Flag::ALL.map(|f| (f.name(), self.has(f)))
    }
}

impl Default for Model {
    /// The default model ([`Preset::DEFAULT`]).
    fn default() -> Model {
        Model::default_model()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn presets_and_names() {
        for p in Preset::ALL {
            assert_eq!(Preset::from_name(p.name()), Some(p));
            assert_eq!(p.model().preset(), Some(p));
        }
        assert_eq!(Preset::from_name("v0.4"), None);
        assert_eq!(Model::default(), Preset::V0_1.model());
        assert_eq!(Model::default_model().name(), "v0.1");
        assert_eq!(Model::from_name("v0.0").unwrap().contract(), "SPEHS v0.0");
        assert_eq!(Model::from_name("v0.2").unwrap().contract(), "SPEHS v0.2");
        for f in Flag::ALL {
            assert_eq!(Flag::from_name(f.name()), Some(f));
        }
    }

    #[test]
    fn flags_by_preset() {
        let (v00, v01, v02) = (
            Preset::V0_0.model(),
            Preset::V0_1.model(),
            Preset::V0_2.model(),
        );
        assert!(Flag::ALL.iter().all(|&f| !v00.has(f)));
        assert!(v01.transmission_by_direction());
        assert_eq!(Flag::ALL.iter().filter(|&&f| v01.has(f)).count(), 1);
        let by_v02 = |f: &Flag| f.since().is_some_and(|v| v <= Preset::V0_2);
        assert!(Flag::ALL.iter().filter(|f| by_v02(f)).all(|&f| v02.has(f)));
        assert!(
            Flag::ALL
                .iter()
                .filter(|f| !by_v02(f))
                .all(|&f| !v02.has(f))
        );
        let v03 = Preset::V0_3.model();
        // every versioned flag; the add-on's (H1–H3) are in no preset
        assert!(Flag::ALL.iter().all(|&f| v03.has(f) == f.since().is_some()));
        assert_eq!(Flag::ALL.iter().filter(|f| f.since().is_none()).count(), 3);
        assert!(v01.flags_reading("tblDemography.csv").is_empty());
        assert_eq!(v02.flags_reading("tblDemography.csv").len(), 3);
    }

    #[test]
    fn custom_models() {
        let m = Model::custom("v0.2,-deaths_first").unwrap();
        assert_eq!(m.name(), "custom");
        assert_eq!(m.contract(), "SPEHS custom");
        assert_eq!(m.preset(), None);
        assert!(!m.has(Flag::DeathsFirst));
        assert_eq!(Flag::ALL.iter().filter(|&&f| m.has(f)).count(), 13);
        // A v0.3 flag added to v0.2 through custom.
        let m = Model::custom("v0.2,marriage_cells_to_80").unwrap();
        assert!(m.has(Flag::MarriageCellsTo80) && m.has(Flag::DeathsFirst));
        let m = Model::custom("sexual_debut, f1_affair_floor_removed").unwrap();
        assert!(m.has(Flag::SexualDebut) && m.has(Flag::AffairFloorRemoved));
        assert_eq!(Flag::ALL.iter().filter(|&&f| m.has(f)).count(), 2);
        // Left to right: a later item wins.
        let m = Model::custom("-deaths_first,v0.2").unwrap();
        assert!(m.has(Flag::DeathsFirst));
        // The same flags as a preset, but named custom.
        let m = Model::custom("v0.2").unwrap();
        assert_ne!(m, Preset::V0_2.model());
        assert_eq!(m.features(), Preset::V0_2.model().features());
        assert!(Model::custom("").unwrap().features().iter().all(|f| !f.1));
    }

    #[test]
    fn unknown_names_are_errors() {
        let e = Model::from_name("v9.9").unwrap_err();
        assert_eq!(
            e.to_string(),
            "no model `v9.9`; the models are v0.0, v0.1, v0.2, v0.3 and custom"
        );
        let e = Model::custom("v0.2,-nothing").unwrap_err();
        assert!(e.to_string().starts_with("no feature `-nothing`"), "{e}");
        assert!(Model::custom("custom").is_err());
    }
}
