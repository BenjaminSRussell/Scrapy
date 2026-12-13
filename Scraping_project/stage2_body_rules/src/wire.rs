//! Wire format for the bin and the golden test. Canonical JSON (sorted keys, compact, non-ASCII escaped).
//!
//! The body crosses as lowercase hex of its bytes (Python's `bytes.hex()`).
use crate::decode_body;
use serde_json::{json, Value};
use std::fmt::Write as _;

/// Canonical text of a response value.
///
/// # Panics
///
/// Never in practice: serialising a `serde_json::Value` cannot fail.
#[must_use]
pub fn canonical(v: &Value) -> String {
    let s = serde_json::to_string(v).expect("json serialises");
    let mut out = String::with_capacity(s.len());
    for c in s.chars() {
        // Python's json.dumps(ensure_ascii=True) escapes everything outside ' ' to '~' (DEL included).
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

/// Bytes from a hex string of even length, either case. `None` for anything else.
#[must_use]
pub fn parse_hex(s: &str) -> Option<Vec<u8>> {
    if !s.len().is_multiple_of(2) || !s.is_ascii() {
        return None;
    }
    (0..s.len())
        .step_by(2)
        .map(|i| u8::from_str_radix(&s[i..i + 2], 16).ok())
        .collect()
}

fn declined(msg: &str) -> Value {
    json!({"ok": false, "value": null, "error": msg})
}

/// The response to one request. Unknown ops and malformed arguments come back as `ok: false`.
#[must_use]
pub fn respond(op: &str, args: &Value) -> Value {
    match op {
        "decode" => {
            let Some(body) = args["body"].as_str().and_then(parse_hex) else {
                return declined("body must be an even-length hex string");
            };
            json!({"ok": true, "value": decode_body(&body), "error": null})
        }
        other => declined(&format!("unknown op {other}")),
    }
}
