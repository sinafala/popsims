//! Period life table from piecewise-constant hazards (one rule, used everywhere).
//!
//! Within each closed age group [x, x+n) the hazard is constant at mx, so
//! qx = 1 − exp(−n·mx) and ax = 1/mx − n·exp(−n·mx)/qx (n/2 when n·mx is tiny); the open group
//! has Lx = lx/mx. Radix l0 = 1. Port of `apps/teaching/app/lifetable.py`.

/// A life table: one value per age group, the last group open.
#[derive(Clone, Debug, PartialEq)]
pub struct LifeTable {
    /// Death rates.
    pub mx: Vec<f64>,
    /// Probabilities of dying in the group.
    pub qx: Vec<f64>,
    /// Person-years lived in the group by those who die in it.
    pub ax: Vec<f64>,
    /// Survivors to the group's start.
    pub lx: Vec<f64>,
    /// Deaths in the group.
    pub dx: Vec<f64>,
    /// Person-years lived in the group (`Lx`).
    pub big_lx: Vec<f64>,
    /// Person-years lived from the group's start on (`Tx`).
    pub tx: Vec<f64>,
    /// Life expectancy at the group's start.
    pub ex: Vec<f64>,
}

/// The life table of death rates `mx` in groups of `n` years, the last group open. `mx` must
/// have at least one group, and the open group's rate must be positive.
pub fn life_table(mx: &[f64], n: f64) -> LifeTable {
    let g = mx.len();
    let mut qx = vec![0.0; g];
    let mut ax = vec![0.0; g];
    for i in 0..g.saturating_sub(1) {
        let nm = n * mx[i];
        qx[i] = -(-nm).exp_m1();
        ax[i] = if nm > 1e-12 {
            1.0 / mx[i] - n * (-nm).exp() / qx[i]
        } else {
            n / 2.0
        };
    }
    qx[g - 1] = 1.0;
    ax[g - 1] = 1.0 / mx[g - 1];
    let mut lx = vec![0.0; g];
    lx[0] = 1.0;
    for i in 1..g {
        lx[i] = lx[i - 1] * (1.0 - qx[i - 1]);
    }
    let dx: Vec<f64> = lx.iter().zip(&qx).map(|(l, q)| l * q).collect();
    let mut big_lx = vec![0.0; g];
    for i in 0..g.saturating_sub(1) {
        big_lx[i] = n * (lx[i] - dx[i]) + ax[i] * dx[i];
    }
    big_lx[g - 1] = lx[g - 1] / mx[g - 1];
    let mut tx = vec![0.0; g];
    let mut acc = 0.0;
    for i in (0..g).rev() {
        acc += big_lx[i];
        tx[i] = acc;
    }
    let ex = tx.iter().zip(&lx).map(|(t, l)| t / l).collect();
    LifeTable {
        mx: mx.to_vec(),
        qx,
        ax,
        lx,
        dx,
        big_lx,
        tx,
        ex,
    }
}

/// Projection survival ratios for the CCPM (Preston, Heuveline and Guillot 2001, ch. 6):
/// `S[g]` is the share of group g at t in group g+1 at t+n (g < G−2); `S[G−2]` applies to the
/// last closed and the open group, T_open / T_{G−2}, and `S[G−1]` repeats it; `b` is the share
/// of births in (t, t+n) alive in group 0 at t+n, L0 / (n·l0). Needs at least two groups.
pub fn survival_ratios(lt: &LifeTable, n: f64) -> (Vec<f64>, f64) {
    let (l, t) = (&lt.big_lx, &lt.tx);
    let g = l.len();
    let mut s = vec![0.0; g];
    for i in 0..g - 2 {
        s[i] = l[i + 1] / l[i];
    }
    s[g - 2] = t[g - 1] / t[g - 2];
    s[g - 1] = s[g - 2];
    (s, l[0] / (n * lt.lx[0]))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn constant_hazard_gives_the_exponential() {
        let mx = vec![0.02; 101];
        let lt = life_table(&mx, 1.0);
        // Constant hazard: e0 = 1/m exactly in the limit; here every group has the same rate.
        assert!((lt.ex[0] - 50.0).abs() < 1e-9, "{}", lt.ex[0]);
        assert!((lt.lx[10] - (-0.2f64).exp()).abs() < 1e-14);
        let (s, b) = survival_ratios(&lt, 1.0);
        assert!((s[0] - (-0.02f64).exp()).abs() < 1e-12);
        assert!(b > 0.0 && b < 1.0);
    }
}
