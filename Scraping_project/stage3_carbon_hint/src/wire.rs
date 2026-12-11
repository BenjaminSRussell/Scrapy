//! Wire format shared by the `stage3_carbon_hint` binary and the golden test.
//! Responses are `{"ok","value","error"}`, canonical: sorted keys, compact, non-ASCII escaped as
//! lowercase `\uXXXX` (Python `json.dumps(..., sort_keys=True, separators=(",", ":"))`).
use std::fmt::Write as _;
use crate::{carbon_hint_enabled, delay_window_minutes, enabled_scalar};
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

/// Run one op and return its value, or the error message.
pub fn handle(op: &str, a: &Value) -> Result<Value, String> {
    match op {
        "enabled_scalar" => Ok(json!(enabled_scalar(a["text"].as_str().unwrap_or("")))),
        "carbon_hint_enabled" => Ok(json!(carbon_hint_enabled(&a["document"]))),
        "delay_window_minutes" => Ok(json!(delay_window_minutes(&a["document"]))),
        other => Err(format!("unknown op {other}")),
    }
}

/// The full response object for one request.
#[must_use]
pub fn respond(op: &str, args: &Value) -> Value {
    match handle(op, args) {
        Ok(v) => json!({"ok": true, "value": v, "error": null}),
        Err(msg) => json!({"ok": false, "value": null, "error": msg}),
    }
}
