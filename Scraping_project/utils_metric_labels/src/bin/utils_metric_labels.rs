//! `utils_metric_labels` reads one request per line: `{"op":...,"args":{...}}` and writes one
//! canonical `{"ok","value","error"}` line per request.
use serde_json::Value;
use std::io::{BufRead, Write};
use utils_metric_labels::wire::{canonical, respond};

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
        let resp = respond(req["op"].as_str().unwrap_or(""), &req["args"]);
        let _ = writeln!(out, "{}", canonical(&resp));
    }
}
