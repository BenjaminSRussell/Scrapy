//! Claim token choice of `stage2_claim_key` (`src/stage2/stage2_worker.py`).
//!
//! The token is the stripped `url_hash` when that is non-empty, else the URL unchanged. Python's `str.strip()` on
//! non-ASCII input is not reproduced here; the wire layer declines that case.
pub mod wire;

/// Python `str.strip()` for ASCII input.
fn py_strip(s: &str) -> &str {
    s.trim_matches(|c: char| {
        matches!(
            c,
            ' ' | '\t' | '\n' | '\r' | '\x0b' | '\x0c' | '\x1c' | '\x1d' | '\x1e' | '\x1f'
        )
    })
}

#[must_use]
pub fn claim_token(url: &str, url_hash: Option<&str>) -> String {
    match url_hash {
        Some(h) => {
            let t = py_strip(h);
            if t.is_empty() {
                url.to_string()
            } else {
                t.to_string()
            }
        }
        None => url.to_string(),
    }
}
