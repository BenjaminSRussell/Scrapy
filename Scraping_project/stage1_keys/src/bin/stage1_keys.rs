//! `stage1_keys` reads one request per line on stdin: `{"op":...,"args":{...}}` and writes
//! `{"ok":bool,"value":...,"error":null}` per line. Canonical JSON, ASCII escaped.
use serde_json::{json, Value};
use stage1_keys::{mutex_key, seen_claim_key, site_key, url_hash};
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
                let _ = write!(out, "{}u{:04x}", char::from(92u8), u);
            }
        }
    }
    out
}

fn run(op: &str, a: &Value) -> Result<Value, String> {
    let s = |k: &str| a[k].as_str().unwrap_or("").to_string();
    match op {
        "url_hash" => Ok(json!(url_hash(&s("url")))),
        "site_key" => site_key(&s("url_or_host")).map(|v| json!(v)),
        "seen_claim_key" => {
            seen_claim_key(&s("site"), &s("hashed"), a["job_id"].as_str()).map(|v| json!(v))
        }
        "mutex_key" => mutex_key(&s("site"), &s("job_id")).map(|v| json!(v)),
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
