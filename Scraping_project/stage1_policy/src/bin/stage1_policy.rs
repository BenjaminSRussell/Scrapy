//! JSONL driver for `stage1_policy::classify`, used by the Python wrapper and parity tests.
//!
//! Request per line: `{"ct": hex-or-null, "body": hex, "text": bool}`
//! Reply: `{"parse_html": bool, "reason": "...", "media_type": "..."}`
//! A line that does not parse exits with status 1.
use serde::Deserialize;
use std::io::{self, BufRead, Write};

#[derive(Deserialize)]
struct Req {
    ct: Option<String>,
    body: String,
    text: bool,
}

fn unhex(s: &str) -> Option<Vec<u8>> {
    if !s.len().is_multiple_of(2) {
        return None;
    }
    (0..s.len())
        .step_by(2)
        .map(|i| u8::from_str_radix(&s[i..i + 2], 16).ok())
        .collect()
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
        let req: Req = match serde_json::from_str(&line) {
            Ok(r) => r,
            Err(e) => {
                eprintln!("bad line: {e}");
                std::process::exit(1);
            }
        };
        let (Some(body), ct) = (unhex(&req.body), req.ct.as_deref().map(unhex)) else {
            std::process::exit(1);
        };
        let ct = match ct {
            Some(Some(bytes)) => Some(bytes),
            Some(None) => std::process::exit(1),
            None => None,
        };
        let d = stage1_policy::classify(ct.as_deref(), &body, req.text);
        let _ = writeln!(
            out,
            "{}",
            serde_json::json!({"parse_html": d.parse_html, "reason": d.reason, "media_type": d.media_type})
        );
        let _ = out.flush();
    }
}
