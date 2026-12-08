//! Wire format for the bin and the golden test. Canonical JSON (sorted keys, compact, non-ASCII escaped).
use std::fmt::Write as _;
use crate::dedupe_step;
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
        "dedupe_step" => {
            let has_text = args["has_text"].as_bool().unwrap_or(false);
            let seen = args["seen"].as_bool().unwrap_or(false);
            let similar = args["similar"].as_bool();
            let added = args["added"].as_bool();
            let (keep, mark) = dedupe_step(has_text, seen, similar, added);
            json!({"ok": true, "value": [keep, mark], "error": null})
        }
        other => json!({"ok": false, "value": null, "error": format!("unknown op {other}")}),
    }
}
