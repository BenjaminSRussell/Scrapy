//! Port of datasketch 2.x `MinHashLSH` (default weights 0.5/0.5) used by Stage 3.
//!
//! * `optimal_param` picks `(b, r)` by minimising the weighted false positive and
//!   false negative probabilities. Python integrates with scipy `quad`; here an
//!   adaptive Simpson rule stands in. The parity test compares the chosen `(b, r)`
//!   with datasketch over a threshold grid.
//! * Band `i` is the slice `hashvalues[i*r .. (i+1)*r]`. A query hits when any band
//!   equals a stored band, which is exactly datasketch's bucket lookup.
//! * `FingerprintStore` is the persistence seam (Redis in Python today). `MemoryStore`
//!   is the in-memory implementation used by tests.

use std::collections::{BTreeMap, HashMap, HashSet};

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum LshError {
    /// Threshold outside [0, 1], or too few permutations.
    BadParams(String),
    /// `insert` of a key that already exists.
    DuplicateKey,
    /// Hash value length differs from `num_perm`.
    BadLength { expected: usize, got: usize },
}

#[derive(Debug, Clone, PartialEq)]
pub struct StoreError(pub String);

fn fp_integrand(s: f64, b: f64, r: f64) -> f64 {
    1.0 - (1.0 - s.powf(r)).powf(b)
}

fn fn_integrand(s: f64, b: f64, r: f64) -> f64 {
    1.0 - (1.0 - (1.0 - s.powf(r)).powf(b))
}

fn simpson(a: f64, b: f64, fa: f64, fm: f64, fb: f64) -> f64 {
    (b - a) / 6.0 * (fa + 4.0 * fm + fb)
}

#[allow(clippy::too_many_arguments)]
fn adaptive(
    f: &dyn Fn(f64) -> f64,
    a: f64,
    b: f64,
    fa: f64,
    fm: f64,
    fb: f64,
    whole: f64,
    eps: f64,
    depth: u32,
) -> f64 {
    let m = f64::midpoint(a, b);
    let lm = f64::midpoint(a, m);
    let rm = f64::midpoint(m, b);
    let flm = f(lm);
    let frm = f(rm);
    let left = simpson(a, m, fa, flm, fm);
    let right = simpson(m, b, fm, frm, fb);
    let delta = left + right - whole;
    if depth == 0 || delta.abs() <= 15.0 * eps {
        return left + right + delta / 15.0;
    }
    adaptive(f, a, m, fa, flm, fm, left, eps / 2.0, depth - 1)
        + adaptive(f, m, b, fm, frm, fb, right, eps / 2.0, depth - 1)
}

/// Definite integral of `f` over [a, b] by adaptive Simpson (absolute tolerance 1e-12).
fn integrate(f: &dyn Fn(f64) -> f64, a: f64, b: f64) -> f64 {
    if b <= a {
        return 0.0;
    }
    let fa = f(a);
    let fb = f(b);
    let fm = f(f64::midpoint(a, b));
    let whole = simpson(a, b, fa, fm, fb);
    adaptive(f, a, b, fa, fm, fb, whole, 1e-12, 50)
}

#[must_use]
pub fn false_positive_probability(threshold: f64, b: usize, r: usize) -> f64 {
    let (bf, rf) = (b as f64, r as f64);
    integrate(&|s| fp_integrand(s, bf, rf), 0.0, threshold)
}

#[must_use]
pub fn false_negative_probability(threshold: f64, b: usize, r: usize) -> f64 {
    let (bf, rf) = (b as f64, r as f64);
    integrate(&|s| fn_integrand(s, bf, rf), threshold, 1.0)
}

/// datasketch `_optimal_param`: first `(b, r)` with the smallest weighted error.
#[must_use]
pub fn optimal_param(
    threshold: f64,
    num_perm: usize,
    false_positive_weight: f64,
    false_negative_weight: f64,
) -> (usize, usize) {
    let mut min_error = f64::INFINITY;
    let mut opt = (0, 0);
    for b in 1..=num_perm {
        let max_r = num_perm / b;
        for r in 1..=max_r {
            let fp = false_positive_probability(threshold, b, r);
            let fneg = false_negative_probability(threshold, b, r);
            let error = fp * false_positive_weight + fneg * false_negative_weight;
            if error < min_error {
                min_error = error;
                opt = (b, r);
            }
        }
    }
    opt
}

/// The band index. Keys are stored with their full hash values.
#[derive(Debug, Clone)]
pub struct Lsh {
    pub b: usize,
    pub r: usize,
    num_perm: usize,
    tables: Vec<HashMap<Vec<u64>, HashSet<String>>>,
    hashvalues: HashMap<String, Vec<u64>>,
}

impl Lsh {
    pub fn new(threshold: f64, num_perm: usize) -> Result<Self, LshError> {
        if !(0.0..=1.0).contains(&threshold) {
            return Err(LshError::BadParams(
                "threshold must be in [0.0, 1.0]".into(),
            ));
        }
        if num_perm < 2 {
            return Err(LshError::BadParams("Too few permutation functions".into()));
        }
        let (b, r) = optimal_param(threshold, num_perm, 0.5, 0.5);
        if b < 2 {
            return Err(LshError::BadParams(
                "The number of bands are too small (b < 2)".into(),
            ));
        }
        Ok(Self {
            b,
            r,
            num_perm,
            tables: vec![HashMap::new(); b],
            hashvalues: HashMap::new(),
        })
    }

    #[must_use]
    pub fn len(&self) -> usize {
        self.hashvalues.len()
    }

    #[must_use]
    pub fn is_empty(&self) -> bool {
        self.hashvalues.is_empty()
    }

    fn check_len(&self, hv: &[u64]) -> Result<(), LshError> {
        if hv.len() != self.num_perm {
            return Err(LshError::BadLength {
                expected: self.num_perm,
                got: hv.len(),
            });
        }
        Ok(())
    }

    /// Keys sharing at least one band with `hv`, sorted.
    pub fn query(&self, hv: &[u64]) -> Result<Vec<String>, LshError> {
        self.check_len(hv)?;
        let mut found: HashSet<&String> = HashSet::new();
        for (i, table) in self.tables.iter().enumerate() {
            let band = &hv[i * self.r..(i + 1) * self.r];
            if let Some(keys) = table.get(band) {
                found.extend(keys.iter());
            }
        }
        let mut out: Vec<String> = found.into_iter().cloned().collect();
        out.sort();
        Ok(out)
    }

    pub fn is_similar(&self, hv: &[u64]) -> Result<bool, LshError> {
        Ok(!self.query(hv)?.is_empty())
    }

    pub fn insert(&mut self, key: &str, hv: &[u64]) -> Result<(), LshError> {
        self.check_len(hv)?;
        if self.hashvalues.contains_key(key) {
            return Err(LshError::DuplicateKey);
        }
        for i in 0..self.b {
            let band = hv[i * self.r..(i + 1) * self.r].to_vec();
            self.tables[i]
                .entry(band)
                .or_default()
                .insert(key.to_string());
        }
        self.hashvalues.insert(key.to_string(), hv.to_vec());
        Ok(())
    }
}

/// Persistence seam for fingerprints. Redis (hash of key -> hash values) is the
/// production implementation; it lives in Python and is not part of this crate.
pub trait FingerprintStore {
    fn load_all(&mut self) -> Result<Vec<(String, Vec<u64>)>, StoreError>;
    fn put(&mut self, key: &str, hashvalues: &[u64]) -> Result<(), StoreError>;
}

/// In-memory store for tests. `fail_puts` simulates a Redis outage on write.
#[derive(Debug, Default, Clone)]
pub struct MemoryStore {
    pub rows: BTreeMap<String, Vec<u64>>,
    pub fail_puts: bool,
}

impl FingerprintStore for MemoryStore {
    fn load_all(&mut self) -> Result<Vec<(String, Vec<u64>)>, StoreError> {
        Ok(self
            .rows
            .iter()
            .map(|(k, v)| (k.clone(), v.clone()))
            .collect())
    }

    fn put(&mut self, key: &str, hashvalues: &[u64]) -> Result<(), StoreError> {
        if self.fail_puts {
            return Err(StoreError("put failed".into()));
        }
        self.rows.insert(key.to_string(), hashvalues.to_vec());
        Ok(())
    }
}

/// Stage 3 dedup index: LSH plus persistence, as `FingerprintStore` in `stage3_worker.py`.
pub struct FingerprintIndex<S: FingerprintStore> {
    lsh: Lsh,
    store: S,
    /// Rows from the store that the LSH refused on load (bad length or key).
    pub bad_on_load: usize,
    /// Successful inserts whose `put` failed (kept in memory only).
    pub persist_failures: usize,
}

impl<S: FingerprintStore> FingerprintIndex<S> {
    pub fn open(threshold: f64, num_perm: usize, mut store: S) -> Result<Self, LshError> {
        let mut lsh = Lsh::new(threshold, num_perm)?;
        let mut bad = 0;
        if let Ok(rows) = store.load_all() {
            for (key, hv) in rows {
                if lsh.insert(&key, &hv).is_err() {
                    bad += 1;
                }
            }
        }
        Ok(Self {
            lsh,
            store,
            bad_on_load: bad,
            persist_failures: 0,
        })
    }

    pub fn lsh(&self) -> &Lsh {
        &self.lsh
    }

    /// `is_similar`: any stored fingerprint shares a band. Errors count as not similar.
    pub fn is_similar(&self, hv: &[u64]) -> bool {
        self.lsh.is_similar(hv).unwrap_or(false)
    }

    /// `add`: false when the LSH refuses the key (duplicate or bad length), like
    /// `stage3_worker.py`'s `except ValueError: return False`.
    pub fn add(&mut self, key: &str, hv: &[u64]) -> bool {
        if self.lsh.insert(key, hv).is_err() {
            return false;
        }
        if self.store.put(key, hv).is_err() {
            self.persist_failures += 1;
        }
        true
    }

    pub fn store(&self) -> &S {
        &self.store
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn optimal_param_default_threshold() {
        // Values from datasketch 2.0: MinHashLSH(threshold, 128).b / .r (see the Python parity test).
        assert_eq!(optimal_param(0.5, 128, 0.5, 0.5), (25, 5));
        assert_eq!(optimal_param(0.9, 128, 0.5, 0.5), (5, 25));
    }

    #[test]
    fn rejects_bad_threshold_and_perm() {
        assert!(Lsh::new(1.5, 128).is_err());
        assert!(Lsh::new(0.5, 1).is_err());
    }

    #[test]
    fn band_equality_hits_and_misses() {
        let mut lsh = Lsh::new(0.5, 128).unwrap();
        let hv: Vec<u64> = (0..128).collect();
        lsh.insert("a", &hv).unwrap();
        assert!(lsh.is_similar(&hv).unwrap());
        let mut other: Vec<u64> = (1000..1128).collect();
        assert!(!lsh.is_similar(&other).unwrap());
        // Make the first band equal to the stored one: a hit.
        other[..lsh.r].copy_from_slice(&hv[..lsh.r]);
        assert!(lsh.is_similar(&other).unwrap());
        assert_eq!(lsh.insert("a", &hv), Err(LshError::DuplicateKey));
        assert_eq!(
            lsh.insert("b", &hv[..5]),
            Err(LshError::BadLength {
                expected: 128,
                got: 5
            })
        );
    }

    #[test]
    fn index_add_and_persist() {
        let hv: Vec<u64> = (0..128).collect();
        let mut idx = FingerprintIndex::open(0.5, 128, MemoryStore::default()).unwrap();
        assert!(idx.add("u1", &hv));
        assert!(!idx.add("u1", &hv));
        assert!(idx.is_similar(&hv));
        assert_eq!(idx.store().rows.len(), 1);
    }

    #[test]
    fn index_counts_persist_failures_and_loads_rows() {
        let hv: Vec<u64> = (0..128).collect();
        let mut store = MemoryStore::default();
        store.rows.insert("old".into(), hv.clone());
        store.rows.insert("short".into(), vec![1, 2, 3]);
        let idx = FingerprintIndex::open(0.5, 128, store).unwrap();
        assert_eq!(idx.bad_on_load, 1);
        assert!(idx.is_similar(&hv));

        let mut failing = MemoryStore {
            fail_puts: true,
            ..Default::default()
        };
        failing.rows.clear();
        let mut idx2 = FingerprintIndex::open(0.5, 128, failing).unwrap();
        assert!(idx2.add("x", &hv));
        assert_eq!(idx2.persist_failures, 1);
    }
}
