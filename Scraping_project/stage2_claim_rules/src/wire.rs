//! Wire format for the bin and the golden test. Canonical JSON (sorted keys, compact, non-ASCII escaped).
//! A non-ASCII `url_hash` is declined (`error: "declined"`): Python's strip there is not reproduced.
use std::fmt::Write as _;
use crate::claim_token;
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
        "claim_token" => {
            let url = args["url"].as_str().unwrap_or("");
            match args["url_hash"].as_str() {
                Some(h) if !h.is_ascii() => json!({"ok": true, "value": null, "error": "declined"}),
                Some(h) => json!({"ok": true, "value": claim_token(url, Some(h)), "error": null}),
                None => json!({"ok": true, "value": claim_token(url, None), "error": null}),
            }
        }
        other => json!({"ok": false, "value": null, "error": format!("unknown op {other}")}),
    }
}
