//! # SPEHS
//!
//! The SPEHS population simulator. It runs each model version as a named preset
//! ([`Model`], `engines/VERSIONS.md`):
//!
//! - **v0.0** reproduces the Access SPEHS exactly (`engines/CONTRACT-v0.0.md`). For the same
//!   inputs and seed it writes byte-identical output to the frozen C++ port and to the
//!   contract's Python transcription.
//! - **v0.1**, the default, is v0.0 with transmission by direction
//!   (`engines/CONTRACT-v0.1.md`).
//! - **v0.2** is v0.1 with sensible demography (`engines/CONTRACT-v0.2.md`).
//! - **custom** turns on any set of the flags ([`Model::custom`]).
//!
//! The modules follow the v0.0 contract's sections:
//!
//! | Module | Contract |
//! |---|---|
//! | [`model`] | the presets and their feature flags |
//! | [`rng`] | 3, random numbers |
//! | [`params`] | 5, parameters |
//! | [`state`] | 6 and 10.1, the six tables, their indexes, reading and writing |
//! | [`prob`] | 7, probability functions |
//! | [`sim`] | 8 and 9, the monthly step and the order of every draw |
//! | [`trace`] | 10.3 and 10.4, diagnostics |
//! | [`run`](mod@run) | 8.1, 10.2 and 11, a whole run as the command line makes it |
//!
//! ```no_run
//! use std::path::Path;
//! use spehs::{Model, Options, Params, Simulation, State};
//!
//! let params = Params::load(Path::new("engines/data/access2004/params"))?;
//! let state = State::load(Path::new("engines/data/access2004/start1800"), 1800)?;
//! let options = Options { t0: 1800, random_hiv_from: Some(1800), ..Options::default() };
//! let mut sim = Simulation::new(Model::default_model(), params, state, 1, options)?;
//! sim.run(12)?;
//! sim.state().write(Path::new("out"))?;
//! # Ok::<(), spehs::Error>(())
//! ```
//!
//! **Errors, not panics.** Every input is checked, and each problem is an [`Error`]: a
//! malformed or out-of-range parameter or start state, a start month that is not the state's,
//! a table out of IDs, a month beyond [`state::MONTH_LIMIT`]. No input makes the library
//! panic.

#![forbid(unsafe_code)]
// The browser build (Pyodide 0.27.7) uses Rust nightly-2025-02-01, before `if let … && …`
// was stable; the gate enables it there (docs/design/app-rust.md).
#![cfg_attr(target_os = "emscripten", feature(let_chains))]

pub mod addon;
mod csv;
pub mod error;
pub mod model;
pub mod params;
pub mod prob;
pub mod rng;
pub mod run;
pub mod seed;
pub mod sim;
pub mod start;
pub mod state;
pub mod trace;

pub use error::Error;
pub use model::{Flag, Model, Preset};
pub use params::Params;
pub use rng::Rng;
pub use run::{RunInfo, RunSpec, Start, run};
pub use seed::{SEED_INCIDENCE, SeedRule};
pub use sim::{Founders, Options, Simulation, Snapshot};
pub use state::State;

/// The engine's name: the binary, and `run_info.json` key `engine`.
pub const ENGINE: &str = "spehs-rust";

/// The engine's version, the crate's (`Cargo.toml`): `--version` and `run_info.json` key
/// `engine_version`. Its major and minor parts are the latest model version it implements;
/// the patch part counts releases that change no model.
pub const ENGINE_VERSION: &str = env!("CARGO_PKG_VERSION");
