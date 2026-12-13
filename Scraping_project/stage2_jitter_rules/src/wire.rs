//! Wire format for the bin and the golden test. Canonical JSON (sorted keys, compact, non-ASCII escaped).
//!
//! Floats cross as 16 lowercase hex digits of their IEEE-754 bit pattern (the convention of the other ports).
use crate::jittered_idle_seconds;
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

/// Decode 16 lowercase hex digits to an f64 bit pattern. `None` for anything else.
#[must_use]
pub fn parse_f64(s: &str) -> Option<f64> {
    if s.len() != 16 || !s.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f')) {
        return None;
    }
    u64::from_str_radix(s, 16).ok().map(f64::from_bits)
}

/// Encode an f64 as 16 lowercase hex digits of its bit pattern.
#[must_use]
pub fn format_f64(x: f64) -> String {
    format!("{:016x}", x.to_bits())
}

fn declined(msg: &str) -> Value {
    json!({"ok": false, "value": null, "error": msg})
}

/// The response to one request. Unknown ops and malformed arguments come back as `ok: false`.
#[must_use]
pub fn respond(op: &str, args: &Value) -> Value {
    match op {
        "jittered" => {
            let field = |name: &str| args[name].as_str().and_then(parse_f64);
            let (Some(base), Some(jitter), Some(draw)) =
                (field("base"), field("jitter"), field("draw"))
            else {
                return declined("base, jitter and draw must be 16 lowercase hex digits each");
            };
            let value = jittered_idle_seconds(base, jitter, draw);
            json!({"ok": true, "value": format_f64(value), "error": null})
        }
        other => declined(&format!("unknown op {other}")),
    }
}
