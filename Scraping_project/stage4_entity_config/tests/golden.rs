//! Parity: every case in `tests/fixtures/config_cases.txt` (`scripts/stage4_entity_config_golden.py`)
//! must give the same response text in Rust.
use serde_json::{json, Value};
use stage4_entity_config::config_from_mapping;
use std::fmt::Write as _;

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
    let s = serde_json::to_string(&sorted(v)).unwrap();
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

#[test]
fn config_matches_python_goldens() {
    let text = std::fs::read_to_string(concat!(
        env!("CARGO_MANIFEST_DIR"),
        "/tests/fixtures/config_cases.txt"
    ))
    .unwrap();
    let mut n = 0;
    for (i, line) in text.lines().enumerate() {
        let (req_text, want) = line
            .split_once(char::from(9u8))
            .unwrap_or_else(|| panic!("line {i}: no tab"));
        let req: Value = serde_json::from_str(req_text).unwrap();
        let a = &req["args"];
        let raw: Value = serde_json::from_str(a["raw_json"].as_str().unwrap()).unwrap();
        let resp = match config_from_mapping(&raw, a["source"].as_str().unwrap()) {
            Ok(v) => json!({"ok": true, "value": v, "error": null}),
            Err(msg) => json!({"ok": false, "value": null, "error": msg}),
        };
        assert_eq!(canonical(&resp), want, "line {i}: {req_text}");
        n += 1;
    }
    assert!(n > 50, "expected the full case set, got {n}");
}
