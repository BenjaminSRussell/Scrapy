//! Wire format for the bin and the golden test. Canonical JSON (sorted keys, compact, non-ASCII escaped).
use crate::decide;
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

fn opt(v: &Value) -> Option<i64> {
    v.as_i64()
}

#[must_use]
pub fn respond(op: &str, args: &Value) -> Value {
    match op {
        "decide" => {
            let r = decide(
                opt(&args["job_cap"]),
                args["active"].as_i64().unwrap_or(0),
                opt(&args["url_cap"]),
                args["used"].as_i64().unwrap_or(0),
                opt(&args["urls"]),
            );
            match r {
                Ok(a) => {
                    json!({"ok": true, "value": {"charged": a.charged, "holds_slot": a.holds_slot}, "error": null})
                }
                Err(code) => json!({"ok": false, "value": null, "error": code}),
            }
        }
        other => json!({"ok": false, "value": null, "error": format!("unknown op {other}")}),
    }
}
