//! # hdss
//!
//! A simulated health and demographic surveillance system (HDSS), or census, observing one run of
//! the stochastic CCPM (`demog::stochastic`): the teaching app's Observation tab
//! (`docs/design/app-rust.md`, step 5). And the SPEHS tab's household HDSS, observing a run's
//! record of people, households and moves ([`households`]; `docs/design/spehs-tab-rust.md`).
//!
//! | Module | What | Was (`apps/teaching/app/popsims/observation.py`) |
//! |---|---|---|
//! | [`dates`] | Exact times of births, arrivals, deaths and departures: the run's own (`demog::stochastic`) | `event_times` |
//! | [`fieldwork`] | Rounds of visits: who is found, enrolled, registered from birth; deaths recorded | `observe` |
//! | [`analysis`] | Death and fertility rates (complete history and observed), people over time | `rates`, `population_over_time`, `horizon_years` |
//! | [`households`] | The SPEHS tab's household HDSS: visits, observed periods, serosurvey, verbal autopsy, rates | `spehs/hdss.py`, `spehs/history.py` |
//!
//! Times are in years since the start of the projection; observation dates in days
//! ([`DAYS`] per year). The fieldwork draws from its own stream ([`fieldwork_seed`]), so it never
//! changes the run it observes.

#![forbid(unsafe_code)]
// The browser build (Pyodide 0.27.7) uses Rust nightly-2025-02-01, before `if let … && …`
// was stable; the gate enables it there (docs/design/app-rust.md).
#![cfg_attr(target_os = "emscripten", feature(let_chains))]

pub mod analysis;
pub mod dates;
pub mod fieldwork;
pub mod households;

pub use dates::Times;
pub use fieldwork::{Fieldwork, Observation};

/// Days per year.
pub const DAYS: f64 = 365.25;

/// The seed of the fieldwork's random stream for observing replicate `run` of a run with `seed`.
/// It derives from the replicate's own seed (`prng::stream_seeds`), mixed with a constant so the
/// stream differs from the replicate's. (It is the second of two streams; the first dated the
/// run's events until the run drew its own times, 2026-12-09, and is no longer used.)
pub fn fieldwork_seed(seed: u64, run: usize) -> u64 {
    let replicate = prng::stream_seeds(seed, run + 1)[run];
    prng::stream_seeds(replicate ^ 0x4844_5353_4F42_5356, 2)[1] // "HDSSOBSV"
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn fieldwork_seeds_differ_by_seed_and_run() {
        let a = fieldwork_seed(7, 0);
        let b = fieldwork_seed(7, 1);
        let c = fieldwork_seed(8, 0);
        assert!(a != b && a != c && b != c);
        assert_eq!(fieldwork_seed(7, 1), b);
    }
}
