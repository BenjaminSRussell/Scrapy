//! Pure rules from src/utils/redis.py.
//!
//! * `site_id_ok`: the site/tenant id pattern ``^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$`` (fullmatch). Python keeps the
//!   strip and the env fallbacks; the caller passes the candidate. ASCII only: non-ASCII input is declined by
//!   the wire layer and goes to Python.
//! * `seen_set_key`: ``site:{site}:{prefix}:urls`` once the prefix has no CR, LF or NUL.
//! * `circuit_keys`: the sha256 digest of ``name NUL host`` as lowercase hex, state and failure-counter keys.
//! * `shed_or_block`: the choice made after the watermark is exceeded (shed when the mode is shed and the item is
//!   low priority, or when the queue already exhausted its block budget; otherwise block).
pub mod wire;

use sha2::{Digest, Sha256};

#[must_use]
pub fn site_id_ok(candidate: &str) -> bool {
    let bytes = candidate.as_bytes();
    if bytes.is_empty() || bytes.len() > 128 {
        return false;
    }
    if !bytes[0].is_ascii_alphanumeric() {
        return false;
    }
    bytes[1..]
        .iter()
        .all(|b| b.is_ascii_alphanumeric() || *b == b'.' || *b == b'_' || *b == b'-')
}

pub fn seen_set_key(site: &str, prefix: &str) -> Result<String, &'static str> {
    if prefix.chars().any(|c| c == '\r' || c == '\n' || c == '\0') {
        return Err("bad_prefix");
    }
    Ok(format!("site:{site}:{prefix}:urls"))
}

#[must_use]
pub fn circuit_keys(name: &str, host: &str) -> (String, String) {
    let mut hasher = Sha256::new();
    hasher.update(name.as_bytes());
    hasher.update([0u8]);
    hasher.update(host.as_bytes());
    let digest: String = hasher
        .finalize()
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect();
    (format!("cbstate:{digest}"), format!("cbfail:{digest}"))
}

#[must_use]
pub fn shed_or_block(shed_mode: bool, low_priority: bool, exhausted: bool) -> &'static str {
    if (shed_mode && low_priority) || exhausted {
        "shed"
    } else {
        "block"
    }
}
