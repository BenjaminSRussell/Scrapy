//! Wire format for the bin and the golden test. Canonical JSON (sorted keys, compact, non-ASCII escaped).
use std::fmt::Write as _;
use crate::validate_name;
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

#[must_use]
pub fn respond(op: &str, args: &Value) -> Value {
    match op {
        "validate_name" => {
            let raw = args["name"].as_str().unwrap_or("");
            let (ok, text) = validate_name(raw);
            if ok {
                json!({"ok": true, "value": text, "error": null})
            } else {
                json!({"ok": false, "value": text, "error": "invalid"})
            }
        }
        other => json!({"ok": false, "value": null, "error": format!("unknown op {other}")}),
    }
}
