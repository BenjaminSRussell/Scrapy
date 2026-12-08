//! Wire format for the bin and the golden test. Canonical JSON (sorted keys, compact, non-ASCII escaped).
use std::fmt::Write as _;
use crate::records_lag;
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
    match handle(op, args) {
        Ok(v) => json!({"ok": true, "value": v, "error": null}),
        Err(msg) => json!({"ok": false, "value": null, "error": msg}),
    }
}

fn handle(op: &str, a: &Value) -> Result<Value, String> {
    match op {
        "records_lag" => {
            let end = a["log_end"].as_i64().ok_or("log_end must be an int")?;
            let start = a["log_start"].as_i64().unwrap_or(0);
            let committed = a["committed"].as_i64();
            Ok(json!(records_lag(end, committed, start)))
        }
        other => Err(format!("unknown op {other}")),
    }
}
