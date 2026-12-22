//! HIV at the start of a record: who is infected already, and since when. For the teaching app's
//! "HIV at the start" ([`crate::Simulation::seed_hiv`]); the models' versions do not use it. The
//! Python engine has the same rules (`python/spehs/spehs/init.py`, `seed_infections`).

use crate::params::Params;
use crate::state::Sex;

/// Who is infected at the start, and since when: a named switch (`docs/decisions.md`,
/// 2026-12-22).
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum SeedRule {
    /// As in the model's own settled epidemic: incidence by sex and age ([`SEED_INCIDENCE`]) and
    /// survival with HIV give each person's chance, and the time since infection.
    #[default]
    Epidemic,
    /// Until popsims 1.2.0: the same chance at every age, and dates spread evenly over the last
    /// 120 months, not before age 15. Too many old infections, so too many early AIDS deaths.
    Even,
}

/// New HIV infections per 1,000 uninfected people a year, by sex and five-year age group from
/// 15–19 to 45–49, in v0.3's settled epidemic: years 15–41 of 100 runs at the app's defaults
/// (`docs/simulators/scripts/seed_incidence.py`). It is the epidemic before the run, so a
/// scenario's changes, which begin with the run, do not alter it.
pub const SEED_INCIDENCE: [[f64; 7]; 2] = [
    [18.5, 25.8, 16.5, 11.3, 7.7, 5.1, 3.4],
    [7.6, 23.8, 34.4, 28.0, 18.8, 11.2, 7.4],
];

/// Months from age 15 to age 50.
const MONTHS: usize = 420;

/// A steady epidemic among people aged 15–49, in months: what `SeedRule::Epidemic` draws from.
/// Deaths from other causes do not matter: they take the infected and the uninfected of an age
/// alike.
pub(crate) struct Epidemic {
    /// By sex: the share of a cohort first infected in each month after its 15th birthday.
    infected: [Vec<f64>; 2],
    /// By sex: the share still uninfected at the start of each month.
    free: [Vec<f64>; 2],
    /// The share still alive at the start of the 1st, 2nd, … month after that of infection, HIV
    /// being the only cause of death.
    alive: Vec<f64>,
}

impl Epidemic {
    pub(crate) fn new(p: &Params) -> Epidemic {
        let (mut infected, mut free) = ([vec![], vec![]], [vec![], vec![]]);
        for s in 0..2 {
            let mut f = 1.0;
            for month in 0..MONTHS {
                free[s].push(f);
                let new = f * SEED_INCIDENCE[s][month / 60] / 12_000.0;
                infected[s].push(new);
                f -= new;
            }
        }
        let mut alive = vec![1.0];
        for v in p.va.iter().skip(1) {
            let left = alive[alive.len() - 1] * (1.0 - v.powf(p.hm));
            if left <= 0.0 {
                break;
            }
            alive.push(left);
        }
        Epidemic {
            infected,
            free,
            alive,
        }
    }

    /// For a person `age` months past their 15th birthday: the weight of each time since
    /// infection, 1, 2, … months. Someone just 15 can have been infected a month ago.
    fn weights(&self, sex: Sex, age: usize) -> impl Iterator<Item = f64> + '_ {
        let infected = &self.infected[sex as usize][..age.max(1)];
        infected.iter().rev().zip(&self.alive).map(|(i, a)| i * a)
    }

    /// The share infected among the living of this sex and age.
    pub(crate) fn prevalence(&self, sex: Sex, age: usize) -> f64 {
        let infected: f64 = self.weights(sex, age).sum();
        infected / (infected + self.free[sex as usize][age])
    }

    /// The months since infection of an infected person of this sex and age, drawn by `u` in
    /// [0, 1).
    pub(crate) fn months(&self, sex: Sex, age: usize, u: f64) -> i64 {
        let mut left = u * self.weights(sex, age).sum::<f64>();
        let mut months = 0;
        for w in self.weights(sex, age) {
            months += 1;
            left -= w;
            if left < 0.0 {
                break;
            }
        }
        months
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn epidemic() -> Epidemic {
        let dir = concat!(env!("CARGO_MANIFEST_DIR"), "/../data/v0.3/params");
        Epidemic::new(&Params::load(dir.as_ref()).unwrap())
    }

    #[test]
    fn months_follow_the_weights() {
        let e = epidemic();
        for (sex, age) in [
            (Sex::Female, 0),
            (Sex::Male, 1),
            (Sex::Female, 30),
            (Sex::Male, 419),
        ] {
            let w: Vec<f64> = e.weights(sex, age).collect();
            assert_eq!(w.len(), age.max(1).min(e.alive.len()));
            let n = 200_000;
            let mut seen = vec![0; w.len() + 1];
            for k in 0..n {
                seen[e.months(sex, age, (k as f64 + 0.5) / n as f64) as usize] += 1;
            }
            assert_eq!(seen[0], 0);
            let total: f64 = w.iter().sum();
            for (m, x) in w.iter().enumerate() {
                assert!((seen[m + 1] as f64 / n as f64 - x / total).abs() < 2.0 / n as f64);
            }
        }
    }

    #[test]
    fn alive_and_prevalence() {
        let e = epidemic();
        assert_eq!(e.alive[0], 1.0);
        assert!(e.alive.windows(2).all(|w| w[1] < w[0]) && e.alive.len() == 150);
        // the settled epidemic of seed_incidence.py: women and men together about 3, 18 and 6-8%
        let both = |a| (e.prevalence(Sex::Female, a) + e.prevalence(Sex::Male, a)) / 2.0;
        assert!((0.015..0.045).contains(&both(30)));
        assert!((0.15..0.21).contains(&both(180)));
        assert!((0.05..0.10).contains(&both(390)));
    }
}
