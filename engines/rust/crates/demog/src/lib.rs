//! # demog
//!
//! The teaching app's demographic computation (`docs/design/app-rust.md`). Each module replaces
//! Python in `apps/teaching/app/` (now kept in `apps/teaching/tests/reference/`) and is checked
//! against it: to 1e-12 where it is deterministic, statistically where it is random.
//!
//! | Module | What | Was |
//! |---|---|---|
//! | [`ages`] | Age groups; conversions between single years and n-year groups | `schedules.age_groups`, parts of `migration`, `svdmodel`, `inputs` |
//! | [`lifetable`] | Life tables and projection survival ratios | `lifetable` |
//! | [`svd`] | Mortality and fertility schedules from the SVD component models (WPP 2024) | `svdmodel` |
//! | [`migration`] | Rogers–Castro migration schedules | `migration` |
//! | [`nudges`] | Hand changes to the schedules, five-year group by group | `inputs.apply_nudges` |
//! | [`ccpm`] | The deterministic cohort-component projection, its matrix, the stable population, summary measures, initial populations | `ccpm` |
//! | [`measures`] | Time series of rates and ratios from counts and flows | `ccpm.measures` |
//! | [`stochastic`] | The CCPM's stochastic twin: individuals, their records, replicates | `stochastic` |
//!
//! Age-by-sex values are [`BySex`]: index [`FEMALE`] or [`MALE`], then the age group.

#![forbid(unsafe_code)]
// The browser build (Pyodide 0.27.7) uses Rust nightly-2025-02-01, before `if let … && …`
// was stable; the gate enables it there (docs/design/app-rust.md).
#![cfg_attr(target_os = "emscripten", feature(let_chains))]

pub mod ages;
pub mod ccpm;
pub mod lifetable;
pub mod measures;
pub mod migration;
pub mod nudges;
pub mod stochastic;
pub mod svd;
#[rustfmt::skip]
mod svd_data;

pub use ccpm::{Components, Flows, InitialKind, Projection, Schedules, Stable, Summary};
pub use lifetable::{LifeTable, life_table, survival_ratios};

/// Index of women in a [`BySex`].
pub const FEMALE: usize = 0;
/// Index of men in a [`BySex`].
pub const MALE: usize = 1;

/// One vector per sex: `[female, male]`, each by age group.
pub type BySex = [Vec<f64>; 2];
