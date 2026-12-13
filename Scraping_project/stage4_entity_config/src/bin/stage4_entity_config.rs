//! `stage4_entity_config` reads one request per line: `{"op":"config_from_mapping","args":{"raw_json":
//! <JSON text, key order kept>,"source":...}}` and writes `{"ok","value","error"}` per line.
//! Output is canonical JSON (sorted keys, ASCII escaped).
use serde_json::{json, Value};
use stage4_entity_config::config_from_mapping;
use std::fmt::Write as _;
use std::io::{BufRead, Write};

fn sorted(v: &Value) -> Value {
    match v {
        Value::Object(map) => {
            let mut keys: Vec<&String> = map.keys().collect();
            keys.sort();
            let mut out = serde_json::Map::new();
            for k in keys {
                out.insert(k.clone(), sorted(&map[k]));
            }
            Value::Object(out)
        }
        Value::Array(items) => Value::Array(items.iter().map(sorted).collect()),
        other => other.clone(),
    }
}

fn canonical(v: &Value) -> String {
    let s = serde_json::to_string(&sorted(v)).expect("json serialises");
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

fn run(op: &str, args: &Value) -> Result<Value, String> {
    match op {
        "config_from_mapping" => {
            let text = args["raw_json"]
                .as_str()
                .ok_or("raw_json must be a string")?;
            let raw: Value =
                serde_json::from_str(text).map_err(|e| format!("bad raw_json: {e}"))?;
            config_from_mapping(&raw, args["source"].as_str().unwrap_or(""))
        }
        other => Err(format!("unknown op {other}")),
    }
}

fn main() {
    let stdin = std::io::stdin();
    let mut out = std::io::stdout().lock();
    for line in stdin.lock().lines() {
        let Ok(line) = line else {
            std::process::exit(2)
        };
        if line.trim().is_empty() {
            continue;
        }
        let req: Value = match serde_json::from_str(&line) {
            Ok(v) => v,
            Err(e) => {
                eprintln!("bad request: {e}");
                std::process::exit(1);
            }
        };
        let resp = match run(req["op"].as_str().unwrap_or(""), &req["args"]) {
            Ok(v) => json!({"ok": true, "value": v, "error": null}),
            Err(msg) => json!({"ok": false, "value": null, "error": msg}),
        };
        let _ = writeln!(out, "{}", canonical(&resp));
    }
}
