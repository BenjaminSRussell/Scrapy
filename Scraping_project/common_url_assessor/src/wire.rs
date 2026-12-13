//! Wire format for the bin and the golden test. Canonical JSON (sorted keys, compact, non-ASCII escaped).
//! Floats arrive as 16 lowercase hex digits of their IEEE-754 bit pattern.
use crate::{domain_base_score, host_suffix_is, js_requirement, recommend_spider};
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

fn float_arg(v: &Value) -> f64 {
    let bits = u64::from_str_radix(v.as_str().unwrap_or("0"), 16).unwrap_or(0);
    f64::from_bits(bits)
}

#[must_use]
pub fn respond(op: &str, args: &Value) -> Value {
    let s = |k: &str| args[k].as_str().unwrap_or("").to_string();
    match op {
        "host_suffix_is" => {
            json!({"ok": true, "value": host_suffix_is(&s("host"), &s("tld")), "error": null})
        }
        "domain_base_score" => {
            json!({"ok": true, "value": domain_base_score(&s("domain")), "error": null})
        }
        "js_requirement" => {
            json!({"ok": true, "value": js_requirement(&s("url"), float_arg(&args["js_confidence"])), "error": null})
        }
        "recommend_spider" => {
            json!({"ok": true, "value": recommend_spider(&s("url"), float_arg(&args["js_confidence"])), "error": null})
        }
        other => json!({"ok": false, "value": null, "error": format!("unknown op {other}")}),
    }
}
