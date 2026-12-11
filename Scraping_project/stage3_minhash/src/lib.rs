//! Bit-exact port of datasketch 2.x `MinHash(num_perm, scheme="legacy")`.
//!
//! Stage 3 stores fingerprints (comma separated u64 hash values) in Redis, so
//! the Rust implementation must produce identical values to the Python one:
//! * permutations come from numpy `RandomState(1)` (MT19937, `init_genrand`),
//!   `randint(1, p, uint64)` for `a` and `randint(0, p, uint64)` for `b`,
//!   interleaved, with `p = 2^61 - 1`;
//! * item hash is the first 4 bytes of SHA1, little endian;
//! * `phv = ((a * hv + b) mod 2^64 mod p) & (2^32 - 1)`, running minimum.

use sha1::{Digest, Sha1};

pub mod lsh;

pub const MERSENNE_PRIME: u64 = (1 << 61) - 1;
pub const MAX_HASH: u64 = (1 << 32) - 1;
pub const DEFAULT_SEED: u32 = 1;
/// Stage 3 hashes at most this many lowercase whitespace tokens.
pub const MAX_WORDS: usize = 1000;

struct Mt19937 {
    mt: [u32; 624],
    idx: usize,
}

impl Mt19937 {
    fn new(seed: u32) -> Self {
        let mut mt = [0u32; 624];
        mt[0] = seed;
        for i in 1..624 {
            mt[i] = 1812433253u32
                .wrapping_mul(mt[i - 1] ^ (mt[i - 1] >> 30))
                .wrapping_add(i as u32);
        }
        Mt19937 { mt, idx: 624 }
    }

    fn twist(&mut self) {
        for i in 0..624 {
            let y = (self.mt[i] & 0x8000_0000) | (self.mt[(i + 1) % 624] & 0x7fff_ffff);
            let mut v = self.mt[(i + 397) % 624] ^ (y >> 1);
            if y & 1 != 0 {
                v ^= 0x9908_b0df;
            }
            self.mt[i] = v;
        }
        self.idx = 0;
    }

    fn next_u32(&mut self) -> u32 {
        if self.idx >= 624 {
            self.twist();
        }
        let mut y = self.mt[self.idx];
        self.idx += 1;
        y ^= y >> 11;
        y ^= (y << 7) & 0x9d2c_5680;
        y ^= (y << 15) & 0xefc6_0000;
        y ^= y >> 18;
        y
    }

    fn next_u64(&mut self) -> u64 {
        let hi = u64::from(self.next_u32());
        let lo = u64::from(self.next_u32());
        (hi << 32) | lo
    }

    /// numpy legacy `randint(low, high, dtype=uint64)` (masked rejection).
    fn randint(&mut self, low: u64, high: u64) -> u64 {
        let rng = high - 1 - low;
        if rng == 0 {
            return low;
        }
        let mut mask = rng;
        mask |= mask >> 1;
        mask |= mask >> 2;
        mask |= mask >> 4;
        mask |= mask >> 8;
        mask |= mask >> 16;
        mask |= mask >> 32;
        if rng <= 0xFFFF_FFFF {
            loop {
                let v = u64::from(self.next_u32()) & mask;
                if v <= rng {
                    return low + v;
                }
            }
        }
        loop {
            let v = self.next_u64() & mask;
            if v <= rng {
                return low + v;
            }
        }
    }
}

/// `(a, b)` permutation parameters, in datasketch order.
#[must_use]
pub fn permutations(num_perm: usize, seed: u32) -> Vec<(u64, u64)> {
    let mut gen = Mt19937::new(seed);
    (0..num_perm)
        .map(|_| {
            let a = gen.randint(1, MERSENNE_PRIME);
            let b = gen.randint(0, MERSENNE_PRIME);
            (a, b)
        })
        .collect()
}

#[must_use]
pub fn sha1_hash32(data: &[u8]) -> u64 {
    let d = Sha1::digest(data);
    u64::from(u32::from_le_bytes([d[0], d[1], d[2], d[3]]))
}

pub struct MinHash {
    perms: Vec<(u64, u64)>,
    pub hashvalues: Vec<u64>,
}

impl MinHash {
    #[must_use]
    pub fn new(num_perm: usize, seed: u32) -> Self {
        MinHash {
            perms: permutations(num_perm, seed),
            hashvalues: vec![MAX_HASH; num_perm],
        }
    }

    pub fn update(&mut self, item: &[u8]) {
        let hv = sha1_hash32(item);
        for (slot, &(a, b)) in self.hashvalues.iter_mut().zip(&self.perms) {
            let phv = (a.wrapping_mul(hv).wrapping_add(b) % MERSENNE_PRIME) & MAX_HASH;
            if phv < *slot {
                *slot = phv;
            }
        }
    }

    #[must_use]
    pub fn jaccard(&self, other: &MinHash) -> f64 {
        let eq = self
            .hashvalues
            .iter()
            .zip(&other.hashvalues)
            .filter(|(x, y)| x == y)
            .count();
        eq as f64 / self.hashvalues.len() as f64
    }

    /// Redis payload format used by `stage3_worker._encode_hashvalues`.
    #[must_use]
    pub fn encode(&self) -> String {
        self.hashvalues
            .iter()
            .map(std::string::ToString::to_string)
            .collect::<Vec<_>>()
            .join(",")
    }
}

/// Mirror of `stage3_worker._minhash_for_text`.
///
/// Python `str.lower().split()` splits on Unicode whitespace; `char::is_whitespace`
/// plus the ASCII separators 0x1c-0x1f (which Python also treats as whitespace)
/// matches it. Lowercasing uses Rust's Unicode `to_lowercase`.
#[must_use]
pub fn minhash_for_text(text: &str, num_perm: usize) -> MinHash {
    let lowered = text.to_lowercase();
    let mut m = MinHash::new(num_perm, DEFAULT_SEED);
    for w in lowered
        .split(|c: char| c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c))
        .filter(|w| !w.is_empty())
        .take(MAX_WORDS)
    {
        m.update(w.as_bytes());
    }
    m
}
