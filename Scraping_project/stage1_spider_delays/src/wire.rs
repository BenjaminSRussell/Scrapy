//! Wire format for the bin and the golden test. Canonical JSON (sorted keys, compact, non-ASCII escaped).
use std::fmt::Write as _;
use crate::{autothrottle_max_delay, target_concurrency};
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

fn num(v: &Value) -> Result<Option<f64>, String> {
    match v {
        Value::Null => Ok(None),
        Value::Number(n) => Ok(n.as_f64()),
        _ => Err("value must be a number or null".to_string()),
    }
}

fn bits(x: f64) -> Value {
    Value::String(format!("{:016x}", x.to_bits()))
}

#[must_use]
pub fn respond(op: &str, args: &Value) -> Value {
    let result: Result<Value, String> = match op {
        "autothrottle_max_delay" => num(&args["value"]).map(|v| bits(autothrottle_max_delay(v))),
        "target_concurrency" => match (num(&args["value"]), num(&args["per_domain"])) {
            (Ok(v), Ok(p)) => Ok(bits(target_concurrency(v, p))),
            (Err(e), _) | (_, Err(e)) => Err(e),
        },
        other => Err(format!("unknown op {other}")),
    };
    match result {
        Ok(v) => json!({"ok": true, "value": v, "error": null}),
        Err(e) => json!({"ok": false, "value": null, "error": e}),
    }
}
