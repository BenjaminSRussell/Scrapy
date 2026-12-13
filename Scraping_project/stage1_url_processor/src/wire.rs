//! Wire format for the bin and the golden test. Canonical JSON (sorted keys, compact, non-ASCII escaped).
//! The js confidence arrives as 16 lowercase hex digits of its IEEE-754 bit pattern.
use crate::{is_document_url, priority, should_follow_path};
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
    let s = |k: &str| args[k].as_str().unwrap_or("").to_string();
    match op {
        "should_follow_path" => {
            json!({"ok": true, "value": should_follow_path(&s("path")), "error": null})
        }
        "is_document_url" => {
            json!({"ok": true, "value": is_document_url(&s("url")), "error": null})
        }
        "priority" => {
            let bits = u64::from_str_radix(&s("js_confidence"), 16).unwrap_or(0);
            let js = f64::from_bits(bits);
            let value = priority(
                args["value_score"].as_i64().unwrap_or(0),
                args["depth"].as_i64().unwrap_or(0),
                js,
            );
            json!({"ok": true, "value": value, "error": null})
        }
        "content_hint" => {
            let url = s("url");
            let variant = match args["variant"].as_str() {
                Some("scout") => crate::HintVariant::Scout,
                Some("depth") => crate::HintVariant::Depth,
                _ => return json!({"ok": false, "value": null, "error": "unknown variant"}),
            };
            if url.is_ascii() {
                json!({"ok": true, "value": crate::content_hint(&url, variant), "error": null})
            } else {
                json!({"ok": true, "value": null, "error": "declined"})
            }
        }
        other => json!({"ok": false, "value": null, "error": format!("unknown op {other}")}),
    }
}
