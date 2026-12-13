//! Parity: every case in `tests/fixtures/handoff_cases.txt` (written by
//! `scripts/handoff_contracts_golden.py`) must give the same response text in Rust.
use handoff_contracts::{chunk_handoff, js_queue, pyrepr::canonical};
use serde_json::{json, Map, Value};

fn run(op: &str, args: &Value) -> Value {
    let result: Result<Value, String> = match op {
        "validate" => chunk_handoff::validate_handoff(&args["payload"]),
        "serialize" => chunk_handoff::serialize_handoff(
            args["source_url"].as_str().unwrap_or(""),
            args["source_url_hash"].as_str().unwrap_or(""),
            &args["chunks"],
        )
        .map(Value::String),
        "deserialize" => chunk_handoff::deserialize_handoff(&args["payload"]),
        "js_spider_enabled" => {
            let config: Map<String, Value> =
                args["config"].as_object().cloned().unwrap_or_default();
            Ok(json!(js_queue::js_spider_enabled(
                args.get("enabled"),
                args["env"].as_str(),
                &config
            )))
        }
        "count_pending" => {
            let rows = args["rows"].as_array().map(std::vec::Vec::as_slice);
            Ok(json!(js_queue::count_pending(rows)))
        }
        other => panic!("unknown op {other}"),
    };
    match result {
        Ok(v) => json!({"ok": true, "value": v, "error": null}),
        Err(msg) => json!({"ok": false, "value": null, "error": msg}),
    }
}

#[test]
fn matches_python_goldens() {
    let text = std::fs::read_to_string(concat!(
        env!("CARGO_MANIFEST_DIR"),
        "/tests/fixtures/handoff_cases.txt"
    ))
    .unwrap();
    let mut n = 0;
    for (i, line) in text.lines().enumerate() {
        let (req_text, want) = line
            .split_once('\t')
            .unwrap_or_else(|| panic!("line {i}: no tab"));
        let req: Value = serde_json::from_str(req_text).unwrap();
        let op = req["op"].as_str().unwrap();
        let got = canonical(&run(op, &req["args"]));
        assert_eq!(got, want, "line {i} ({op})");
        n += 1;
    }
    assert!(n > 60, "expected the full case set, got {n}");
}
