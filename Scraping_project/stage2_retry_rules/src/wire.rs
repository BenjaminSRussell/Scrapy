//! Wire format for the bin and the golden test. Canonical JSON (sorted keys, compact, non-ASCII escaped).
//! `parse_retry_after` returns the float as 16 lowercase hex digits of its IEEE-754 bit pattern (the convention of
//! the other flag-off bridges). A declined request returns `error: "declined"` (Python decides).
use crate::{classify_error, code_terminal, parse_retry_after};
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
    match op {
        "parse_retry_after" => match args["value"].as_str() {
            None => json!({"ok": true, "value": null, "error": null}),
            Some(v) if !v.is_ascii() || v.contains('_') => {
                json!({"ok": true, "value": null, "error": "declined"})
            }
            Some(v) => match parse_retry_after(v) {
                Some(f) => {
                    json!({"ok": true, "value": format!("{:016x}", f.to_bits()), "error": null})
                }
                None => json!({"ok": true, "value": null, "error": null}),
            },
        },
        "classify_error" => {
            let exact = args["exact"].as_str();
            let text = args["text"].as_str().unwrap_or("");
            let prefix = args["soft_prefix"].as_str().unwrap_or("");
            json!({"ok": true, "value": classify_error(exact, text, prefix), "error": null})
        }
        "code_terminal" => {
            let code = args["code"].as_i64().unwrap_or(0);
            json!({"ok": true, "value": code_terminal(code), "error": null})
        }
        other => json!({"ok": false, "value": null, "error": format!("unknown op {other}")}),
    }
}
