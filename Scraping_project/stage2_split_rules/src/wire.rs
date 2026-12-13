//! Wire format for the bin and the golden test. Canonical JSON (sorted keys, compact, non-ASCII escaped).
use crate::partition;
use serde_json::{json, Value};
use std::fmt::Write as _;

/// Canonical text of a response value.
///
/// # Panics
///
/// Never in practice: serialising a `serde_json::Value` cannot fail.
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

/// The response to one request. Unknown ops and malformed arguments come back as `ok: false`.
#[must_use]
pub fn respond(op: &str, args: &Value) -> Value {
    match op {
        "partition" => {
            let declined = || json!({"ok": false, "value": null, "error": "errors must be a list of booleans"});
            let Some(items) = args["errors"].as_array() else {
                return declined();
            };
            let Some(errors) = items
                .iter()
                .map(Value::as_bool)
                .collect::<Option<Vec<bool>>>()
            else {
                return declined();
            };
            let split = partition(&errors);
            json!({
                "ok": true,
                "value": {"accepted": split.accepted, "quarantined": split.quarantined},
                "error": null
            })
        }
        other => json!({"ok": false, "value": null, "error": format!("unknown op {other}")}),
    }
}
