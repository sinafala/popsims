//! The deterministic two-sex, female-dominant cohort-component projection with net migration.
//!
//! Over each step (t, t+n), for sex s and age group g (G groups, the last open):
//! - survivors: K[s, g+1](t+n) = S[s, g] m[s, g] K[s, g](t); the open group
//!   K[s, G−1](t+n) = S[s, G−2] (m[s, G−2] K[s, G−2] + m[s, G−1] K[s, G−1]);
//! - births: B = (n/2) Σ_g F[g] (K_f[g](t) + K_f[g](t+n));
//! - newborns: K[s, 0](t+n) = B p_s b_s m0_s, with p_f = 1 / (1 + srb) and b_s = L0 / (n l0).
//!
//! Net migration enters as age-sex-specific net rates ν per person-year (either sign):
//! - m[s, g] = exp(n (ν[s, g] + ν[s, g+1]) / 2), the cohort passing from g to g+1;
//! - m[s, G−1] = exp(n ν[s, G−1]), staying in the open group;
//! - m0_s = exp(n ν[s, 0] / 2), babies born during the step.
//!
//! With ν = 0 this is the closed-population CCPM of Preston, Heuveline and Guillot (2001, ch. 6).
//! Port of `apps/teaching/app/ccpm.py`.

use crate::lifetable::{LifeTable, life_table, survival_ratios};
use crate::{BySex, FEMALE, MALE};

/// The input schedules of a projection, in groups of `n` years from 0 to the open group.
#[derive(Clone, Debug, PartialEq)]
pub struct Schedules {
    /// Age-group width in years.
    pub n: usize,
    /// Death rates by sex (per person-year).
    pub mx: BySex,
    /// Fertility rates of women (births per woman-year).
    pub fx: Vec<f64>,
    /// Sex ratio at birth (male births per female birth).
    pub srb: f64,
    /// Net migration rates by sex (per person-year); `None` for a closed population.
    pub nu: Option<BySex>,
}

impl Schedules {
    /// The number of age groups.
    pub fn groups(&self) -> usize {
        self.fx.len()
    }

    /// The age groups' lower bounds.
    pub fn ages(&self) -> Vec<f64> {
        (0..self.groups()).map(|g| (g * self.n) as f64).collect()
    }
}

/// What a projection needs from the schedules.
#[derive(Clone, Debug, PartialEq)]
pub struct Components {
    /// Life tables by sex.
    pub lt: [LifeTable; 2],
    /// Survival ratios by sex.
    pub s: BySex,
    /// Share of a step's births alive at its end, by sex.
    pub b: [f64; 2],
    /// Share of births of each sex.
    pub p: [f64; 2],
    /// Migration factors by sex and age group.
    pub m: BySex,
    /// Migration factors of babies born during a step, by sex.
    pub m0: [f64; 2],
}

/// Life tables, survival ratios, sex shares and migration factors (`ccpm.components`). With
/// `migration` false, or no net rates, every migration factor is 1.
pub fn components(sch: &Schedules, migration: bool) -> Components {
    let n = sch.n as f64;
    let g = sch.groups();
    let lt = [life_table(&sch.mx[FEMALE], n), life_table(&sch.mx[MALE], n)];
    let (sf, bf) = survival_ratios(&lt[FEMALE], n);
    let (sm, bm) = survival_ratios(&lt[MALE], n);
    let pf = 1.0 / (1.0 + sch.srb);
    let zero = vec![0.0; g];
    let nu: [&[f64]; 2] = match (&sch.nu, migration) {
        (Some(nu), true) => [&nu[FEMALE], &nu[MALE]],
        _ => [&zero, &zero],
    };
    let factors = |v: &[f64]| -> Vec<f64> {
        (0..g)
            .map(|i| {
                if i + 1 < g {
                    (n * (v[i] + v[i + 1]) / 2.0).exp()
                } else {
                    (n * v[i]).exp()
                }
            })
            .collect()
    };
    Components {
        m: [factors(nu[FEMALE]), factors(nu[MALE])],
        m0: [
            (n * nu[FEMALE][0] / 2.0).exp(),
            (n * nu[MALE][0] / 2.0).exp(),
        ],
        lt,
        s: [sf, sm],
        b: [bf, bm],
        p: [pf, 1.0 - pf],
    }
}

/// The flows over one step.
#[derive(Clone, Debug, PartialEq)]
pub struct Flows {
    /// Births by sex.
    pub births: [f64; 2],
    /// Births by the mother's age group.
    pub births_age: Vec<f64>,
    /// Deaths by sex (newborns who die in the step included).
    pub deaths: [f64; 2],
    /// Net migration by sex.
    pub netmig: [f64; 2],
}

/// One step from counts `k` (`ccpm.step`): the counts at its end and its flows.
pub fn step(k: &BySex, fx: &[f64], c: &Components, n: usize) -> (BySex, Flows) {
    let g = fx.len();
    let n = n as f64;
    let mut next: BySex = [vec![0.0; g], vec![0.0; g]];
    for s in [FEMALE, MALE] {
        for i in 0..g - 2 {
            next[s][i + 1] = c.s[s][i] * c.m[s][i] * k[s][i];
        }
        next[s][g - 1] =
            c.s[s][g - 2] * (c.m[s][g - 2] * k[s][g - 2] + c.m[s][g - 1] * k[s][g - 1]);
    }
    // by the mother's age group; next[FEMALE][0] is still 0 here, as in the Python
    let births_age: Vec<f64> = (0..g)
        .map(|i| 0.5 * n * fx[i] * (k[FEMALE][i] + next[FEMALE][i]))
        .collect();
    let total: f64 = births_age.iter().sum();
    let births = [total * c.p[FEMALE], total * c.p[MALE]];
    let mut deaths = [0.0; 2];
    let mut netmig = [0.0; 2];
    for s in [FEMALE, MALE] {
        next[s][0] = births[s] * c.b[s] * c.m0[s];
        deaths[s] =
            (0..g).map(|i| (1.0 - c.s[s][i]) * k[s][i]).sum::<f64>() + births[s] * (1.0 - c.b[s]);
        netmig[s] = (0..g)
            .map(|i| c.s[s][i] * (c.m[s][i] - 1.0) * k[s][i])
            .sum::<f64>()
            + births[s] * c.b[s] * (c.m0[s] - 1.0);
    }
    (
        next,
        Flows {
            births,
            births_age,
            deaths,
            netmig,
        },
    )
}

/// A projection: counts at each step's start and end, and each step's flows.
#[derive(Clone, Debug, PartialEq)]
pub struct Projection {
    /// Counts by sex and age group at times 0, n, …, steps·n.
    pub k: Vec<BySex>,
    /// Flows of each step.
    pub flows: Vec<Flows>,
}

/// Projects `k0` for `steps` steps (`ccpm.project`).
pub fn project(sch: &Schedules, k0: &BySex, steps: usize) -> Projection {
    let c = components(sch, true);
    let mut k = Vec::with_capacity(steps + 1);
    let mut flows = Vec::with_capacity(steps);
    k.push(k0.clone());
    for t in 0..steps {
        let (next, f) = step(&k[t], &sch.fx, &c, sch.n);
        k.push(next);
        flows.push(f);
    }
    Projection { k, flows }
}

/// The components of each step of a path (`path[t]`: the schedules of step t). A step whose
/// schedules are those of the step before takes its components, so a path that does not change
/// costs one set.
pub fn components_path(path: &[Schedules]) -> Vec<Components> {
    let mut out: Vec<Components> = Vec::with_capacity(path.len());
    for (t, sch) in path.iter().enumerate() {
        let c = if t > 0 && path[t - 1] == *sch {
            out[t - 1].clone()
        } else {
            components(sch, true)
        };
        out.push(c);
    }
    out
}

/// Projects `k0` with schedules that may change between steps: step t (years tn to (t+1)n) uses
/// `path[t]`, and the equations of [`step`] with that step's quantities. With one set of
/// schedules repeated this is [`project`], to the last bit.
///
/// Every step's schedules must have the same width and number of groups.
pub fn project_path(path: &[Schedules], k0: &BySex) -> Projection {
    let cs = components_path(path);
    let mut k = Vec::with_capacity(path.len() + 1);
    let mut flows = Vec::with_capacity(path.len());
    k.push(k0.clone());
    for (t, sch) in path.iter().enumerate() {
        let (next, f) = step(&k[t], &sch.fx, &cs[t], sch.n);
        k.push(next);
        flows.push(f);
    }
    Projection { k, flows }
}

/// Births per woman in each age group over a step, by the end of the step:
/// (n/2) (F[g] + S_f[g] m_f[g] F[g+1]).
fn fertility_row(sch: &Schedules, c: &Components) -> Vec<f64> {
    let g = sch.groups();
    let n = sch.n as f64;
    (0..g)
        .map(|i| {
            let next = if i + 1 < g { sch.fx[i + 1] } else { 0.0 };
            0.5 * n * (sch.fx[i] + c.s[FEMALE][i] * c.m[FEMALE][i] * next)
        })
        .collect()
}

/// The two-sex projection matrix (2G × 2G, row-major): women in rows and columns 0..G, men in
/// G..2G (`ccpm.projection_matrix`).
pub fn projection_matrix(sch: &Schedules, migration: bool) -> Vec<Vec<f64>> {
    let c = components(sch, migration);
    let g = sch.groups();
    let fert = fertility_row(sch, &c);
    let mut a = vec![vec![0.0; 2 * g]; 2 * g];
    for (s, off) in [(FEMALE, 0), (MALE, g)] {
        let newborn = c.p[s] * c.b[s] * c.m0[s];
        for i in 0..g {
            a[off][i] = newborn * fert[i];
        }
        for i in 0..g - 2 {
            a[off + i + 1][off + i] = c.s[s][i] * c.m[s][i];
        }
        a[off + g - 1][off + g - 2] = c.s[s][g - 2] * c.m[s][g - 2];
        a[off + g - 1][off + g - 1] = c.s[s][g - 2] * c.m[s][g - 1];
    }
    a
}

/// The long-run (stable) population.
#[derive(Clone, Debug, PartialEq)]
pub struct Stable {
    /// Growth factor per step (the projection matrix's dominant eigenvalue).
    pub lam: f64,
    /// Growth rate per year, ln(lam) / n.
    pub r: f64,
    /// Stable age-sex distribution (sums to 1).
    pub dist: BySex,
}

/// The stable population (`ccpm.stable`): the projection matrix's dominant eigenvalue and its
/// eigenvector, scaled to sum to 1.
///
/// The matrix is block lower-triangular (men do not bear children), and each sex's block is a
/// Leslie matrix whose open group feeds itself. Its eigenvalues are therefore those of the
/// women's block and the men's open-group loop c_m. The women's dominant eigenvalue is the root
/// λ > c_f of the characteristic equation φ(λ) = 1, where, with f_g the first row,
/// ℓ_g = Π_{j<g} s_j the products of the sub-diagonal and c_f the open-group loop,
///
/// φ(λ) = Σ_{g<G−1} f_g ℓ_g λ^−(g+1) + f_{G−1} ℓ_{G−1} λ^−(G−1) / (λ − c_f),
///
/// which decreases in λ, so bisection finds it to the last bit. (If φ never reaches 1, the
/// women's dominant eigenvalue is c_f.) The eigenvector then follows by recursion down the
/// sub-diagonals. numpy's general eigen-solver, which the Python used, gives the same answer to
/// rounding: the check is in `apps/teaching/tests/test_rust_equivalence.py`.
pub fn stable(sch: &Schedules, migration: bool) -> Stable {
    let c = components(sch, migration);
    let g = sch.groups();
    let fert = fertility_row(sch, &c);
    let newborn = |s: usize| c.p[s] * c.b[s] * c.m0[s];
    let sub = |s: usize, i: usize| c.s[s][i] * c.m[s][i];
    let open_loop = |s: usize| c.s[s][g - 2] * c.m[s][g - 1];
    let (cf, cm) = (open_loop(FEMALE), open_loop(MALE));

    // f_g ℓ_g, the women's first row times the survivorship to each group
    let mut weights = vec![0.0; g];
    let mut ell = 1.0;
    for (i, w) in weights.iter_mut().enumerate() {
        *w = newborn(FEMALE) * fert[i] * ell;
        if i + 1 < g {
            ell *= sub(FEMALE, i);
        }
    }
    let phi = |lam: f64| -> f64 {
        let mut total = 0.0;
        let mut pow = 1.0; // λ^−(i+1)
        for (i, &w) in weights.iter().enumerate() {
            pow /= lam;
            if w == 0.0 {
                continue;
            }
            total += if i + 1 < g {
                w * pow
            } else {
                w * pow * lam / (lam - cf)
            };
        }
        total
    };
    let lam_f = dominant_root(&phi, cf);
    let lam = lam_f.max(cm);

    let mut dist: BySex = [vec![0.0; g], vec![0.0; g]];
    if lam_f >= cm {
        // women: v_0 = 1, v_{i+1} = s_i v_i / λ, the open group / (λ − c_f)
        if lam_f > cf {
            dist[FEMALE][0] = 1.0;
            for i in 0..g - 1 {
                let denom = if i + 2 < g { lam } else { lam - cf };
                dist[FEMALE][i + 1] = sub(FEMALE, i) * dist[FEMALE][i] / denom;
            }
        } else {
            dist[FEMALE][g - 1] = 1.0;
        }
        // men: born to those women, then down the men's sub-diagonal
        let born: f64 = (0..g)
            .map(|i| newborn(MALE) * fert[i] * dist[FEMALE][i])
            .sum();
        dist[MALE][0] = born / lam;
        for i in 0..g - 1 {
            let denom = if i + 2 < g { lam } else { lam - cm };
            dist[MALE][i + 1] = sub(MALE, i) * dist[MALE][i] / denom;
        }
    } else {
        // the men's open group outgrows everything else
        dist[MALE][g - 1] = 1.0;
    }
    let total: f64 = dist.iter().flatten().map(|v| v.abs()).sum();
    for v in dist.iter_mut().flatten() {
        *v = v.abs() / total;
    }
    Stable {
        lam,
        r: lam.ln() / sch.n as f64,
        dist,
    }
}

/// The root λ > `floor` of φ(λ) = 1 for a decreasing φ, by bisection to adjacent doubles; `floor`
/// itself when φ stays below 1.
fn dominant_root(phi: &dyn Fn(f64) -> f64, floor: f64) -> f64 {
    let mut lo = floor.max(0.0);
    let mut hi = if lo > 0.0 { 2.0 * lo } else { 1.0 };
    for _ in 0..2100 {
        if phi(hi) < 1.0 {
            break;
        }
        lo = hi;
        hi *= 2.0;
    }
    // φ(lo+) ≤ 1: no root above the floor
    let just_above = if lo > 0.0 {
        lo * (1.0 + 1e-15)
    } else {
        f64::MIN_POSITIVE
    };
    if lo == floor.max(0.0) && phi(just_above) <= 1.0 {
        return floor;
    }
    loop {
        let mid = 0.5 * (lo + hi);
        if mid <= lo || mid >= hi {
            break;
        }
        if phi(mid) > 1.0 {
            lo = mid;
        } else {
            hi = mid;
        }
    }
    if (phi(lo) - 1.0).abs() < (phi(hi) - 1.0).abs() {
        lo
    } else {
        hi
    }
}

/// Headline measures implied by the schedules: the "truth" students try to recover.
#[derive(Clone, Debug, PartialEq)]
pub struct Summary {
    /// Total fertility rate.
    pub tfr: f64,
    /// Mean age of childbearing (NaN with no fertility).
    pub mac: f64,
    /// Sex ratio at birth.
    pub srb: f64,
    /// Women's life expectancy at birth.
    pub e0_f: f64,
    /// Men's life expectancy at birth.
    pub e0_m: f64,
    /// Net reproduction rate.
    pub nrr: f64,
    /// Intrinsic growth rate per year, without migration.
    pub r: f64,
    /// Long-run growth rate per year, with migration.
    pub r_mig: f64,
    /// Mean length of a generation, ln(NRR) / r (NaN when r is about 0 or NRR is 0).
    pub gen_length: f64,
}

/// The headline measures (`ccpm.summary`).
pub fn summary(sch: &Schedules) -> Summary {
    let c = components(sch, true);
    let n = sch.n as f64;
    let fsum: f64 = sch.fx.iter().sum();
    let ages = sch.ages();
    let mac = if fsum > 0.0 {
        ages.iter()
            .zip(&sch.fx)
            .map(|(a, f)| (a + n / 2.0) * f)
            .sum::<f64>()
            / fsum
    } else {
        f64::NAN
    };
    let nrr = c.p[FEMALE]
        * sch
            .fx
            .iter()
            .zip(&c.lt[FEMALE].big_lx)
            .map(|(f, l)| f * l)
            .sum::<f64>();
    let r = stable(sch, false).r;
    let r_mig = stable(sch, true).r;
    let gen_length = if r.abs() > 1e-9 && nrr > 0.0 {
        nrr.ln() / r
    } else {
        f64::NAN
    };
    Summary {
        tfr: n * fsum,
        mac,
        srb: sch.srb,
        e0_f: c.lt[FEMALE].ex[0],
        e0_m: c.lt[MALE].ex[0],
        nrr,
        r,
        r_mig,
        gen_length,
    }
}

/// Integer counts by sex and age group from a distribution, summing to `total`: each cell's
/// share rounded down, then one more to the cells with the largest remainders
/// (`ccpm.integer_population`). Ties go to the earlier cell (women before men, younger before
/// older); numpy's unstable sort left them to chance.
pub fn integer_population(dist: &BySex, total: u64) -> [Vec<u64>; 2] {
    let sum: f64 = dist.iter().flatten().sum();
    let raw: Vec<f64> = dist
        .iter()
        .flatten()
        .map(|d| d / sum * total as f64)
        .collect();
    let mut base: Vec<u64> = raw.iter().map(|r| r.floor() as u64).collect();
    let short = total.saturating_sub(base.iter().sum());
    if short > 0 {
        let mut order: Vec<usize> = (0..raw.len()).collect();
        // stable sort, largest remainder first
        order.sort_by(|&i, &j| {
            let (ri, rj) = (raw[i] - base[i] as f64, raw[j] - base[j] as f64);
            rj.total_cmp(&ri)
        });
        for &i in order.iter().take(short as usize) {
            base[i] += 1;
        }
    }
    let g = dist[FEMALE].len();
    [base[..g].to_vec(), base[g..].to_vec()]
}

/// The initial population's age structure.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum InitialKind {
    /// The stable population the schedules imply (its own sex ratio).
    Stable,
    /// Equal numbers in every closed age group.
    Rectangular,
    /// Everyone under 10.
    Young,
}

/// Integer initial counts summing to `total` (`ccpm.initial_population`). The rectangular and
/// young structures split the sexes by the sex ratio at birth.
pub fn initial_population(sch: &Schedules, total: u64, kind: InitialKind) -> [Vec<u64>; 2] {
    let g = sch.groups();
    let ages = sch.ages();
    let dist: BySex = match kind {
        InitialKind::Stable => stable(sch, true).dist,
        InitialKind::Rectangular | InitialKind::Young => {
            let row: Vec<f64> = (0..g)
                .map(|i| match kind {
                    InitialKind::Rectangular => (i + 1 < g) as u8 as f64,
                    _ => (ages[i] < 10.0) as u8 as f64,
                })
                .collect();
            let pf = 1.0 / (1.0 + sch.srb);
            let shares = [pf, 1.0 - pf];
            let rs: f64 = row.iter().sum();
            [FEMALE, MALE].map(|s| row.iter().map(|v| v / rs * shares[s]).collect())
        }
    };
    integer_population(&dist, total)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::svd;

    fn schedules(n: usize) -> Schedules {
        let mx = svd::mx_groups([0.0, 0.0, 0.0], n);
        let g = mx[0].len();
        Schedules {
            n,
            mx,
            fx: svd::fx_groups(3.0, 0.0, 0.0, n),
            srb: 1.05,
            nu: Some([vec![0.002; g], vec![-0.001; g]]),
        }
    }

    /// The stable distribution projects to itself times λ, and the matrix agrees with `step`.
    #[test]
    fn stable_is_the_matrix_eigenvector() {
        for n in [1, 5] {
            let sch = schedules(n);
            let st = stable(&sch, true);
            let a = projection_matrix(&sch, true);
            let v: Vec<f64> = st.dist.iter().flatten().cloned().collect();
            for (row, vi) in a.iter().zip(&v) {
                let av: f64 = row.iter().zip(&v).map(|(x, y)| x * y).sum();
                assert!((av - st.lam * vi).abs() <= 1e-13 * st.lam.max(1.0), "n {n}");
            }
            let pr = project(&sch, &st.dist, 1);
            for s in 0..2 {
                for (x, y) in pr.k[1][s].iter().zip(&st.dist[s]) {
                    assert!((x - st.lam * y).abs() <= 1e-13, "n {n}");
                }
            }
        }
    }

    #[test]
    fn integer_population_sums_and_breaks_ties_early() {
        let dist: BySex = [vec![1.0, 1.0, 1.0], vec![1.0, 1.0, 1.0]];
        let k = integer_population(&dist, 8);
        assert_eq!(k, [vec![2, 2, 1], vec![1, 1, 1]]);
    }

    #[test]
    fn accounting_balances() {
        let sch = schedules(5);
        let k0 = initial_population(&sch, 10_000, InitialKind::Rectangular);
        let k0: BySex = k0.map(|v| v.into_iter().map(|x| x as f64).collect());
        let pr = project(&sch, &k0, 8);
        for t in 0..8 {
            let tot = |k: &BySex| k.iter().flatten().sum::<f64>();
            let f = &pr.flows[t];
            let change =
                f.births[0] + f.births[1] - f.deaths[0] - f.deaths[1] + f.netmig[0] + f.netmig[1];
            assert!((tot(&pr.k[t + 1]) - tot(&pr.k[t]) - change).abs() < 1e-8);
        }
    }
}
