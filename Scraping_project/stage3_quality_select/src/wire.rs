//! Wire format for the bin and the golden test. Canonical JSON (sorted keys, compact, non-ASCII escaped).
use std::fmt::Write as _;
use crate::keep_rows;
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
        "keep_rows" => {
            let rows: Vec<[bool; 4]> = args["rows"]
                .as_array()
                .map_or_default(|a| {
                    a.iter()
                        .map(|r| {
                            let f = |i: usize| r[i].as_bool().unwrap_or(false);
                            [f(0), f(1), f(2), f(3)]
                        })
                        .collect()
                });
            json!({"ok": true, "value": keep_rows(&rows), "error": null})
        }
        other => json!({"ok": false, "value": null, "error": format!("unknown op {other}")}),
    }
}
