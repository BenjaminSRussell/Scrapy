//! Wire format shared by the `stage1_url_policy` binary and the golden test.
//! Responses are `{"ok","value","error"}`, canonical: sorted keys, compact, non-ASCII escaped as
//! lowercase `\uXXXX` (Python `json.dumps(..., sort_keys=True, separators=(",", ":"))`).
use crate::{decide, rule_matches};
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

fn strings(v: &Value) -> Vec<String> {
    v.as_array().map_or_default(|a| {
        a.iter()
            .filter_map(|x| x.as_str().map(String::from))
            .collect()
    })
}

/// Run one op and return its value, or the error message.
pub fn handle(op: &str, a: &Value) -> Result<Value, String> {
    match op {
        "rule_matches" => Ok(json!(rule_matches(
            a["rule"].as_str().unwrap_or(""),
            a["url"].as_str().unwrap_or("")
        ))),
        "decide" => {
            let d = decide(
                a["url"].as_str().unwrap_or(""),
                &strings(&a["yaml_allow"]),
                &strings(&a["yaml_block"]),
                &strings(&a["redis_allow"]),
                &strings(&a["redis_block"]),
            );
            Ok(json!({"allowed": d.allowed, "reason": d.reason, "rule": d.rule}))
        }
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
