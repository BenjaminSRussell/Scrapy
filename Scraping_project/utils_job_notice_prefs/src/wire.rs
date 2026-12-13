//! Wire format for the bin and the golden test. Canonical JSON (sorted keys, compact, non-ASCII escaped).
use crate::{allow_notice, hour_in_quiet_window, Prefs};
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
    match handle(op, args) {
        Ok(v) => json!({"ok": true, "value": v, "error": null}),
        Err(msg) => json!({"ok": false, "value": null, "error": msg}),
    }
}

/// `None` for JSON null; otherwise a 2-element array of ints (any range: Python does not check
/// window endpoints in `hour_in_quiet_window`).
fn parse_quiet(v: &Value) -> Result<Option<(i64, i64)>, String> {
    match v {
        Value::Null => Ok(None),
        Value::Array(items) if items.len() == 2 => match (items[0].as_i64(), items[1].as_i64()) {
            (Some(a), Some(b)) => Ok(Some((a, b))),
            _ => Err("quiet_hours must be a pair of hours or empty".to_string()),
        },
        _ => Err("quiet_hours must be a pair of hours or empty".to_string()),
    }
}

fn parse_prefs(v: &Value) -> Result<Prefs, String> {
    let flag = |k: &str| {
        v[k].as_bool()
            .ok_or_else(|| format!("{k} must be a boolean"))
    };
    Ok(Prefs {
        notify_fail: flag("notify_fail")?,
        notify_success: flag("notify_success")?,
        notify_stall: flag("notify_stall")?,
        quiet: parse_quiet(&v["quiet_hours"])?,
    })
}

fn handle(op: &str, a: &Value) -> Result<Value, String> {
    match op {
        "hour_in_quiet_window" => {
            let quiet = parse_quiet(&a["quiet_hours"])?;
            Ok(json!(hour_in_quiet_window(&a["local_hour"], quiet)?))
        }
        "parse_quiet_hours" => Ok(match crate::parse_quiet_hours(&a["value"])? {
            None => Value::Null,
            Some((s, e)) => json!([s, e]),
        }),
        "allow_notice" => {
            let kind = a["kind"].as_str().unwrap_or("");
            let prefs = parse_prefs(&a["prefs"])?;
            Ok(json!(allow_notice(kind, &prefs, &a["local_hour"])?))
        }
        other => Err(format!("unknown op {other}")),
    }
}
