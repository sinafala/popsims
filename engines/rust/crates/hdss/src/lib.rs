//! # hdss
//!
//! A simulated health and demographic surveillance system (HDSS), or census, observing one run of
//! the stochastic CCPM (`demog::stochastic`): the teaching app's Observation tab
//! (`docs/design/app-rust.md`, step 5). And the SPEHS tab's household HDSS, observing a run's
//! record of people, households and moves ([`households`]; `docs/design/spehs-tab-rust.md`).
//!
//! | Module | What | Was (`apps/teaching/app/observation.py`) |
//! |---|---|---|
//! | [`dates`] | Exact dates of births, arrivals, deaths and departures within the run's steps | `event_times` |
//! | [`fieldwork`] | Rounds of visits: who is found, enrolled, registered from birth; deaths recorded | `observe` |
//! | [`analysis`] | Death and fertility rates (complete history and observed), people over time | `rates`, `population_over_time`, `horizon_years` |
//! | [`households`] | The SPEHS tab's household HDSS: visits, observed periods, serosurvey, verbal autopsy, rates | `spehs/hdss.py`, `spehs/history.py` |
//!
//! Times are in years since the start of the projection; observation dates in days
//! ([`DAYS`] per year). The random parts draw from their own streams ([`seeds`]), so they never
//! change the run they observe.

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

/// The seeds of the two random streams for observing replicate `run` of a run with `seed`:
/// `(dates, fieldwork)`. They derive from the replicate's own seed (`prng::stream_seeds`), mixed
/// with a constant so the streams differ from the replicate's.
pub fn seeds(seed: u64, run: usize) -> (u64, u64) {
    let replicate = prng::stream_seeds(seed, run + 1)[run];
    let s = prng::stream_seeds(replicate ^ 0x4844_5353_4F42_5356, 2); // "HDSSOBSV"
    (s[0], s[1])
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn seeds_differ_by_run_and_stream() {
        let (a, b) = seeds(7, 0);
        let (c, d) = seeds(7, 1);
        assert!(a != b && a != c && b != d && c != d);
        assert_eq!(seeds(7, 1), (c, d));
    }
}
