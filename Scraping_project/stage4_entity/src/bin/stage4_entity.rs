//! JSONL driver for `stage4_entity`, used by the Python wrapper and parity tests.
//!
//! Requests, one JSON object per line:
//!
//! `{"op":"merge","prior":[[t,u],..],"new":[[t,u],..]}` -> `{"kept":[i,..]}`
//! `{"op":"signature","facts":[[t,u],..],"clusters":[[i,..],..]}` -> `{"signature":".."}`
//! `{"op":"citations","has_refs":[bool,..]}` -> `{"citations":[[n,i],..]}`
//! `{"op":"embed","summary":"..","numbers":[n,..]}` -> `{"text":".."}`
//! Errors reply `{"error":".."}`. A line that does not parse exits with status 1.
use serde::Deserialize;
use stage4_entity::{citation_map, cluster_signature, embed_citations, merge_keep};
use std::io::{self, BufRead, Write};

#[derive(Deserialize)]
#[serde(tag = "op", rename_all = "snake_case")]
enum Req {
    Merge {
        prior: Vec<(String, String)>,
        new: Vec<(String, String)>,
    },
    Signature {
        facts: Vec<(String, String)>,
        clusters: Vec<Vec<usize>>,
    },
    Citations {
        has_refs: Vec<bool>,
    },
    Embed {
        summary: String,
        numbers: Vec<usize>,
    },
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
        let reply = match req {
            Req::Merge { prior, new } => serde_json::json!({"kept": merge_keep(&prior, &new)}),
            Req::Signature { facts, clusters } => match cluster_signature(&facts, &clusters) {
                Ok(s) => serde_json::json!({"signature": s}),
                Err(e) => serde_json::json!({"error": format!("{e:?}")}),
            },
            Req::Citations { has_refs } => {
                serde_json::json!({"citations": citation_map(&has_refs)})
            }
            Req::Embed { summary, numbers } => {
                serde_json::json!({"text": embed_citations(&summary, &numbers)})
            }
        };
        let _ = writeln!(out, "{reply}");
        let _ = out.flush();
    }
}
