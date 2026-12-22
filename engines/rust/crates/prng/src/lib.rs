//! The workspace's pseudo-random numbers.
//!
//! - [`Rng`]: xoshiro256** 1.0 seeded by SplitMix64, the generator of the SPEHS contract
//!   (`engines/CONTRACT-v0.2.md`, section 3). The engine re-exports it unchanged.
//! - [`poisson`]: Poisson draws, by inversion for small means and by transformed rejection
//!   (PTRS) for large ones.
//! - [`stream_seeds`]: one seed per replicate, derived from a run seed.

/// 2^-53 (`0x1.0p-53`), the spacing of the doubles [`Rng::uniform`] returns.
const TWO_POW_M53: f64 = f64::from_bits(0x3CA0_0000_0000_0000);

/// The one generator of a run: xoshiro256** 1.0 (Blackman and Vigna), its 256-bit state seeded
/// from the 64-bit run seed by four successive SplitMix64 outputs (contract 3.1).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Rng {
    s: [u64; 4],
    draws: u64,
}

/// The SplitMix64 sequence from `seed`: each call advances the state and returns one output.
fn splitmix64(x: &mut u64) -> u64 {
    *x = x.wrapping_add(0x9E37_79B9_7F4A_7C15);
    let mut z = *x;
    z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
    z ^ (z >> 31)
}

impl Rng {
    /// A fresh generator for `seed` (any value `0 ≤ seed < 2^64`).
    pub fn new(seed: u64) -> Rng {
        let mut x = seed;
        let s = [
            splitmix64(&mut x),
            splitmix64(&mut x),
            splitmix64(&mut x),
            splitmix64(&mut x),
        ];
        Rng { s, draws: 0 }
    }

    /// The next 64-bit output (`next()` in the contract). Counts one draw.
    #[inline]
    pub fn next_u64(&mut self) -> u64 {
        let s = &mut self.s;
        let result = s[1].wrapping_mul(5).rotate_left(7).wrapping_mul(9);
        let t = s[1] << 17;
        s[2] ^= s[0];
        s[3] ^= s[1];
        s[1] ^= s[2];
        s[0] ^= s[3];
        s[2] ^= t;
        s[3] = s[3].rotate_left(45);
        self.draws += 1;
        result
    }

    /// The next double in `[0, 1)`: `(next() >> 11) · 2^-53`, exact.
    #[inline]
    pub fn uniform(&mut self) -> f64 {
        uniform_from_raw(self.next_u64())
    }

    /// The number of calls to `next()` so far (seeding is not counted).
    pub fn draws(&self) -> u64 {
        self.draws
    }

    /// The four state words, `s[0]` to `s[3]`.
    pub fn state(&self) -> [u64; 4] {
        self.s
    }
}

/// The `uniform()` value of a raw `next()` output.
#[inline]
pub fn uniform_from_raw(raw: u64) -> f64 {
    (raw >> 11) as f64 * TWO_POW_M53
}

/// `k` seeds for independent replicates of a run with seed `seed`: the first `k` outputs of the
/// SplitMix64 sequence from `seed`. Each replicate's [`Rng::new`] then seeds xoshiro256** from its
/// own seed, so replicate `i` is the same whatever `k` is.
pub fn stream_seeds(seed: u64, k: usize) -> Vec<u64> {
    let mut x = seed;
    (0..k).map(|_| splitmix64(&mut x)).collect()
}

/// Below this mean, [`poisson`] inverts the distribution function; at or above it, it uses PTRS.
const PTRS_FROM: f64 = 10.0;

/// A Poisson draw with mean `mean` (0 when `mean` is not positive).
///
/// - `mean < 10`: inversion by sequential search, one uniform per draw: the smallest `k` with
///   `u < P(X ≤ k)`.
/// - `mean ≥ 2^53` (infinity included): the mean itself, as far as a `u64` goes.
/// - `mean ≥ 10`: Hörmann's transformed rejection with squeeze (PTRS; Hörmann 1993, "The
///   transformed rejection method for generating Poisson random variables", Insurance:
///   Mathematics and Economics 12, 39–45), two uniforms per trial.
pub fn poisson(rng: &mut Rng, mean: f64) -> u64 {
    if mean.is_nan() || mean <= 0.0 {
        return 0;
    }
    // a double holds no whole number beyond 2^53 exactly, and here the spread is below one part
    // in 10^7 of the mean; an infinite mean gives `u64::MAX`
    if mean >= 9_007_199_254_740_992.0 {
        return mean as u64;
    }
    if mean < PTRS_FROM {
        let u = rng.uniform();
        let mut k = 0u64;
        let mut p = (-mean).exp();
        let mut cdf = p;
        // `p > 0` stops the search when rounding leaves the sum just below u (u near 1)
        while u >= cdf && p > 0.0 {
            k += 1;
            p *= mean / k as f64;
            cdf += p;
        }
        return k;
    }
    let slam = mean.sqrt();
    let loglam = mean.ln();
    let b = 0.931 + 2.53 * slam;
    let a = -0.059 + 0.02483 * b;
    let invalpha = 1.1239 + 1.1328 / (b - 3.4);
    let vr = 0.9277 - 3.6224 / (b - 2.0);
    loop {
        let u = rng.uniform() - 0.5;
        let v = rng.uniform();
        let us = 0.5 - u.abs();
        let k = ((2.0 * a / us + b) * u + mean + 0.43).floor();
        if us >= 0.07 && v <= vr {
            return k as u64;
        }
        if k < 0.0 || (us < 0.013 && v > us) {
            continue;
        }
        if v.ln() + invalpha.ln() - (a / (us * us) + b).ln() <= -mean + k * loglam - ln_factorial(k)
        {
            return k as u64;
        }
    }
}

/// ln(k!) for a whole number `k ≥ 0`: a sum of logarithms below 20, the Stirling series above.
pub fn ln_factorial(k: f64) -> f64 {
    if k < 20.0 {
        return (2..=k as u64).map(|i| (i as f64).ln()).sum();
    }
    // ln Γ(x) for x = k + 1 by the Stirling series, terms B_2j / (2j (2j − 1) x^(2j − 1))
    const C: [f64; 6] = [
        1.0 / 12.0,
        -1.0 / 360.0,
        1.0 / 1260.0,
        -1.0 / 1680.0,
        1.0 / 1188.0,
        -691.0 / 360_360.0,
    ];
    let x = k + 1.0;
    let x2 = 1.0 / (x * x);
    let series = C.iter().rev().fold(0.0, |acc, c| acc * x2 + c) / x;
    (x - 0.5) * x.ln() - x + 0.5 * (2.0 * std::f64::consts::PI).ln() + series
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn seed_one_state_and_first_draw() {
        let mut g = Rng::new(1);
        assert_eq!(
            g.state(),
            [
                0x910a_2dec_8902_5cc1,
                0xbeeb_8da1_658e_ec67,
                0xf893_a2ee_fb32_555e,
                0x71c1_8690_ee42_c90b
            ]
        );
        assert_eq!(g.next_u64(), 0xb3f2_af6d_0fc7_10c5);
        assert_eq!(g.draws(), 1);
    }

    #[test]
    fn uniform_is_exact_and_below_one() {
        assert_eq!(uniform_from_raw(u64::MAX), 1.0 - TWO_POW_M53);
        assert_eq!(uniform_from_raw(0), 0.0);
        assert_eq!(uniform_from_raw(1 << 11), TWO_POW_M53);
    }

    #[test]
    fn stream_seeds_are_the_splitmix_outputs() {
        // Rng::new(1) is seeded by the first four of these, so they are its state
        let s = stream_seeds(1, 4);
        assert_eq!(s, Rng::new(1).state().to_vec());
        assert_eq!(stream_seeds(1, 2), s[..2].to_vec());
    }

    #[test]
    fn ln_factorial_matches_sums() {
        for k in [0u64, 1, 2, 5, 19, 20, 21, 50, 170, 1000] {
            let exact: f64 = (2..=k).map(|i| (i as f64).ln()).sum();
            let got = ln_factorial(k as f64);
            assert!(
                (got - exact).abs() <= 1e-12 * exact.max(1.0),
                "k {k}: {got} vs {exact}"
            );
        }
    }

    /// Mean and variance of many draws against the Poisson mean, and the frequencies of the
    /// first values against the probabilities (a chi-square with a generous bound).
    #[test]
    fn poisson_moments_and_frequencies() {
        let mut g = Rng::new(20_261_203);
        let draws = 200_000usize;
        for mean in [0.05, 0.75, 3.0, 9.99, 10.0, 25.0, 400.0] {
            let xs: Vec<f64> = (0..draws).map(|_| poisson(&mut g, mean) as f64).collect();
            let m = xs.iter().sum::<f64>() / draws as f64;
            let v = xs.iter().map(|x| (x - m) * (x - m)).sum::<f64>() / (draws - 1) as f64;
            let z_mean = (m - mean) / (mean / draws as f64).sqrt();
            assert!(
                z_mean.abs() < 4.5,
                "mean {mean}: sample mean {m}, z {z_mean}"
            );
            // the variance of the sample variance is about (2 λ² + λ) / N for a Poisson
            let z_var = (v - mean) / ((2.0 * mean * mean + mean) / draws as f64).sqrt();
            assert!(
                z_var.abs() < 4.5,
                "mean {mean}: sample variance {v}, z {z_var}"
            );
            // chi-square over values with expected count at least 50, the rest pooled
            let mut chi2 = 0.0;
            let mut cells = 0;
            let mut pooled_obs = draws as f64;
            let mut pooled_exp = draws as f64;
            for k in 0..(mean + 10.0 * mean.sqrt() + 10.0) as u64 {
                let p = (-mean + k as f64 * mean.ln() - ln_factorial(k as f64)).exp();
                let e = p * draws as f64;
                if e < 50.0 {
                    continue;
                }
                let o = xs.iter().filter(|&&x| x == k as f64).count() as f64;
                chi2 += (o - e) * (o - e) / e;
                cells += 1;
                pooled_obs -= o;
                pooled_exp -= e;
            }
            if pooled_exp >= 50.0 {
                chi2 += (pooled_obs - pooled_exp).powi(2) / pooled_exp;
                cells += 1;
            }
            // chi-square with `cells - 1` degrees of freedom: mean d, s.d. sqrt(2 d)
            let df = (cells - 1) as f64;
            assert!(
                chi2 < df + 6.0 * (2.0 * df).sqrt() + 10.0,
                "mean {mean}: chi2 {chi2} on {df} df"
            );
        }
    }

    #[test]
    fn poisson_of_nonpositive_mean_is_zero_and_draws_nothing() {
        let mut g = Rng::new(3);
        assert_eq!(poisson(&mut g, 0.0), 0);
        assert_eq!(poisson(&mut g, -1.0), 0);
        assert_eq!(poisson(&mut g, f64::NAN), 0);
        assert_eq!(g.draws(), 0);
    }
}
