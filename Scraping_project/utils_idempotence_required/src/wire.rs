//! Wire format for the bin and the golden test. Canonical JSON (sorted keys, compact, non-ASCII escaped).
use crate::idempotence_required_str;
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

#[must_use]
pub fn respond(op: &str, args: &Value) -> Value {
    match op {
        "idempotence_required" => match &args["value"] {
            Value::Bool(b) => json!({"ok": true, "value": *b, "error": null}),
            Value::String(s) => {
                json!({"ok": true, "value": idempotence_required_str(s), "error": null})
            }
            _ => json!({"ok": false, "value": null, "error": "value must be a bool or string"}),
        },
        other => json!({"ok": false, "value": null, "error": format!("unknown op {other}")}),
    }
}
