//! Wire format for the bin and the golden test. Canonical JSON (sorted keys, compact, non-ASCII
//! escaped as lowercase `\uXXXX`), matching Python `json.dumps(sort_keys=True, separators=(",", ":"))`.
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
    match handle(op, args) {
        Ok(v) => json!({"ok": true, "value": v, "error": null}),
        Err(msg) => json!({"ok": false, "value": null, "error": msg}),
    }
}

fn handle(op: &str, a: &Value) -> Result<Value, String> {
    match op {
        "parse_bool" => Ok(json!(crate::parse_bool(
            &a["value"],
            a["default"].as_bool().unwrap_or(false)
        ))),
        other => Err(format!("unknown op {other}")),
    }
}
