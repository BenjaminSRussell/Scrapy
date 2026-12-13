//! Wire format for the bin and the golden test. Canonical JSON (sorted keys, compact, non-ASCII escaped).
use crate::client_id_for_group;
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
        "client_id" => match client_id_for_group(
            args["group_id"].as_str().unwrap_or(""),
            args["suffix"].as_str().unwrap_or(""),
        ) {
            Ok(v) => json!({"ok": true, "value": v, "error": null}),
            Err(e) => json!({"ok": false, "value": null, "error": e}),
        },
        other => json!({"ok": false, "value": null, "error": format!("unknown op {other}")}),
    }
}
