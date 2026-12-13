//! Wire format for the bin and the golden test. Canonical JSON (sorted keys, compact, non-ASCII escaped).
use crate::{distribution, fallback_priority, overflow_count};
use serde_json::{json, Map, Value};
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
        "overflow_count" => {
            let v = overflow_count(
                args["size"].as_i64().unwrap_or(0),
                args["max_size"].as_i64().unwrap_or(0),
            );
            json!({"ok": true, "value": v, "error": null})
        }
        "distribution" => {
            let priorities: Vec<i64> = args["priorities"]
                .as_array()
                .map_or_default(|a| a.iter().map(|v| v.as_i64().unwrap_or(0)).collect());
            let mut map = Map::new();
            for (k, v) in distribution(&priorities) {
                map.insert(k.to_string(), json!(v));
            }
            json!({"ok": true, "value": map, "error": null})
        }
        "fallback_priority" => {
            let framework = args["framework"].as_str();
            let url = args["url"].as_str().unwrap_or("");
            let v = fallback_priority(
                args["base"].as_i64().unwrap_or(0),
                framework,
                args["is_spa"].as_bool().unwrap_or(false),
                url,
            );
            json!({"ok": true, "value": v, "error": null})
        }
        other => json!({"ok": false, "value": null, "error": format!("unknown op {other}")}),
    }
}
