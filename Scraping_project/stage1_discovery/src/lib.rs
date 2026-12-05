//! Port of `discovery_handoff.load_sitemap_jsonl` and `checksum_urls`.
//!
//! A line object whose `url`/`loc` value is truthy but not a string would need
//! Python's `str()` of it; `Unsupported` is returned and the caller keeps Python.

use serde_json::Value;
use sha2::{Digest, Sha256};

#[derive(Debug, PartialEq)]
pub struct Loaded {
    pub urls: Vec<String>,
    pub checksum: String,
}

#[derive(Debug, PartialEq)]
pub struct Unsupported(pub String);

fn hex(bytes: &[u8]) -> String {
    Sha256::digest(bytes)
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect()
}

pub fn checksum_urls<S: AsRef<str>>(urls: &[S]) -> String {
    let mut v: Vec<&str> = urls.iter().map(|s| s.as_ref()).collect();
    v.sort_unstable();
    v.dedup();
    hex(v.join("\n").as_bytes())
}

/// Python `str.isspace` (what `str.strip()` removes).
fn is_py_space(c: char) -> bool {
    c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c)
}

/// Python `str.splitlines()` line boundaries.
fn is_line_break(c: char) -> bool {
    matches!(
        c,
        '\n' | '\r'
            | '\u{0b}'
            | '\u{0c}'
            | '\u{1c}'
            | '\u{1d}'
            | '\u{1e}'
            | '\u{85}'
            | '\u{2028}'
            | '\u{2029}'
    )
}

fn py_splitlines(text: &str) -> Vec<&str> {
    let mut out = Vec::new();
    let mut start = 0;
    let mut iter = text.char_indices().peekable();
    while let Some((i, c)) = iter.next() {
        if is_line_break(c) {
            out.push(&text[start..i]);
            let mut next = i + c.len_utf8();
            if c == '\r' {
                if let Some(&(j, '\n')) = iter.peek() {
                    iter.next();
                    next = j + 1;
                }
            }
            start = next;
        }
    }
    if start < text.len() {
        out.push(&text[start..]);
    }
    out
}

fn truthy_string(v: &Value) -> Result<Option<String>, Unsupported> {
    match v {
        Value::Null | Value::Bool(false) => Ok(None),
        Value::String(s) if s.is_empty() => Ok(None),
        Value::String(s) => Ok(Some(s.trim_matches(is_py_space).to_string())),
        other => Err(Unsupported(format!("non-string url value: {other}"))),
    }
}

pub fn load_sitemap_jsonl(raw: &[u8]) -> Result<Loaded, Unsupported> {
    let checksum = hex(raw);
    let text = String::from_utf8_lossy(raw);
    let mut urls = Vec::new();
    for line in py_splitlines(&text) {
        let line = line.trim_matches(is_py_space);
        if line.is_empty() {
            continue;
        }
        if line.starts_with('{') {
            let Ok(obj) = serde_json::from_str::<Value>(line) else {
                // Python's json accepts NaN/Infinity and lone surrogate escapes; serde does not.
                let l = line.to_ascii_lowercase();
                if l.contains("nan") || l.contains("infinity") || l.contains("\\ud") {
                    return Err(Unsupported("json dialect difference".into()));
                }
                continue;
            };
            let Some(map) = obj.as_object() else { continue };
            let first = match map.get("url") {
                Some(v) => truthy_string(v)?,
                None => None,
            };
            let url = match first {
                Some(u) => Some(u),
                None => match map.get("loc") {
                    Some(v) => truthy_string(v)?,
                    None => None,
                },
            };
            if let Some(u) = url {
                urls.push(u);
            }
        } else if line.starts_with("http://") || line.starts_with("https://") {
            urls.push(line.to_string());
        }
    }
    Ok(Loaded { urls, checksum })
}
