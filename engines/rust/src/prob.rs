//! Probability functions (contract section 7), each with the contract's exact order of
//! operations (section 4).
//!
//! Inputs are integers (months, counts, sex drives) unless stated; outputs are doubles. Only
//! `exp`, `ln`, `powf` and `sqrt` are used; `powf` always takes two doubles, and nothing is
//! simplified algebraically (`1.0 - (1.0 - x)` is computed as written).
//!
//! The functions take what the simulation passes them: parameters that pass
//! [`Params::validate`] (as every `Params` a [`Simulation`](crate::Simulation) holds does), and
//! arguments in the ranges stated (`wives` 0 to 2, ages and durations within the month limit).
//! Called directly with other values, they may panic or return a value that is not a
//! probability.

use crate::params::Params;
use crate::state::{Sex, UnionKind};

/// `1.0 / 12.0` (`0x1.5555555555555p-4`).
pub const ONE_TWELFTH: f64 = 1.0 / 12.0;

/// VBA's `Log(2)`, `0x1.62e42fefa39efp-1` (the same double as [`std::f64::consts::LN_2`]).
pub const LN2: f64 = std::f64::consts::LN_2;

/// The literal `3.14159265` of `mdlAffairs.bas:90, 93`, not π.
#[expect(
    clippy::approx_constant,
    reason = "VBA's literal, which is not the double nearest π"
)]
pub const PI_VBA: f64 = 3.14159265;

/// `MM_M` of `mdlFxProbabilities.bas:157`.
pub const MM_M: f64 = 2.17391304347826;

/// Fecundability constants: maximum, acts at the maximum, divisor (7.10).
pub const FEC_MAX: f64 = 0.3;
/// The number of coital acts at which fecundability is greatest.
pub const FEC_ACTS: i64 = 26;
/// The divisor of the fecundability curve.
pub const FEC_DIV: f64 = 650.0;

/// Coale–Trussell `n(g)` for g = 20, 25, …, 45.
pub const CT_N: [f64; 6] = [0.46, 0.431, 0.395, 0.322, 0.167, 0.024];
/// Coale–Trussell `v(g)` for g = 20, 25, …, 45.
pub const CT_V: [f64; 6] = [0.0, -0.279, -0.667, -1.042, -1.414, -1.671];

/// Sex-drive cut points (7.15).
pub const SEX_DRIVE_CUTS: [f64; 4] = [0.1056498391, 0.3384611571, 0.6615388429, 0.8943501609];

/// Years from months: `a div 12`.
#[inline]
pub fn yrs(a: i64) -> i64 {
    a.div_euclid(12)
}

/// Years capped at 119: `IIf(Int(a/12) < 120, Int(a/12), 119)`.
#[inline]
pub fn cyrs(a: i64) -> i64 {
    let y = yrs(a);
    if y < 120 { y } else { 119 }
}

/// `intftnAgeToUnionArrayIndex`: `y div 5 − 2`, for `y ≥ 10`.
#[inline]
fn uidx(y: i64) -> usize {
    debug_assert!(y >= 10);
    (y.div_euclid(5) - 2) as usize
}

/// `intftnAgeToArrayIndex`: 0 if `y = 0`, else `y div 5 + 1`, for `y ≥ 0`.
#[inline]
fn aidx(y: i64) -> usize {
    debug_assert!(y >= 0);
    if y == 0 {
        0
    } else {
        (y.div_euclid(5) + 1) as usize
    }
}

/// `va(d)`: the adult viral load at duration `d ≥ 1`, the last point beyond the curve (5.4).
#[inline]
pub fn va(p: &Params, d: i64) -> f64 {
    let last = p.va.len() - 1;
    p.va[usize::try_from(d).map_or(0, |d| d.min(last))]
}

/// `va0(d)`: 0 if `d ≤ 0`, else `va(d)` (5.4).
#[inline]
pub fn va0(p: &Params, d: i64) -> f64 {
    if d <= 0 { 0.0 } else { va(p, d) }
}

/// The mortality and fecundability lookup: `V[d]` if `d ≤ N`, else 1 (5.4).
#[inline]
fn vl_or_one(curve: &[f64], d: i64) -> f64 {
    match usize::try_from(d) {
        Ok(k) if k < curve.len() => curve[k],
        _ => 1.0,
    }
}

/// 7.1 `mortality(a, sex, d)`: monthly probability of death at age `a ≥ 0` months with HIV
/// duration `d`.
pub fn mortality(p: &Params, a: i64, sex: Sex, d: i64) -> f64 {
    let y = yrs(a);
    let i = aidx(y);
    let q = if i < 24 { p.mx[sex as usize][i] } else { 1.0 };
    if d == 0 {
        return q;
    }
    let v = if y >= 5 {
        vl_or_one(&p.va, d)
    } else {
        vl_or_one(&p.vc, d)
    };
    1.0 - (1.0 - q) * (1.0 - v.powf(p.hm))
}

/// The two parts of `mortality` (7.1): the background probability `q` and the HIV term
/// `va^hm` (0 for an HIV-negative life), so `mortality = 1 − (1 − q)(1 − v)`. The households
/// add-on attributes a death's cause from them (`engines/CONTRACT-households.md` section 6).
pub fn mortality_parts(p: &Params, a: i64, sex: Sex, d: i64) -> (f64, f64) {
    let y = yrs(a);
    let i = aidx(y);
    let q = if i < 24 { p.mx[sex as usize][i] } else { 1.0 };
    if d == 0 {
        return (q, 0.0);
    }
    let v = if y >= 5 {
        vl_or_one(&p.va, d)
    } else {
        vl_or_one(&p.vc, d)
    };
    (q, v.powf(p.hm))
}

/// The HIV factor of union formation (7.2).
fn hiv_factor(p: &Params, base: f64, df: i64, dm: i64, h: f64) -> f64 {
    let vf = va0(p, df);
    let vm = va0(p, dm);
    let x = base * (if vf > 0.0 { 1.0 - vf.powf(h) } else { 1.0 });
    x * (if vm > 0.0 { 1.0 - vm.powf(h) } else { 1.0 })
}

/// 7.2 `nx_prob(w, fcell, mcell, dF, dM)`: marriage, from the cell's ages in months.
pub fn nx_prob(p: &Params, wives: usize, fcell: i64, mcell: i64, df: i64, dm: i64) -> f64 {
    let yf = cyrs(fcell);
    let ym = cyrs(mcell);
    if yf < 10 || ym < 10 {
        return 0.0;
    }
    let base = p.nx[wives][uidx(yf)][uidx(ym)];
    if df > 0 || dm > 0 {
        return hiv_factor(p, base, df, dm, p.hnup);
    }
    base
}

/// 7.3 `assoc(m, b, s, mx, x, y)`: `sglftnNormDistributionFromLine`.
#[expect(clippy::neg_multiply, reason = "the contract's operations, as written")]
pub fn assoc(m: f64, b: f64, s: f64, mx: f64, x: i64, y: i64) -> f64 {
    let x = x as f64;
    let y = y as f64;
    let xs = (m * (y - b) + x) / (1.0 + m * m);
    let dx = x - xs;
    let dy = y - (m * xs + b);
    let dist = (dx * dx + dy * dy).sqrt();
    let sq = (2.0 * PI_VBA).sqrt();
    let maxnd = 1.0 / (s * sq);
    let nd = (1.0 / (s * sq)) * (-1.0 * ((dist - 0.0) * (dist - 0.0) / (2.0 * (s * s)))).exp();
    (mx / maxnd) * nd
}

/// 7.4 `affair_base(fcell, mcell, sdF, sdM)`: `sglftnAffairsUnion`, from the cell's ages.
pub fn affair_base(p: &Params, fcell: i64, mcell: i64, sdf: i64, sdm: i64) -> f64 {
    let sdf = if (1..=5).contains(&sdf) { sdf } else { 3 };
    let sdm = if (1..=5).contains(&sdm) { sdm } else { 3 };
    let fy = yrs(fcell);
    let my = yrs(mcell);
    // `my != 0` is VBA's bare `Int(M/12)` in the test (section 15).
    if (10..80).contains(&fy) && my >= 10 && my != 0 {
        let aa = assoc(p.age_assoc_m, p.age_assoc_b, p.age_assoc_s, 1.0, fy, my);
        let ia = assoc(p.sd_assoc_m, p.sd_assoc_b, p.sd_assoc_s, 1.0, sdf, sdm);
        return aa.powf(p.age_exponent) * ia.powf(p.sd_exponent);
    }
    0.0
}

/// 7.5 `affair_prob(fcell, mcell, dF, dM, sdF, sdM)`: affair formation.
pub fn affair_prob(
    p: &Params,
    fcell: i64,
    mcell: i64,
    df: i64,
    dm: i64,
    sdf: i64,
    sdm: i64,
) -> f64 {
    let yf = cyrs(fcell);
    let ym = cyrs(mcell);
    if yf < 10 || ym < 10 {
        return 0.0;
    }
    let base = affair_base(p, fcell, mcell, sdf, sdm);
    if df > 0 || dm > 0 {
        return hiv_factor(p, base, df, dm, p.hnup);
    }
    base
}

/// 7.6 `affair_eligibility(sd)`: `sglftnEligibleForAffairProb`.
pub fn affair_eligibility(p: &Params, sd: i64) -> f64 {
    p.eligible_sd_max * ((sd - 1) as f64 / 4.0).powf(p.eligible_sd_exponent)
}

/// `ramp(a, lo, hi)` (`CONTRACT-v0.2.md` section 2): 0 up to `lo`, 1 from `hi`, linear
/// between, for an age `a` in months.
pub fn ramp(a: i64, lo: i64, hi: i64) -> f64 {
    if a <= lo {
        0.0
    } else if a >= hi {
        1.0
    } else {
        (a - lo) as f64 / (hi - lo) as f64
    }
}

/// The affair eligibility threshold of 8.3 for sex drive `sd` at age `a` months: 7.6, times
/// `ramp(a, lo, hi)` with B3's knots `debut` (`CONTRACT-v0.2.md` 3.10).
pub fn affair_threshold(p: &Params, sd: i64, a: i64, debut: Option<(i64, i64)>) -> f64 {
    let e = affair_eligibility(p, sd);
    match debut {
        Some((lo, hi)) => e * ramp(a, lo, hi),
        None => e,
    }
}

/// 7.7 `transform_or(OR, q)`: `sglftnTransformOddsRatioProb`.
pub fn transform_or(odds_ratio: f64, q: f64) -> f64 {
    let a = 1.0 - (1.0 - q).powf(12.0);
    let odds = (a / (1.0 - a)) * odds_ratio;
    let a2 = odds / (1.0 + odds);
    1.0 - (1.0 - a2).powf(ONE_TWELFTH)
}

/// The rules of 7.8 that v0.2 and v0.3 change (`CONTRACT-v0.2.md` 3.7, `CONTRACT-v0.3.md`).
/// The default is Access's.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct SxRules {
    /// A7: the man's HIV term uses his own viral load (Access: the woman's).
    pub hiv_by_partner: bool,
    /// A9: marriages can separate in their first 12 months.
    pub marriage_floor_removed: bool,
    /// B1: affairs can end from their first month.
    pub affair_floor_removed: bool,
    /// N1 (v0.3): an affair's base hazard is [`affair_end_mixture`] with (casual share,
    /// casual ending probability, regular ending probability), in place of `EndAffairsRate`.
    pub affair_types: Option<(f64, f64, f64)>,
}

/// N1 (v0.3): the monthly probability that an affair which has acted `d` months (d ≥ 1, the
/// separation test's `dur`) ends now, when a share `share` of affairs end each month with
/// probability `casual` and the rest with `regular`: the hazard of a mixture of two geometric
/// durations,
///
/// `(share·casual·(1−casual)^(d−1) + (1−share)·regular·(1−regular)^(d−1)) /
///  (share·(1−casual)^(d−1) + (1−share)·(1−regular)^(d−1))`.
///
/// 1 if no affair can last that long.
pub fn affair_end_mixture(d: i64, share: f64, casual: f64, regular: f64) -> f64 {
    let k = (d - 1).max(0) as f64;
    let c = share * (1.0 - casual).powf(k);
    let r = (1.0 - share) * (1.0 - regular).powf(k);
    let surviving = c + r;
    if surviving <= 0.0 {
        return 1.0;
    }
    (c * casual + r * regular) / surviving
}

/// 7.8 `sx_prob(K, dur, aF, aM, dF, dM, type)`: separation, from the partners' actual ages.
/// The HIV term uses the woman's viral load twice, as Access does (section 15).
#[expect(clippy::too_many_arguments, reason = "the contract's signature")]
pub fn sx_prob(
    p: &Params,
    kids: i64,
    dur: i64,
    af: i64,
    am: i64,
    df: i64,
    dm: i64,
    kind: UnionKind,
) -> f64 {
    sx_prob_with(p, SxRules::default(), kids, dur, af, am, df, dm, kind)
}

/// 7.8 under `rules` (`CONTRACT-v0.2.md` 3.7); [`sx_prob`] is Access's rules.
#[expect(clippy::too_many_arguments, reason = "the contract's signature")]
pub fn sx_prob_with(
    p: &Params,
    rules: SxRules,
    kids: i64,
    dur: i64,
    af: i64,
    am: i64,
    df: i64,
    dm: i64,
    kind: UnionKind,
) -> f64 {
    let yf = cyrs(af);
    let ym = cyrs(am);
    let dy = dur.div_euclid(12).min(49);
    if yf < 10 || ym < 10 {
        return 1.0;
    }
    if dy <= 0 {
        let floor = match kind {
            UnionKind::Marriage => !rules.marriage_floor_removed,
            UnionKind::Affair => !rules.affair_floor_removed,
        };
        if floor {
            return 0.0;
        }
    }
    let base = match kind {
        UnionKind::Marriage => {
            let k = if kids == 0 {
                0
            } else if kids <= 2 {
                1
            } else {
                2
            };
            transform_or(p.sx_dur[aidx(dy)][k], p.sx[k][uidx(yf)][uidx(ym)])
        }
        UnionKind::Affair => match rules.affair_types {
            Some((share, casual, regular)) => affair_end_mixture(dur, share, casual, regular),
            None => p.end_affairs_rate,
        },
    };
    if df > 0 || dm > 0 {
        let vf = va0(p, df);
        let vm = va0(p, dm);
        let half = (1.0 - base) / 2.0;
        let tf = if vf > 0.0 {
            half * (1.0 - (1.0 - vf.powf(p.hsep)))
        } else {
            0.0
        };
        let w = if rules.hiv_by_partner { vm } else { vf };
        let tm = if vm > 0.0 {
            half * (1.0 - (1.0 - w.powf(p.hsep)))
        } else {
            0.0
        };
        return (base + tf) + tm;
    }
    base
}

/// 7.9 `coital_daily(aF, aM, dF, dM, type, sdF, sdM)`: the daily coital probability `X`, or
/// `None` if a partner is under 10 years old.
#[expect(clippy::too_many_arguments, reason = "the contract's signature")]
pub fn coital_daily(
    p: &Params,
    af: i64,
    am: i64,
    df: i64,
    dm: i64,
    kind: UnionKind,
    sdf: i64,
    sdm: i64,
) -> Option<f64> {
    let yf = cyrs(af);
    let ym = cyrs(am);
    let vf = va0(p, df);
    let vm = va0(p, dm);
    if yf < 10 || ym < 10 {
        return None;
    }
    let mut c = p.coitus[uidx(yf)][uidx(ym)];
    if kind == UnionKind::Affair {
        let s = if (1..=5).contains(&sdf) && (1..=5).contains(&sdm) {
            ((sdf + sdm - 2) as f64 / 8.0) * p.sd_coitus_slope
        } else {
            0.0
        };
        c += (1.0 - c) * s;
    }
    let x = c * (if vf > 0.0 { 1.0 - vf.powf(p.hn) } else { 1.0 });
    Some(x * (if vm > 0.0 { 1.0 - vm.powf(p.hn) } else { 1.0 }))
}

/// 7.10 `fecundability(n, d, a)`: `sglftnFecundity`, for `n` coital acts this month, HIV
/// duration `d`, and the woman's age `a` in months.
pub fn fecundability(p: &Params, n: i64, d: i64, a: i64) -> f64 {
    fecundability_ramped(p, n, d, a, None)
}

/// 7.10 with B2's adolescent ramp (`CONTRACT-v0.2.md` 3.9): the result times
/// `ramp(a, lo, hi)` when `adolescent` is `Some((lo, hi))`; [`fecundability`] otherwise.
pub fn fecundability_ramped(
    p: &Params,
    n: i64,
    d: i64,
    a: i64,
    adolescent: Option<(i64, i64)>,
) -> f64 {
    let n = n.clamp(0, FEC_ACTS);
    let base = FEC_MAX * (1.0 - ((FEC_ACTS - n) * (FEC_ACTS - n - 1)) as f64 / FEC_DIV);
    let h = if d > 0 {
        1.0 - vl_or_one(&p.va, d).powf(p.hf)
    } else {
        1.0
    };
    let ec = 1.0 - p.e;
    let r = if (240..600).contains(&a) {
        let i = (a.div_euclid(60) - 4) as usize; // g = (a div 60) · 5, from 20 to 45
        (MM_M * CT_N[i]) * (p.little_m * CT_V[i]).exp()
    } else if a >= 600 {
        0.0
    } else {
        1.0
    };
    let f = ((base * h) * ec) * r;
    match adolescent {
        Some((lo, hi)) => f * ramp(a, lo, hi),
        None => f,
    }
}

/// 7.11 `miscarriage_prob(d)`: `sglftnConception`; `K` is used as odds.
pub fn miscarriage_prob(p: &Params, d: i64) -> f64 {
    let g0 = p.k / (1.0 + p.k);
    if d == 0 {
        return g0;
    }
    g0 + (1.0 - g0) * (1.0 - (1.0 - va0(p, d).powf(p.hk)))
}

/// 7.12 `logistic(delta, birth)`: `sglftnLogisticProb`, used as a monthly probability.
#[expect(clippy::neg_multiply, reason = "the contract's operations, as written")]
pub fn logistic(p: &Params, delta: i64, birth: bool) -> f64 {
    let (r, t0) = if birth {
        (p.sr, p.st0)
    } else {
        (p.ssr, p.sst0)
    };
    1.0 / (1.0 + ((-1.0 * r) * (delta as f64 - t0)).exp())
}

/// 7.13 `transmission(n, d)` (v0.0): `sglftnTransmissionProb(0, n, d)`, the monthly
/// probability of transmission over `n` coital acts from a partner infected for `d` months.
/// Access passes sex 0 in both directions, so `Tf` is used in both (section 15).
pub fn transmission(p: &Params, n: i64, d: i64) -> f64 {
    transmission_from(p, Sex::Female, n, d)
}

/// `sglftnTransmissionProb(s, n, d)` (`mdlHIVProbabilties.bas:5-29`): as [`transmission`],
/// for an infected partner of sex `s`. The per-act maximum is `Tm` if `s` is male and `Tf`
/// otherwise (`:21`). v0.1 passes the infected partner's real sex (F16, CONTRACT-v0.1.md).
pub fn transmission_from(p: &Params, infected: Sex, n: i64, d: i64) -> f64 {
    if d <= 0 {
        return 0.0;
    }
    let per_act_max = match infected {
        Sex::Male => p.tm,
        Sex::Female => p.tf,
    };
    let ptc = (va(p, d) * per_act_max) * (1.0 - p.b);
    1.0 - (1.0 - ptc).powf(n as f64)
}

/// 7.14 `vertical_prob(d)`: `blnftnVerticalTrans`, for the mother's HIV duration `d`.
pub fn vertical_prob(p: &Params, d: i64) -> f64 {
    if d == 0 {
        return 0.0;
    }
    p.vt_base + (1.0 - p.vt_base) * (1.0 - (1.0 - va0(p, d).powf(p.vt)))
}

/// `father_row(rows, u3)` (`CONTRACT-v0.2.md` 3.6, A6): the position, in `acts` (one
/// woman's `CMP` rows in ascending union ID), of the union credited with a conception, drawn
/// in proportion to each union's acts this month. The first row if there are no acts.
pub fn father_row(acts: &[i64], u3: f64) -> usize {
    let n: i64 = acts.iter().sum();
    if n == 0 {
        return 0;
    }
    let mut c = 0;
    for (i, &k) in acts.iter().enumerate() {
        c += k;
        if u3 * (n as f64) < (c as f64) {
            return i;
        }
    }
    acts.len() - 1 // not reached: u3 < 1
}

/// 7.15 `sex_drive(u)`: `bytftnSexDrive`, 1 to 5.
pub fn sex_drive(u: f64) -> i64 {
    SEX_DRIVE_CUTS
        .iter()
        .position(|&cut| u < cut)
        .map_or(5, |i| i as i64 + 1)
}

/// 7.16 `founder_dob(low, high, u)`: `low + u · (high − low)`, rounded half to even as VBA
/// assigns a double to a Long.
pub fn founder_dob(low: i64, high: i64, u: f64) -> i64 {
    let x = low as f64 + u * (high - low) as f64;
    x.round_ties_even() as i64
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn constants_are_the_contracts_doubles() {
        assert_eq!(ONE_TWELFTH.to_bits(), 0x3FB5_5555_5555_5555);
        assert_eq!(LN2.to_bits(), 0x3FE6_2E42_FEFA_39EF);
    }

    #[test]
    fn helpers() {
        assert_eq!(cyrs(1500), 119);
        assert_eq!(cyrs(1439), 119);
        assert_eq!(cyrs(1427), 118);
        assert_eq!(uidx(10), 0);
        assert_eq!(uidx(119), 21);
        assert_eq!(aidx(0), 0);
        assert_eq!(aidx(1), 1);
        assert_eq!(aidx(4), 1);
        assert_eq!(aidx(5), 2);
        assert_eq!(aidx(49), 10);
    }

    #[test]
    fn sex_drive_cuts() {
        assert_eq!(sex_drive(0.0), 1);
        assert_eq!(sex_drive(0.1056498391), 2);
        assert_eq!(sex_drive(0.8943501609), 5);
        assert_eq!(sex_drive(0.9999), 5);
    }

    #[test]
    fn ramps_and_fathers() {
        assert_eq!(ramp(156, 156, 252), 0.0);
        assert_eq!(ramp(157, 156, 252), 1.0 / 96.0);
        assert_eq!(ramp(204, 156, 252), 0.5);
        assert_eq!(ramp(252, 156, 252), 1.0);
        assert_eq!(ramp(-5, 156, 252), 0.0);
        assert_eq!(father_row(&[0, 0], 0.7), 0);
        assert_eq!(father_row(&[0, 3, 1], 0.0), 1);
        assert_eq!(father_row(&[0, 3, 1], 0.74), 1);
        assert_eq!(father_row(&[0, 3, 1], 0.75), 2);
        assert_eq!(father_row(&[2, 0, 2], 0.5), 2);
    }

    #[test]
    fn founder_dob_rounds_half_to_even() {
        assert_eq!(founder_dob(0, 5, 0.5), 2);
        assert_eq!(founder_dob(0, 7, 0.5), 4);
        assert_eq!(founder_dob(0, 300, 0.0), 0);
    }
}
