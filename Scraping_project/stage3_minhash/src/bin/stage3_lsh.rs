//! Stateful JSONL driver for `stage3_minhash::lsh`, used by the Python parity tests.
//!
//! Requests (one JSON object per line):
//! * `{"op":"params","threshold":t,"num_perm":n}` -> `{"b":..,"r":..}`
//! * `{"op":"open","threshold":t,"num_perm":n}` -> resets the index -> `{"bad_on_load":0}`
//! * `{"op":"is_similar","hashvalues":[..]}` -> `{"similar":bool}`
//! * `{"op":"add","key":k,"hashvalues":[..]}` -> `{"added":bool,"persist_failures":n}`
//!
//! Any error reply is `{"error":".."}`; a line that does not parse exits with status 1.
use serde::Deserialize;
use stage3_minhash::lsh::{optimal_param, FingerprintIndex, MemoryStore};
use std::io::{self, BufRead, Write};

#[derive(Deserialize)]
#[serde(tag = "op", rename_all = "snake_case")]
enum Req {
    Params { threshold: f64, num_perm: usize },
    Open { threshold: f64, num_perm: usize },
    IsSimilar { hashvalues: Vec<u64> },
    Add { key: String, hashvalues: Vec<u64> },
}

fn main() {
    let stdin = io::stdin();
    let mut out = io::stdout().lock();
    let mut index: Option<FingerprintIndex<MemoryStore>> = None;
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
        let reply = match req {
            Req::Params {
                threshold,
                num_perm,
            } => {
                if num_perm < 2 || !(0.0..=1.0).contains(&threshold) {
                    serde_json::json!({"error": "bad params"})
                } else {
                    let (b, r) = optimal_param(threshold, num_perm, 0.5, 0.5);
                    if b < 2 {
                        serde_json::json!({"error": "b < 2"})
                    } else {
                        serde_json::json!({"b": b, "r": r})
                    }
                }
            }
            Req::Open {
                threshold,
                num_perm,
            } => match FingerprintIndex::open(threshold, num_perm, MemoryStore::default()) {
                Ok(idx) => {
                    let bad = idx.bad_on_load;
                    index = Some(idx);
                    serde_json::json!({"bad_on_load": bad})
                }
                Err(e) => serde_json::json!({"error": format!("{e:?}")}),
            },
            Req::IsSimilar { hashvalues } => match index.as_ref() {
                Some(idx) => serde_json::json!({"similar": idx.is_similar(&hashvalues)}),
                None => serde_json::json!({"error": "not open"}),
            },
            Req::Add { key, hashvalues } => match index.as_mut() {
                Some(idx) => {
                    let added = idx.add(&key, &hashvalues);
                    serde_json::json!({"added": added, "persist_failures": idx.persist_failures})
                }
                None => serde_json::json!({"error": "not open"}),
            },
        };
        let _ = writeln!(out, "{}", reply);
        let _ = out.flush();
    }
}
