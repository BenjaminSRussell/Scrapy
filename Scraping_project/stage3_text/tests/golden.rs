//! Parity: every case in `tests/fixtures/truncate_cases.txt` (`scripts/stage3_text_golden.py`) must give
//! the same response text in Rust.
use serde_json::{json, Value};
use stage3_text::text_truncate::truncate_text;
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
                let _ = write!(out, "\\u{u:04x}");
            }
        }
    }
    out
}

#[test]
fn truncate_matches_python_goldens() {
    let text = std::fs::read_to_string(concat!(
        env!("CARGO_MANIFEST_DIR"),
        "/tests/fixtures/truncate_cases.txt"
    ))
    .unwrap();
    let mut n = 0;
    for (i, line) in text.lines().enumerate() {
        let (req_text, want) = line
            .split_once('\t')
            .unwrap_or_else(|| panic!("line {i}: no tab"));
        let req: Value = serde_json::from_str(req_text).unwrap();
        let a = &req["args"];
        let got = truncate_text(
            a["text"].as_str().unwrap(),
            a["limit"].as_i64().unwrap(),
            a["ellipsis"].as_str().unwrap(),
            a["min_ratio"].as_f64().unwrap(),
        );
        let resp = canonical(&json!({"ok": true, "value": got, "error": null}));
        assert_eq!(resp, want, "line {i}: {req_text}");
        n += 1;
    }
    assert!(n > 400, "expected the full case set, got {n}");
}

#[test]
fn quantized_matches_python_goldens() {
    let text = std::fs::read_to_string(concat!(
        env!("CARGO_MANIFEST_DIR"),
        "/tests/fixtures/quantized_cases.txt"
    ))
    .unwrap();
    let mut n = 0;
    for (i, line) in text.lines().enumerate() {
        let (req_text, want) = line
            .split_once('\t')
            .unwrap_or_else(|| panic!("line {i}: no tab"));
        let req: Value = serde_json::from_str(req_text).unwrap();
        let a = &req["args"];
        let got = stage3_text::quantized::quantized_offline_summary(
            a["text"].as_str().unwrap(),
            a["max_chars"].as_i64().unwrap(),
        );
        let resp = canonical(&json!({"ok": true, "value": got, "error": null}));
        assert_eq!(resp, want, "line {i}: {req_text}");
        n += 1;
    }
    assert!(n > 100, "expected the full case set, got {n}");
}
