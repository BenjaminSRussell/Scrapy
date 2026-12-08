//! Wire format for the bin and the golden test. Canonical JSON (sorted keys, compact, non-ASCII escaped).
//! Requests whose string inputs are not ASCII are declined (`value` null): Python's str semantics there
//! (Unicode whitespace, case folding) are not reproduced in Rust, so those cases stay in Python.
use std::fmt::Write as _;
use crate::{circuit_keys, seen_set_key, shed_or_block, site_id_ok};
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

fn ascii_str(v: &Value) -> Option<&str> {
    v.as_str().filter(|s| s.is_ascii())
}

#[must_use]
pub fn respond(op: &str, args: &Value) -> Value {
    match op {
        "site_id_ok" => match ascii_str(&args["candidate"]) {
            Some(s) => json!({"ok": true, "value": site_id_ok(s), "error": null}),
            None => json!({"ok": true, "value": null, "error": null}),
        },
        "seen_set_key" => match (ascii_str(&args["site"]), args["prefix"].as_str()) {
            (Some(site), Some(prefix)) if prefix.is_ascii() => match seen_set_key(site, prefix) {
                Ok(key) => json!({"ok": true, "value": key, "error": null}),
                Err(code) => json!({"ok": true, "value": null, "error": code}),
            },
            _ => json!({"ok": true, "value": null, "error": null}),
        },
        "circuit_keys" => {
            let name = args["name"].as_str().unwrap_or("");
            let host = args["host"].as_str().unwrap_or("");
            let (state, fail) = circuit_keys(name, host);
            json!({"ok": true, "value": [state, fail], "error": null})
        }
        "shed_or_block" => {
            let v = shed_or_block(
                args["shed_mode"].as_bool().unwrap_or(false),
                args["low_priority"].as_bool().unwrap_or(false),
                args["exhausted"].as_bool().unwrap_or(false),
            );
            json!({"ok": true, "value": v, "error": null})
        }
        other => json!({"ok": false, "value": null, "error": format!("unknown op {other}")}),
    }
}
