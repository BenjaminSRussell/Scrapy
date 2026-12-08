//! Wire format for the bin and the golden test. Canonical JSON (sorted keys, compact, non-ASCII escaped).
use std::fmt::Write as _;
use crate::{Entry, plan};
use serde_json::{Map, Value, json};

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

fn opt(v: &Value) -> Option<String> {
    v.as_str().map(str::to_string)
}

#[must_use]
pub fn respond(op: &str, args: &Value) -> Value {
    match op {
        "plan" => {
            let entries: Vec<Entry> = args["entries"]
                .as_array()
                .map_or_default(|a| {
                    a.iter()
                        .map(|e| Entry {
                            logical: e["logical"].as_str().unwrap_or("").to_string(),
                            name: e["name"].as_str().unwrap_or("").to_string(),
                            partitions: e["partitions"].as_i64().unwrap_or(-1),
                            replication_factor: e["replication_factor"].as_i64().unwrap_or(-1),
                            retention_ms: opt(&e["retention_ms"]),
                            cleanup_policy: opt(&e["cleanup_policy"]),
                        })
                        .collect()
                });
            let specs: Vec<Value> = plan(&entries)
                .into_iter()
                .map(|s| {
                    let mut config = Map::new();
                    for (k, v) in s.config {
                        config.insert(k, Value::String(v));
                    }
                    json!({
                        "logical": s.logical,
                        "name": s.name,
                        "partitions": s.partitions,
                        "replication_factor": s.replication_factor,
                        "config": config,
                    })
                })
                .collect();
            json!({"ok": true, "value": specs, "error": null})
        }
        other => json!({"ok": false, "value": null, "error": format!("unknown op {other}")}),
    }
}
