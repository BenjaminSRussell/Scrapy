//! Port of `src/stage1/content_policy.py::classify` (#662).
//!
//! Inputs are the raw Content-Type header bytes (or None) and the response body.
//! Header bytes are decoded as latin-1, as Python does for bytes headers.

pub mod section_noise;

pub const HTML_MEDIA_TYPES: [&str; 2] = ["text/html", "application/xhtml+xml"];
const BINARY_MAGIC: [&[u8]; 12] = [
    b"%PDF-",
    b"PK\x03\x04",
    b"\x89PNG\r\n\x1a\n",
    b"\xff\xd8\xff",
    b"GIF87a",
    b"GIF89a",
    b"\x1f\x8b",
    b"Rar!",
    b"7z\xbc\xaf",
    b"\x00\x00\x01\x00",
    b"OggS",
    b"ID3",
];
const HTML_STARTS: [&[u8]; 5] = [b"<!doctype html", b"<html", b"<head", b"<body", b"<?xml"];
pub const SNIFF_BYTES: usize = 1024;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ContentDecision {
    pub parse_html: bool,
    pub reason: String,
    pub media_type: String,
}

/// Python `str.isspace()` for latin-1 code points (includes \x1c-\x1f, which Rust's `is_whitespace` does not).
fn is_py_space(c: char) -> bool {
    c.is_whitespace() || ('\x1c'..='\x1f').contains(&c)
}

/// Python `bytes.lstrip(b"\xef\xbb\xbf \t\r\n")`.
fn lstrip_sniff(bytes: &[u8]) -> &[u8] {
    let mut i = 0;
    while i < bytes.len() && matches!(bytes[i], 0xef | 0xbb | 0xbf | b' ' | b'\t' | b'\r' | b'\n') {
        i += 1;
    }
    &bytes[i..]
}

/// Python `bytes.strip()` (ASCII whitespace: space, \t, \n, \r, \x0b, \x0c).
fn is_blank(body: &[u8]) -> bool {
    body.iter()
        .all(|b| matches!(b, b' ' | b'\t' | b'\n' | b'\r' | 0x0b | 0x0c))
}

/// `media_type`: split at ';' then ',', drop all whitespace, lowercase.
#[must_use]
pub fn media_type(raw: Option<&[u8]>) -> String {
    let Some(raw) = raw else { return String::new() };
    let text: String = raw.iter().map(|&b| b as char).collect();
    let value = text.split(';').next().unwrap_or("");
    let value = value.split(',').next().unwrap_or("");
    value
        .chars()
        .filter(|c| !is_py_space(*c))
        .collect::<String>()
        .to_lowercase()
}

#[must_use]
pub fn looks_binary(body: &[u8]) -> bool {
    let head = &body[..body.len().min(SNIFF_BYTES)];
    let stripped = lstrip_sniff(head);
    if BINARY_MAGIC.iter().any(|m| stripped.starts_with(m)) {
        return true;
    }
    if head.starts_with(b"\xff\xfe") || head.starts_with(b"\xfe\xff") {
        return false;
    }
    head.contains(&0)
}

#[must_use]
pub fn looks_like_html(body: &[u8]) -> bool {
    let head = lstrip_sniff(&body[..body.len().min(SNIFF_BYTES)]).to_ascii_lowercase();
    HTML_STARTS.iter().any(|s| head.starts_with(s)) || head.windows(5).any(|w| w == b"<html")
}

#[must_use]
pub fn classify(
    content_type: Option<&[u8]>,
    body: &[u8],
    is_text_response: bool,
) -> ContentDecision {
    let mt = media_type(content_type);
    let decision = |parse_html: bool, reason: String| ContentDecision {
        parse_html,
        reason,
        media_type: mt.clone(),
    };
    if is_blank(body) {
        return decision(false, "empty_body".into());
    }
    if HTML_MEDIA_TYPES.contains(&mt.as_str()) {
        if looks_binary(body) {
            return decision(false, "binary_body_mislabeled".into());
        }
    } else if mt.is_empty() {
        if looks_binary(body) {
            return decision(false, "binary_body".into());
        }
        if !looks_like_html(body) {
            return decision(false, "missing_content_type".into());
        }
        // sniffed HTML: falls through to the text-response check below
    } else {
        return decision(false, format!("non_html:{mt}"));
    }
    let reason = if HTML_MEDIA_TYPES.contains(&mt.as_str()) {
        "html"
    } else {
        "sniffed_html"
    };
    if !is_text_response {
        return decision(false, "not_text_response".into());
    }
    decision(true, reason.into())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn media_type_normalises() {
        assert_eq!(media_type(Some(b" Text/HTML ; charset=utf-8")), "text/html");
        assert_eq!(media_type(Some(b"text/html,application/json")), "text/html");
        assert_eq!(media_type(Some(b"te xt/ht\x1cml")), "text/html");
        assert_eq!(media_type(None), "");
    }

    #[test]
    fn decisions_match_python_cases() {
        assert_eq!(
            classify(Some(b"text/html"), b"  \n", true).reason,
            "empty_body"
        );
        assert_eq!(
            classify(Some(b"text/html"), b"<html></html>", true).reason,
            "html"
        );
        assert_eq!(
            classify(Some(b"text/html"), b"%PDF-1.4", true).reason,
            "binary_body_mislabeled"
        );
        assert_eq!(
            classify(None, b"<!DOCTYPE html><p>x", true).reason,
            "sniffed_html"
        );
        assert_eq!(
            classify(None, b"just text", true).reason,
            "missing_content_type"
        );
        assert_eq!(
            classify(None, b"\x89PNG\r\n\x1a\nxx", true).reason,
            "binary_body"
        );
        assert_eq!(
            classify(Some(b"application/json"), b"{}", true).reason,
            "non_html:application/json"
        );
        assert_eq!(
            classify(Some(b"text/html"), b"<html>", false).reason,
            "not_text_response"
        );
        assert!(classify(Some(b"text/html"), b"<html>", true).parse_html);
    }
}
