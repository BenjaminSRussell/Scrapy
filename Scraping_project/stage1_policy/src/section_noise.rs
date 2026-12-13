//! Port of `section_of` and `looks_like_trap` from `src/stage1/section_noise.py` (#26).
//!
//! URL splitting follows Python's `urllib.parse.urlparse`: leading C0/space stripped, tab/CR/LF
//! removed, scheme, netloc, fragment, query, then `;params` on the last path segment for the
//! schemes in `uses_params`. `parse_qsl(keep_blank_values=True)` and `unquote_plus` are emulated
//! for the query. `SectionNoiseTracker` (the counters and the URL-value assessor) stays in Python.

use regex::Regex;
use std::collections::HashSet;
use std::sync::OnceLock;

const USES_PARAMS: &[&str] = &[
    "", "ftp", "hdl", "prospero", "http", "imap", "https", "shttp", "rtsp", "rtspu", "sip", "sips",
    "mms", "sftp", "tel",
];
const TRAP_PARAMS: &[&str] = &[
    "date",
    "day",
    "month",
    "year",
    "week",
    "start",
    "end",
    "time",
    "sort",
    "order",
    "orderby",
    "sortby",
    "dir",
    "filter",
    "facet",
    "view",
    "display",
    "layout",
    "format",
    "print",
    "share",
    "replytocom",
    "sessionid",
    "sid",
    "phpsessid",
    "jsessionid",
    "utm_source",
    "utm_medium",
    "utm_campaign",
];
const MAX_PARAMS: usize = 3;

/// The parts of `urlparse(url)` this module uses.
struct Parsed {
    netloc: String,
    path: String,
    query: String,
}

fn dated_path() -> &'static Regex {
    static R: OnceLock<Regex> = OnceLock::new();
    R.get_or_init(|| {
        Regex::new(r"/(19|20)\d{2}/(0?[1-9]|1[0-2])(/(0?[1-9]|[12]\d|3[01]))?(/|$)").unwrap()
    })
}

fn parse(url: &str) -> Parsed {
    // urlsplit: strip leading C0 controls/space, remove tab, CR and LF everywhere.
    let cleaned: String = url
        .trim_start_matches(|c: char| c <= ' ')
        .chars()
        .filter(|c| !matches!(c, '\t' | '\r' | '\n'))
        .collect();
    let mut rest = cleaned.as_str();

    // scheme: alpha then [alnum+-.]* then ':' (only when the prefix is a valid scheme)
    let mut scheme = String::new();
    if let Some(i) = rest.find(':') {
        let prefix = &rest[..i];
        let mut chars = prefix.chars();
        let valid = matches!(chars.next(), Some(c) if c.is_ascii_alphabetic())
            && prefix
                .chars()
                .all(|c| c.is_ascii_alphanumeric() || matches!(c, '+' | '-' | '.'));
        if i > 0 && valid {
            scheme = prefix.to_ascii_lowercase();
            rest = &rest[i + 1..];
        }
    }

    // netloc: after '//', up to the first of '/', '?', '#'
    let mut netloc = String::new();
    if let Some(after) = rest.strip_prefix("//") {
        let end = after.find(['/', '?', '#']).unwrap_or(after.len());
        netloc = after[..end].to_string();
        rest = &after[end..];
    }

    // fragment is split before the query
    if let Some(i) = rest.find('#') {
        rest = &rest[..i];
    }
    let (mut path, query) = match rest.find('?') {
        Some(i) => (rest[..i].to_string(), rest[i + 1..].to_string()),
        None => (rest.to_string(), String::new()),
    };

    // urlparse: `;params` after the last '/' (only for schemes in uses_params)
    if USES_PARAMS.contains(&scheme.as_str()) && path.contains(';') {
        let idx = if path.contains('/') {
            path.rfind('/')
                .and_then(|slash| path[slash..].find(';').map(|i| slash + i))
        } else {
            path.find(';')
        };
        if let Some(i) = idx {
            path.truncate(i);
        }
    }
    Parsed {
        netloc,
        path,
        query,
    }
}

/// Percent-decoding as `urllib.parse.unquote` (UTF-8, invalid bytes replaced).
fn unquote(s: &str) -> String {
    let b = s.as_bytes();
    let mut out = Vec::with_capacity(b.len());
    let mut i = 0;
    while i < b.len() {
        if b[i] == b'%' && i + 2 < b.len() {
            if let Some(v) = std::str::from_utf8(&b[i + 1..i + 3])
                .ok()
                .and_then(|h| u8::from_str_radix(h, 16).ok())
            {
                out.push(v);
                i += 3;
                continue;
            }
        }
        out.push(b[i]);
        i += 1;
    }
    String::from_utf8_lossy(&out).into_owned()
}

/// `parse_qsl(query, keep_blank_values=True)`: `&`-separated, empty pieces skipped.
fn parse_qsl(query: &str) -> Vec<(String, String)> {
    query
        .split('&')
        .filter(|piece| !piece.is_empty())
        .map(|piece| {
            let (name, value) = piece.split_once('=').unwrap_or((piece, ""));
            (
                unquote(&name.replace('+', " ")),
                unquote(&value.replace('+', " ")),
            )
        })
        .collect()
}

/// `section_of(url)`: `netloc.lower()` + "/" + first non-empty path segment, lowercased.
#[must_use]
pub fn section_of(url: &str) -> String {
    let p = parse(url);
    let segment = p.path.split('/').find(|s| !s.is_empty()).unwrap_or("");
    format!("{}/{}", p.netloc.to_lowercase(), segment.to_lowercase())
}

/// `looks_like_trap(url)`: dated archive paths, too many query parameters, trap parameter
/// names, or a repeating relative-link path.
#[must_use]
pub fn looks_like_trap(url: &str) -> bool {
    let p = parse(url);
    let path = p.path.to_lowercase();
    if dated_path().is_match(&path) {
        return true;
    }
    let params = parse_qsl(&p.query);
    if params.len() > MAX_PARAMS {
        return true;
    }
    if params
        .iter()
        .any(|(k, _)| TRAP_PARAMS.contains(&k.to_lowercase().as_str()))
    {
        return true;
    }
    let segments: Vec<&str> = path.split('/').filter(|s| !s.is_empty()).collect();
    let unique: HashSet<&str> = segments.iter().copied().collect();
    segments.len() >= 4 && unique.len() <= segments.len() / 2
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn section_basic() {
        assert_eq!(
            section_of("https://Events.UConn.edu/Calendar/x"),
            "events.uconn.edu/calendar"
        );
        assert_eq!(section_of("https://a.edu/"), "a.edu/");
    }

    #[test]
    fn trap_basic() {
        assert!(looks_like_trap("https://a.edu/news/2021/03/story"));
        assert!(looks_like_trap("https://a.edu/list?sort=asc"));
        assert!(!looks_like_trap("https://a.edu/people/jane-doe"));
        assert!(looks_like_trap("https://a.edu/a/b/a/b/a/b"));
        assert!(!looks_like_trap("https://a.edu/a/b/a/b/x"));
    }
}
