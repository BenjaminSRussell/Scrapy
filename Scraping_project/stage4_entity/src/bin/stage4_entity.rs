//! JSONL driver for `stage4_entity`, used by the Python wrapper and parity tests.
//!
//! Requests, one JSON object per line:
//!
//! `{"op":"merge","prior":[[t,u],..],"new":[[t,u],..]}` -> `{"kept":[i,..]}`
//! `{"op":"signature","facts":[[t,u],..],"clusters":[[i,..],..]}` -> `{"signature":".."}`
//! `{"op":"citations","has_refs":[bool,..]}` -> `{"citations":[[n,i],..]}`
//! `{"op":"embed","summary":"..","numbers":[n,..]}` -> `{"text":".."}`
//! `{"op":"cluster","matrix":[["<16 hex>",..],..],"threshold":"<16 hex>","dtype":"float32"|"float64"}`
//!   -> `{"clusters":[[j,..],..]}` (floats as the hex of their IEEE-754 f64 bits)
//! `{"op":"sentences","content":"..","entity_name":"..","min_len":n,"max_len":n}` -> `{"sentences":[..]}`
//! Errors reply `{"error":".."}`. A line that does not parse exits with status 1.
use serde::Deserialize;
use stage4_entity::{
    citation_map, cluster_greedy, cluster_signature, embed_citations, entity_sentences, merge_keep,
    Precision,
};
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
    Cluster {
        matrix: Vec<Vec<String>>,
        threshold: String,
        dtype: String,
    },
    Sentences {
        content: String,
        entity_name: String,
        min_len: i64,
        max_len: i64,
    },
}

fn f64_from_hex(h: &str) -> Result<f64, String> {
    u64::from_str_radix(h, 16)
        .map(f64::from_bits)
        .map_err(|e| format!("bad float {h:?}: {e}"))
}

fn cluster(
    matrix: &[Vec<String>],
    threshold: &str,
    dtype: &str,
) -> Result<Vec<Vec<usize>>, String> {
    let precision = match dtype {
        "float32" => Precision::F32,
        "float64" => Precision::F64,
        other => return Err(format!("unsupported dtype {other}")),
    };
    let n = matrix.len();
    let mut sim = Vec::with_capacity(n);
    for row in matrix {
        if row.len() != n {
            return Err("matrix is not square".into());
        }
        sim.push(
            row.iter()
                .map(|h| f64_from_hex(h))
                .collect::<Result<Vec<_>, _>>()?,
        );
    }
    Ok(cluster_greedy(&sim, f64_from_hex(threshold)?, precision))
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
            Req::Cluster {
                matrix,
                threshold,
                dtype,
            } => match cluster(&matrix, &threshold, &dtype) {
                Ok(c) => serde_json::json!({"clusters": c}),
                Err(e) => serde_json::json!({"error": e}),
            },
            Req::Sentences {
                content,
                entity_name,
                min_len,
                max_len,
            } => {
                if !content.is_ascii() || !entity_name.is_ascii() {
                    serde_json::json!({"error": "declined: non-ASCII"})
                } else {
                    serde_json::json!({"sentences": entity_sentences(&content, &entity_name, min_len, max_len)})
                }
            }
        };
        let _ = writeln!(out, "{reply}");
        let _ = out.flush();
    }
}
