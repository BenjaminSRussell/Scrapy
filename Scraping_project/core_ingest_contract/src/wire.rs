//! Wire format for the bin and the golden test. Canonical JSON (sorted keys, compact, non-ASCII escaped).
use std::fmt::Write as _;
use crate::missing_ingest_fields;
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
        "missing_fields" => match args["record"].as_object() {
            Some(map) => json!({"ok": true, "value": missing_ingest_fields(map), "error": null}),
            None => json!({"ok": false, "value": null, "error": "record must be a mapping"}),
        },
        other => json!({"ok": false, "value": null, "error": format!("unknown op {other}")}),
    }
}
