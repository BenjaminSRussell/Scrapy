//! `handoff_contracts` reads one request per line on stdin and writes one response per line:
//! `{"ok":bool,"value":...,"error":string|null}`. Ops: validate, serialize, deserialize,
//! `js_spider_enabled`, `count_pending`. Args are the same JSON the Python golden script writes.
use handoff_contracts::{chunk_handoff, js_queue, pyrepr::canonical};
use serde_json::{json, Map, Value};
use std::io::{BufRead, Write};

fn run(op: &str, args: &Value) -> Result<Value, String> {
    match op {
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
            let rows: Option<&[Value]> = args["rows"].as_array().map(std::vec::Vec::as_slice);
            Ok(json!(js_queue::count_pending(rows)))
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
        let op = req["op"].as_str().unwrap_or("");
        let resp = match run(op, &req["args"]) {
            Ok(v) => json!({"ok": true, "value": v, "error": null}),
            Err(msg) => json!({"ok": false, "value": null, "error": msg}),
        };
        let _ = writeln!(out, "{}", canonical(&resp));
    }
}
