//! Parity: every case in `tests/fixtures/carbon_hint_cases.txt` (`scripts/stage3_carbon_hint_golden.py`)
//! must give the same response text in Rust.
use serde_json::Value;
use stage3_carbon_hint::wire::{canonical, respond};

#[test]
fn carbon_hint_matches_python_goldens() {
    let path = concat!(
        env!("CARGO_MANIFEST_DIR"),
        "/tests/fixtures/carbon_hint_cases.txt"
    );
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
    assert!(n > 300, "expected the full golden set, got {n}");
}
