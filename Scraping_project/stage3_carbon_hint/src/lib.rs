//! Port of the pure document helpers in `src/stage3/carbon_hint.py` (#769): `_enabled_scalar`,
//! `carbon_hint_enabled(document)` and `delay_window_minutes(document)`. The config file read and the
//! YAML parse stay in Python. Documents arrive as JSON, so the document argument is a `Value`.
use serde_json::{Map, Value};

pub mod wire;

/// `str.isspace()` for one char. Python also counts \x1c-\x1f, which Rust's `is_whitespace` does not.
#[must_use]
pub fn py_isspace(c: char) -> bool {
    c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c)
}

fn py_strip(s: &str) -> &str {
    s.trim_matches(py_isspace)
}

fn py_rstrip(s: &str) -> &str {
    s.trim_end_matches(py_isspace)
}

/// `str.splitlines()` without line ends: \n, \r, \r\n, \v, \f, \x1c, \x1d, \x1e, \x85,  ,  .
#[must_use]
pub fn py_splitlines(text: &str) -> Vec<&str> {
    let mut out = Vec::new();
    let mut start = 0;
    let mut iter = text.char_indices().peekable();
    while let Some((i, c)) = iter.next() {
        let end_of_line = match c {
            '\r' => {
                if let Some(&(_, '\n')) = iter.peek() {
                    iter.next();
                }
                true
            }
            '\n' | '\u{b}' | '\u{c}' | '\u{1c}' | '\u{1d}' | '\u{1e}' | '\u{85}' | '\u{2028}'
            | '\u{2029}' => true,
            _ => false,
        };
        if end_of_line {
            out.push(&text[start..i]);
            start = iter.peek().map_or(text.len(), |&(j, _)| j);
        }
    }
    if start < text.len() {
        out.push(&text[start..]);
    }
    out
}

/// The token of `^enabled:\s*(\S+)\s*$` applied to an already left-stripped body.
fn enabled_token(body: &str) -> Option<&str> {
    let rest = body
        .strip_prefix("enabled:")?
        .trim_start_matches(py_isspace);
    let end = rest.find(py_isspace).unwrap_or(rest.len());
    if end == 0 {
        return None;
    }
    if py_strip(&rest[end..]).is_empty() {
        Some(&rest[..end])
    } else {
        None
    }
}

/// `_enabled_scalar(text)`: raw `enabled` token under `carbon_scheduling`, comments stripped.
#[must_use]
pub fn enabled_scalar(text: &str) -> Option<String> {
    let mut in_section = false;
    let mut section_indent = 0usize;
    for line in py_splitlines(text) {
        let code = line.split_once('#').map_or(line, |(head, _)| head);
        let code = py_rstrip(code);
        if py_strip(code).is_empty() {
            continue;
        }
        let body = code.trim_start_matches(' ');
        let indent = code.len() - body.len();
        if !in_section {
            if body.starts_with("carbon_scheduling:") {
                in_section = true;
                section_indent = indent;
            }
            continue;
        }
        if indent <= section_indent {
            break;
        }
        if let Some(token) = enabled_token(body) {
            return Some(token.to_string());
        }
    }
    None
}

fn section(document: &Value) -> Option<&Map<String, Value>> {
    document.get("carbon_scheduling")?.as_object()
}

/// `carbon_hint_enabled(document)` for a document (not None): true only for boolean true.
#[must_use]
pub fn carbon_hint_enabled(document: &Value) -> bool {
    section(document).and_then(|s| s.get("enabled")) == Some(&Value::Bool(true))
}

/// `delay_window_minutes(document)`: a non-negative JSON integer, else None (bool and float rejected).
#[must_use]
pub fn delay_window_minutes(document: &Value) -> Option<i64> {
    match section(document)?.get("delay_window_minutes")? {
        Value::Number(n) => n.as_i64().filter(|m| *m >= 0),
        _ => None,
    }
}
