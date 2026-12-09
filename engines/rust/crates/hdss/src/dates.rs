//! Exact times (`observation.event_times`): the run's own.
//!
//! The forecast's run draws everyone's exact times of birth, entry and exit itself, at the
//! rates of their exact ages (`demog::stochastic`, since 2026-12-09), and the observation takes
//! them from the run's records. Until then this module inferred the times after the run, from
//! the step of each event, with weights for each person's fate and their births and with
//! acceptance loops; births at ages 15 to 19 then came out 3 to 5% above the input rate with
//! 5-year steps, because the run had decided their number by age group (`docs/decisions.md`,
//! 2026-12-09).

use demog::stochastic::Micro;

/// Exact times, in years since the start: birth, entry, and exit (NaN while still there at the
/// end).
#[derive(Clone, Debug, PartialEq)]
pub struct Times {
    /// Birth.
    pub birth: Vec<f64>,
    /// Entry: 0 for the initial population, birth for those born here, arrival for immigrants.
    pub entry: Vec<f64>,
    /// Death or departure; NaN for those present at the end.
    pub exit: Vec<f64>,
}

impl Times {
    /// The times of a run's people, as the run drew them.
    pub fn of(micro: &Micro) -> Self {
        Times {
            birth: micro.t_birth.clone(),
            entry: micro.t_entry.clone(),
            exit: micro.t_exit.clone(),
        }
    }
}
