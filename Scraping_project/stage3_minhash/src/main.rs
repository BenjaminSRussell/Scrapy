//! JSONL filter: `{"id":..,"text":..}` per stdin line -> `{"id":..,"hashvalues":[..]}`.
use serde::{Deserialize, Serialize};
use std::io::{self, BufRead, Write};

#[derive(Deserialize)]
struct In {
    #[serde(default)]
    id: serde_json::Value,
    text: String,
}

#[derive(Serialize)]
struct Out {
    id: serde_json::Value,
    hashvalues: Vec<u64>,
}

fn main() {
    let num_perm: usize = std::env::args()
        .nth(1)
        .and_then(|s| s.parse().ok())
        .unwrap_or(128);
    let stdin = io::stdin();
    let mut out = io::stdout().lock();
    for line in stdin.lock().lines() {
        let line = match line {
            Ok(l) => l,
            Err(e) => {
                eprintln!("read error: {e}");
                std::process::exit(2);
            }
        };
        if line.trim().is_empty() {
            continue;
        }
        match serde_json::from_str::<In>(&line) {
            Ok(rec) => {
                let m = stage3_minhash::minhash_for_text(&rec.text, num_perm);
                let o = Out {
                    id: rec.id,
                    hashvalues: m.hashvalues,
                };
                let _ = writeln!(out, "{}", serde_json::to_string(&o).unwrap());
            }
            Err(e) => {
                eprintln!("bad line: {e}");
                std::process::exit(1);
            }
        }
    }
}
