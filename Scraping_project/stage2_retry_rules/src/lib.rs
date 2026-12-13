//! Pure rules from `src/stage2/stage2_worker.py`.
//!
//! * `parse_retry_after`: `max(0.0, float(value.strip()))`, None when `float()` would raise. Python's `float()`
//!   accepts underscores and non-ASCII digits, which Rust does not; the wire layer declines those inputs.
//! * `classify_error`: the message checks of `_is_terminal_error` in order (exact terminal messages, the ssrf
//!   prefix, the soft-ban prefix), returning "terminal", "soft" or "other".
//! * `code_terminal`: `400 <= code < 500 and code not in (408, 429)`.
pub mod wire;

/// Python `str.strip()` for ASCII input (the whitespace set of `str.isspace` below U+0080).
fn py_strip(s: &str) -> &str {
    s.trim_matches(|c: char| {
        matches!(
            c,
            ' ' | '\t' | '\n' | '\r' | '\x0b' | '\x0c' | '\x1c' | '\x1d' | '\x1e' | '\x1f'
        )
    })
}

/// `max(0.0, v)`: Python returns the first argument unless the second is strictly greater, so NaN gives 0.0.
#[must_use]
pub fn parse_retry_after(value: &str) -> Option<f64> {
    let t = py_strip(value);
    let v: f64 = t.parse().ok()?;
    Some(if v > 0.0 { v } else { 0.0 })
}

#[must_use]
pub fn classify_error(exact: Option<&str>, text: &str, soft_prefix: &str) -> &'static str {
    if matches!(exact, Some("invalid_url" | "robots_disallowed")) {
        return "terminal";
    }
    if text.starts_with("ssrf_blocked:") {
        return "terminal";
    }
    if text.starts_with(soft_prefix) {
        return "soft";
    }
    "other"
}

#[must_use]
pub fn code_terminal(code: i64) -> bool {
    (400..500).contains(&code) && code != 408 && code != 429
}
