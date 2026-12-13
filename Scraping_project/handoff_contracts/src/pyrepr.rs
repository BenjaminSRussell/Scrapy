//! Python `repr()` for the values that appear in error messages, and JSON output that matches
//! `json.dumps(obj, sort_keys=True, separators=(",", ":"))` (ASCII escaped).
use serde_json::Value;
use std::fmt::Write as _;

pub fn repr(v: &Value) -> String {
    match v {
        Value::Null => "None".to_string(),
        Value::Bool(true) => "True".to_string(),
        Value::Bool(false) => "False".to_string(),
        Value::Number(n) => n.to_string(),
        Value::String(s) => repr_str(s),
        Value::Array(items) => format!(
            "[{}]",
            items.iter().map(repr).collect::<Vec<_>>().join(", ")
        ),
        Value::Object(_) => "{...}".to_string(),
    }
}

/// Python `repr(str)`: single quotes, or double quotes when the text has a single quote.
#[must_use]
pub fn repr_str(s: &str) -> String {
    if s.contains('\'') && !s.contains('"') {
        format!("\"{s}\"")
    } else {
        format!("'{}'", s.replace('\'', "\\'"))
    }
}

/// Python list repr of a sorted list of names: `['a', 'b']`.
#[must_use]
pub fn list_repr(names: &[String]) -> String {
    format!(
        "[{}]",
        names
            .iter()
            .map(|n| repr_str(n))
            .collect::<Vec<_>>()
            .join(", ")
    )
}

/// Compact JSON with sorted keys and non-ASCII escaped as `\uXXXX` (Python `ensure_ascii=True`).
#[must_use]
pub fn canonical(v: &Value) -> String {
    ascii_escape(&serde_json::to_string(v).expect("json serialises"))
}

/// Pretty JSON with 2-space indent and sorted keys, as `json.dumps(indent=2, sort_keys=True)`.
#[must_use]
pub fn canonical_pretty(v: &Value) -> String {
    ascii_escape(&serde_json::to_string_pretty(v).expect("json serialises"))
}

fn ascii_escape(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    for c in s.chars() {
        if c.is_ascii() {
            out.push(c);
        } else {
            let mut units = [0u16; 2];
            for unit in c.encode_utf16(&mut units) {
                let _ = write!(out, "\\u{unit:04x}");
            }
        }
    }
    out
}
