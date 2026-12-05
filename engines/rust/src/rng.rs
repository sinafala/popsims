//! Random numbers (contract section 3): xoshiro256** 1.0, seeded by SplitMix64.

// The generator itself lives in the workspace's `prng` crate (moved there unchanged, so the
// teaching app's crates share it); the engine re-exports it.
pub use prng::{Rng, uniform_from_raw};

/// A shuffle of a set of IDs (contract 3.4): one key per ID, drawn in ascending ID; then the IDs
/// sorted by (key, ID).
///
/// Sorting on `next() >> 11` gives the same order as sorting on `uniform()`, since the conversion
/// to a double is exact and increasing. The simulation shuffles its pools the same way.
pub fn shuffle(rng: &mut Rng, ids: &[i64]) -> Vec<i64> {
    let mut ascending = ids.to_vec();
    ascending.sort_unstable();
    let mut keyed: Vec<(u64, i64)> = ascending
        .into_iter()
        .map(|id| (rng.next_u64() >> 11, id))
        .collect();
    keyed.sort_unstable();
    keyed.into_iter().map(|(_, id)| id).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn shuffle_vector() {
        let mut g = Rng::new(1);
        assert_eq!(shuffle(&mut g, &[20, 3, 11, 7, 25]), vec![20, 7, 11, 25, 3]);
    }
}
