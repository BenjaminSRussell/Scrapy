//! JSONL filter: `{"id":..,"text":..,"chunk_size":..,"overlap":..}` ->
//! `{"id":..,"spans":[[a,b],..]}` or `{"id":..,"error":".."}`.
use serde::Deserialize;
use std::io::{self, BufRead, Write};

#[derive(Deserialize)]
struct In {
    #[serde(default)]
    id: serde_json::Value,
    text: String,
    chunk_size: i64,
    overlap: i64,
}

fn main() {
    let stdin = io::stdin();
    let mut out = io::stdout().lock();
    for line in stdin.lock().lines() {
        let Ok(line) = line else {
            std::process::exit(2)
        };
        if line.trim().is_empty() {
            continue;
        }
        let Ok(r) = serde_json::from_str::<In>(&line) else {
            eprintln!("bad line");
            std::process::exit(1);
        };
        let v = match stage4_chunker::chunk_spans(&r.text, r.chunk_size, r.overlap) {
            Ok(s) => serde_json::json!({"id": r.id, "spans": s}),
            Err(e) => serde_json::json!({"id": r.id, "error": e}),
        };
        let _ = writeln!(out, "{v}");
        let _ = out.flush();
    }
}
