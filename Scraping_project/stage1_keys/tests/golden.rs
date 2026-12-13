//! Parity: every case in `tests/fixtures/keys_cases.txt` (`scripts/stage1_keys_golden.py`) must give the
//! same response text in Rust.
use serde_json::{json, Value};
use stage1_keys::{mutex_key, seen_claim_key, site_key, url_hash};
use std::fmt::Write as _;

fn canonical(v: &Value) -> String {
    let s = serde_json::to_string(v).unwrap();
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

fn run(op: &str, a: &Value) -> Result<Value, String> {
    let s = |k: &str| a[k].as_str().unwrap_or("").to_string();
    match op {
        "url_hash" => Ok(json!(url_hash(&s("url")))),
        "site_key" => site_key(&s("url_or_host")).map(|v| json!(v)),
        "seen_claim_key" => {
            seen_claim_key(&s("site"), &s("hashed"), a["job_id"].as_str()).map(|v| json!(v))
        }
        "mutex_key" => mutex_key(&s("site"), &s("job_id")).map(|v| json!(v)),
        other => panic!("unknown op {other}"),
    }
}

#[test]
fn keys_match_python_goldens() {
    let text = std::fs::read_to_string(concat!(
        env!("CARGO_MANIFEST_DIR"),
        "/tests/fixtures/keys_cases.txt"
    ))
    .unwrap();
    let mut n = 0;
    for (i, line) in text.lines().enumerate() {
        let (req_text, want) = line
            .split_once('\t')
            .unwrap_or_else(|| panic!("line {i}: no tab"));
        let req: Value = serde_json::from_str(req_text).unwrap();
        let resp = match run(req["op"].as_str().unwrap(), &req["args"]) {
            Ok(v) => json!({"ok": true, "value": v, "error": null}),
            Err(msg) => json!({"ok": false, "value": null, "error": msg}),
        };
        assert_eq!(canonical(&resp), want, "line {i}: {req_text}");
        n += 1;
    }
    assert!(n > 200, "expected the full case set, got {n}");
}
