//! Wire format for the bin and the golden test. Canonical JSON, matching Python
//! `json.dumps(sort_keys=True, separators=(",", ":"))` with ASCII escapes.
use crate::{host_in_domains, normalize_domains};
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

/// Strings from a JSON array; a single string is one entry; null or missing is empty.
fn strings(v: &Value) -> Vec<String> {
    match v {
        Value::String(s) => vec![s.clone()],
        Value::Array(items) => items
            .iter()
            .filter_map(|x| x.as_str().map(String::from))
            .collect(),
        _ => Vec::new(),
    }
}

pub fn handle(op: &str, a: &Value) -> Result<Value, String> {
    match op {
        "normalize_domains" => Ok(json!(normalize_domains(&strings(&a["domains"])))),
        "host_in_domains" => Ok(json!(host_in_domains(
            a["host"].as_str().unwrap_or(""),
            &strings(&a["domains"])
        ))),
        other => Err(format!("unknown op {other}")),
    }
}

#[must_use]
pub fn respond(op: &str, args: &Value) -> Value {
    match handle(op, args) {
        Ok(v) => json!({"ok": true, "value": v, "error": null}),
        Err(msg) => json!({"ok": false, "value": null, "error": msg}),
    }
}
