//! Wire format for the bin and the golden test. Canonical JSON (sorted keys, compact, non-ASCII escaped).
use crate::ensure_statuses;
use serde_json::{Value, json};

pub fn canonical(v: &Value) -> String {
    let s = serde_json::to_string(v).expect("json serialises");
    let mut out = String::with_capacity(s.len());
    for c in s.chars() {
        if c.is_ascii() {
            out.push(c);
        } else {
            let mut units = [0u16; 2];
            for u in c.encode_utf16(&mut units) {
                out.push_str(&format!("{}u{:04x}", char::from(92u8), u));
            }
        }
    }
    out
}

pub fn respond(op: &str, args: &Value) -> Value {
    match op {
        "ensure_statuses" => {
            let codes: Option<Vec<i64>> = args["codes"]
                .as_array()
                .map(|a| a.iter().map(|v| v.as_i64().unwrap_or(0)).collect());
            json!({"ok": true, "value": ensure_statuses(codes.as_deref()), "error": null})
        }
        other => json!({"ok": false, "value": null, "error": format!("unknown op {other}")}),
    }
}
