//! Wire format for the bin and the golden test. Canonical JSON (sorted keys, compact, non-ASCII escaped).
use crate::{decay_half_life, decay_score, weighted_average};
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

fn nums(v: &Value) -> Result<Vec<f64>, String> {
    v.as_array()
        .ok_or_else(|| "expected a list".to_string())?
        .iter()
        .map(|x| x.as_f64().ok_or_else(|| "expected numbers".to_string()))
        .collect()
}

fn hex_f64(v: &Value) -> Result<f64, String> {
    let s = v
        .as_str()
        .ok_or_else(|| "expected 16 hex digits".to_string())?;
    u64::from_str_radix(s, 16)
        .map(f64::from_bits)
        .map_err(|_| "expected 16 hex digits".to_string())
}

#[must_use]
pub fn respond(op: &str, args: &Value) -> Value {
    let result: Result<Value, String> = match op {
        "weighted_average" => match (nums(&args["values"]), nums(&args["recency"])) {
            (Ok(v), Ok(r)) => {
                weighted_average(&v, &r).map(|x| Value::String(format!("{:016x}", x.to_bits())))
            }
            (Err(e), _) | (_, Err(e)) => Err(e),
        },
        "decay_half_life" => match args["decay_constant"].as_f64() {
            Some(k) => decay_half_life(k).map(|x| Value::String(format!("{:016x}", x.to_bits()))),
            None => Err("decay_constant must be a number".to_string()),
        },
        "decay_score" => match (
            hex_f64(&args["total_seconds"]),
            hex_f64(&args["decay_constant"]),
        ) {
            (Ok(t), Ok(k)) => Ok(Value::String(format!(
                "{:016x}",
                decay_score(t, k).to_bits()
            ))),
            (Err(e), _) | (_, Err(e)) => Err(e),
        },
        other => Err(format!("unknown op {other}")),
    };
    match result {
        Ok(v) => json!({"ok": true, "value": v, "error": null}),
        Err(e) => json!({"ok": false, "value": null, "error": e}),
    }
}
