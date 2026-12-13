//! `stage3_text` reads one request per line on stdin: `{"op":"truncate","args":{...}}` and writes
//! `{"ok":bool,"value":...,"error":string|null}` per line (canonical JSON, ASCII escaped).
use serde_json::{json, Value};
use stage3_text::text_truncate;
use std::fmt::Write as _;
use std::io::{BufRead, Write};

fn canonical(v: &Value) -> String {
    let s = serde_json::to_string(v).expect("json serialises");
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

fn run(op: &str, args: &Value) -> Result<Value, String> {
    match op {
        "truncate" => {
            let text = args["text"].as_str().unwrap_or("");
            let limit = args["limit"].as_i64().ok_or("limit must be an int")?;
            let ellipsis = args["ellipsis"].as_str().unwrap_or(text_truncate::ELLIPSIS);
            let min_ratio = args["min_ratio"].as_f64().unwrap_or(0.5);
            Ok(json!(text_truncate::truncate_text(
                text, limit, ellipsis, min_ratio
            )))
        }
        "quantized_summary" => {
            let text = args["text"].as_str().unwrap_or("");
            let max_chars = args["max_chars"]
                .as_i64()
                .ok_or("max_chars must be an int")?;
            Ok(json!(stage3_text::quantized::quantized_offline_summary(
                text, max_chars
            )))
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
