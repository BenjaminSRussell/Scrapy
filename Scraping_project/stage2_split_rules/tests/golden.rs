//! Parity: every case in tests/fixtures/cases.txt (`scripts/stage2_split_rules_golden.py`) must give the same
//! response text in Rust.
use serde_json::Value;
use stage2_split_rules::wire::{canonical, respond};

#[test]
fn split_rules_match_python_goldens() {
    let path = concat!(env!("CARGO_MANIFEST_DIR"), "/tests/fixtures/cases.txt");
    let text = std::fs::read_to_string(path).unwrap();
    let mut n = 0;
    for (i, line) in text.lines().enumerate() {
        let (req_text, want) = line
            .split_once('\t')
            .unwrap_or_else(|| panic!("line {i}: no tab"));
        let req: Value = serde_json::from_str(req_text).unwrap();
        let got = canonical(&respond(req["op"].as_str().unwrap(), &req["args"]));
        assert_eq!(got, want, "line {i}: {req_text}");
        n += 1;
    }
    assert!(n >= 63, "expected the full golden set, got {n}");
}

#[test]
fn non_boolean_errors_are_declined() {
    let out = respond("partition", &serde_json::json!({"errors": [true, 1]}));
    assert_eq!(out["ok"], false);
    let out = respond("partition", &serde_json::json!({"errors": "x"}));
    assert_eq!(out["ok"], false);
}
