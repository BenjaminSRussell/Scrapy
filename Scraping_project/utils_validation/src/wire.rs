//! Wire format shared by the `utils_validation` binary and the golden test.
//! Responses are `{"ok","value","error"}`, canonical: sorted keys, compact, non-ASCII escaped as
//! lowercase `\uXXXX` (Python `json.dumps(..., sort_keys=True, separators=(",", ":"))`).
use crate::{is_safe_filename, sanitize_text};
use serde_json::{json, Value};
use std::fmt::Write as _;

#[must_use]
pub fn canonical(v: &Value) -> String {
    let s = serde_json::to_string(v).expect("json serialises");
    let mut out = String::with_capacity(s.len());
    for c in s.chars() {
        if (' '..='~').contains(&c) {
            out.push(c);
        } else {
            let mut units = [0u16; 2];
            for u in c.encode_utf16(&mut units) {
                let _ = write!(out, "{}u{:04x}", char::from(92u8), u);
            }
        }
    }
    out
}

pub fn handle(op: &str, a: &Value) -> Result<Value, String> {
    match op {
        "sanitize_text" => Ok(json!(sanitize_text(
            a["text"].as_str(),
            a["max_length"].as_i64()
        ))),
        "is_safe_filename" => Ok(json!(is_safe_filename(a["filename"].as_str()))),
        other => Err(format!("unknown op {other}")),
    }
}

#[must_use]
pub fn respond(op: &str, args: &Value) -> Value {
    match handle(op, args) {
        Ok(v) => json!({"ok": true, "value": v, "error": null}),
        Err(msg) => json!({"ok": false, "value": null, "error": msg}),
    }
}
