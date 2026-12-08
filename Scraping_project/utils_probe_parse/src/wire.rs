//! Wire format for the bin and the golden test. Canonical JSON (sorted keys, compact, non-ASCII escaped).
use std::fmt::Write as _;
use crate::{stat_ppid, stat_state, tcp_deps};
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
    let s = |k: &str| args[k].as_str().unwrap_or("").to_string();
    match op {
        // An unparseable stat line is an error here; the Python caller then runs its own code, which raises.
        "state" => match stat_state(&s("stat")) {
            Some(v) => json!({"ok": true, "value": v, "error": null}),
            None => json!({"ok": false, "value": null, "error": "invalid"}),
        },
        "ppid" => match stat_ppid(&s("stat")) {
            Some(v) => json!({"ok": true, "value": v, "error": null}),
            None => json!({"ok": false, "value": null, "error": "invalid"}),
        },
        "tcp_deps" => {
            let triples: Vec<Value> = tcp_deps(&s("value"))
                .into_iter()
                .map(|(dep, host, port)| json!([dep, host, port]))
                .collect();
            json!({"ok": true, "value": triples, "error": null})
        }
        other => json!({"ok": false, "value": null, "error": format!("unknown op {other}")}),
    }
}
