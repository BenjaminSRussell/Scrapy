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
    /// Raw string `error_code` values, in line order, that are not empty.
    /// Python maps them with `coerce_error_code` (dropping `OK` and unknowns).
    pub error_codes: Vec<String>,
    /// Lines starting with `{` that are not a JSON object (Python's `garbage`).
    pub garbage: usize,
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
    let mut error_codes = Vec::new();
    let mut garbage = 0usize;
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
                garbage += 1;
                continue;
            };
            let Some(map) = obj.as_object() else {
                garbage += 1;
                continue;
            };
            // Python: `error_code not in (None, "")` then `coerce_error_code(str(..))`.
            // No non-string value maps to a known code, so only strings are kept.
            if let Some(Value::String(code)) = map.get("error_code") {
                if !code.is_empty() {
                    error_codes.push(code.clone());
                }
            }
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
    Ok(Loaded {
        urls,
        checksum,
        error_codes,
        garbage,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn collects_error_codes_and_garbage() {
        let raw = b"{\"url\":\"https://a.edu/1\",\"error_code\":\"TIMEOUT\"}\n\
{\"error_code\":\"\"}\n{\"error_code\":null}\n{\"error_code\":5}\n\
{\"error_code\":\" ok \"}\n{broken\nhttps://a.edu/2\n";
        let got = load_sitemap_jsonl(raw).unwrap();
        assert_eq!(got.urls, ["https://a.edu/1", "https://a.edu/2"]);
        assert_eq!(got.error_codes, ["TIMEOUT", " ok "]);
        assert_eq!(got.garbage, 1);
    }
}
