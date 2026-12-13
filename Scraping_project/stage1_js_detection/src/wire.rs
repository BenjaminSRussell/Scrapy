//! Wire format for the bin and the golden test. Canonical JSON (sorted keys, compact, non-ASCII escaped).
use crate::{async_count, bundled_files, detect_framework, state_objects};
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
    let markup = args["markup"].as_str().unwrap_or("");
    match op {
        "framework" => json!({"ok": true, "value": detect_framework(markup), "error": null}),
        "state_objects" => json!({"ok": true, "value": state_objects(markup), "error": null}),
        "async_count" => json!({"ok": true, "value": async_count(markup), "error": null}),
        "bundled" => {
            let srcs: Vec<String> = args["srcs"].as_array().map_or_default(|a| {
                a.iter()
                    .map(|v| v.as_str().unwrap_or("").to_string())
                    .collect()
            });
            json!({"ok": true, "value": bundled_files(&srcs), "error": null})
        }
        other => json!({"ok": false, "value": null, "error": format!("unknown op {other}")}),
    }
}
