//! Port of `parse_bool` in `src/utils/feature_flags.py` (#304). Python's `str.strip()` / `str.lower()`
//! are reproduced; `py_isspace` mirrors `str.isspace()`. The warning log for an unrecognised value
//! stays in Python: this port returns the default silently.
pub mod wire;
use serde_json::Value;

#[must_use]
pub fn py_isspace(c: char) -> bool {
    c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c)
}

/// `parse_bool(value, default)`: bools as is, integers by non-zero, known words, else `default`.
/// Floats and null are not in the word sets, so they give `default` (Python `str(1.0)` = "1.0").
pub fn parse_bool(value: &Value, default: bool) -> bool {
    match value {
        Value::Bool(b) => *b,
        Value::Number(n) => match (n.as_i64(), n.as_u64()) {
            (Some(i), _) => i != 0,
            (None, Some(u)) => u != 0,
            _ => default,
        },
        Value::String(s) => match s.trim_matches(py_isspace).to_lowercase().as_str() {
            "1" | "true" | "yes" | "on" => true,
            "0" | "false" | "no" | "off" => false,
            _ => default,
        },
        _ => default,
    }
}
