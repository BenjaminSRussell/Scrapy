//! Wire format for the bin and the golden test. Canonical JSON (sorted keys, compact, non-ASCII escaped).
//! Floats arrive as 16 lowercase hex digits of their IEEE-754 bit pattern (exact round trip).
use std::fmt::Write as _;
use crate::unchanged;
use serde_json::{Value, json};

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

fn float_arg(v: &Value) -> f64 {
    let bits = u64::from_str_radix(v.as_str().unwrap_or("0"), 16).unwrap_or(0);
    f64::from_bits(bits)
}

#[must_use]
pub fn respond(op: &str, args: &Value) -> Value {
    match op {
        "unchanged" => {
            let value = unchanged(
                float_arg(&args["lastmod"]),
                float_arg(&args["stored_lastmod"]),
                float_arg(&args["recorded_at"]),
                float_arg(&args["now"]),
                float_arg(&args["max_age"]),
            );
            json!({"ok": true, "value": value, "error": null})
        }
        other => json!({"ok": false, "value": null, "error": format!("unknown op {other}")}),
    }
}
