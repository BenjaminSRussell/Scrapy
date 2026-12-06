//! JSONL filter. Default op `metrics`: `{"id":..,"html":..}` -> `{"id":..,"metrics":{..}}`.
//! Op `citations`: `{"id":..,"op":"citations","html":..,"text":..}` -> `{"id":..,"citations":[..]}`.
use serde::{Deserialize, Serialize};
use std::io::{self, BufRead, Write};

#[derive(Deserialize)]
struct In {
    #[serde(default)]
    id: serde_json::Value,
    #[serde(default)]
    op: String,
    html: String,
    #[serde(default)]
    text: String,
}

#[derive(Serialize)]
struct Out {
    id: serde_json::Value,
    metrics: stage2_analysis::Metrics,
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
        match serde_json::from_str::<In>(&line) {
            Ok(r) if r.op == "citations" => {
                let rows = stage2_analysis::citations::citation_rows(&r.html, &r.text);
                let o = serde_json::json!({ "id": r.id, "citations": rows });
                let _ = writeln!(out, "{}", serde_json::to_string(&o).unwrap());
                let _ = out.flush();
            }
            Ok(r) => {
                let o = Out {
                    id: r.id,
                    metrics: stage2_analysis::analyze_html(&r.html),
                };
                let _ = writeln!(out, "{}", serde_json::to_string(&o).unwrap());
                let _ = out.flush();
            }
            Err(e) => {
                eprintln!("bad line: {e}");
                std::process::exit(1);
            }
        }
    }
}
