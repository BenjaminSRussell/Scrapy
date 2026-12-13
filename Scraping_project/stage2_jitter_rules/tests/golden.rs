//! Parity: every case in tests/fixtures/cases.txt (`scripts/stage2_jitter_rules_golden.py`) must give the same
//! response text in Rust.
use serde_json::Value;
use stage2_jitter_rules::wire::{canonical, respond};

#[test]
fn jitter_rules_match_python_goldens() {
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
    assert!(n >= 224, "expected the full golden set, got {n}");
}

#[test]
fn malformed_floats_are_declined() {
    let out = respond(
        "jittered",
        &serde_json::json!({"base": "3ff0000000000000", "jitter": "x", "draw": "0"}),
    );
    assert_eq!(out["ok"], false);
    let out = respond(
        "jittered",
        &serde_json::json!({"base": "3FF0000000000000", "jitter": "0", "draw": "0"}),
    );
    assert_eq!(out["ok"], false);
}
