//! JSONL filter. `{"id":..,"path":".."}` ->
//! `{"id":..,"urls":[..],"checksum":"..","error_codes":[..],"garbage":N}`,
//! or `{"id":..,"unsupported":".."}` / `{"id":..,"error":".."}`.
use serde::Deserialize;
use std::io::{self, BufRead, Write};

#[derive(Deserialize)]
struct In {
    #[serde(default)]
    id: serde_json::Value,
    path: String,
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
        let v = match std::fs::read(&r.path) {
            Err(e) => serde_json::json!({"id": r.id, "error": e.to_string()}),
            Ok(raw) => match stage1_discovery::load_sitemap_jsonl(&raw) {
                Ok(l) => serde_json::json!({
                    "id": r.id,
                    "urls": l.urls,
                    "checksum": l.checksum,
                    "error_codes": l.error_codes,
                    "garbage": l.garbage,
                }),
                Err(u) => serde_json::json!({"id": r.id, "unsupported": u.0}),
            },
        };
        let _ = writeln!(out, "{v}");
        let _ = out.flush();
    }
}
