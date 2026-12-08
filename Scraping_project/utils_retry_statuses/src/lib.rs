//! Port of `ensure_retryable_statuses` (no fallback) in src/utils/retry.py: the parsed codes, or the
//! default set when none are given, plus the required 429 and 503. Output is sorted and unique.
pub mod wire;

use std::collections::BTreeSet;

pub const DEFAULT_STATUSES: [i64; 8] = [500, 502, 503, 504, 522, 524, 408, 429];
pub const REQUIRED_STATUSES: [i64; 2] = [429, 503];

#[must_use]
pub fn ensure_statuses(codes: Option<&[i64]>) -> Vec<i64> {
    let mut set: BTreeSet<i64> = match codes {
        Some(c) if !c.is_empty() => c.iter().copied().collect(),
        _ => DEFAULT_STATUSES.iter().copied().collect(),
    };
    set.extend(REQUIRED_STATUSES);
    set.into_iter().collect()
}
