//! Wire format shared by the `utils_metric_labels` binary and the golden test.
//! Responses are `{"ok","value","error"}`, canonical: sorted keys, compact, non-ASCII escaped as
//! lowercase `\uXXXX` (Python `json.dumps(..., sort_keys=True, separators=(",", ":"))`).
//! `value` and `default` are JSON strings or null (Python `str(x or "")`); a missing `default`
//! means the Python default "unknown".
use std::fmt::Write as _;
use crate::{bound_stage, bounded_site_token};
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

pub fn handle(op: &str, a: &Value) -> Result<Value, String> {
    match op {
        "bounded_site_token" => Ok(json!(bounded_site_token(a["value"].as_str()))),
        "bound_stage" => {
            let default = match a.get("default") {
                None => "unknown",
                Some(v) => v.as_str().unwrap_or(""),
            };
            Ok(json!(bound_stage(a["value"].as_str(), default)))
        }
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
