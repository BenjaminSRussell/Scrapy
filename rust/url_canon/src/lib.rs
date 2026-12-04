//! Rust port of `Scraping_project/src/utils/url_canon.py` (#728, #207).
//!
//! Rules match the Python module: only http/https URLs with a host are
//! canonical; fragments are dropped; default ports 80 (http) and 443 (https)
//! are dropped; the host is lowercased and IDNA-encoded; the path is
//! lowercased and only unreserved-character escapes are decoded; trailing
//! slashes are stripped except the root; tracking parameters are removed and
//! the remaining query parameters are sorted. `canonicalize_url` is idempotent.
//!
//! Quirks kept on purpose so `url_hash` values stay identical to the Python
//! hashes already in the lake: path parameters after `;` in the last path
//! segment are dropped (`/a;b` becomes `/a`), as `urllib.parse.urlparse` does.
//!
//! Known differences: the host is mapped with UTS #46 (the `idna` crate), while
//! Python's `idna` codec uses IDNA 2003, so a few characters (for example the
//! final sigma) can encode differently. The parity fixture in
//! `tests/fixtures/parity.tsv` pins the agreed outputs.

use sha2::{Digest, Sha256};
use std::collections::BTreeMap;
use unicode_normalization::UnicodeNormalization;

/// Query keys removed from canonical URLs. `utm_*` is matched by prefix too.
pub const TRACKING_PARAMS: &[&str] = &[
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "fbclid",
    "gclid",
    "msclkid",
    "ref",
    "source",
    "campaign",
    "_ga",
    "_gid",
    "_gl",
];

/// Bytes left literal when percent-encoding a path (RFC 3986 pchar, "/", "%").
const PATH_SAFE: &[u8] = b"/:@!$&'()*+,;=-._~%";

fn is_tracking(key: &str) -> bool {
    let k = key.to_lowercase();
    TRACKING_PARAMS.contains(&k.as_str()) || k.starts_with("utm_")
}

fn is_unreserved(b: u8) -> bool {
    b.is_ascii_alphanumeric() || matches!(b, b'-' | b'.' | b'_' | b'~')
}

fn hex_val(b: u8) -> Option<u8> {
    match b {
        b'0'..=b'9' => Some(b - b'0'),
        b'a'..=b'f' => Some(b - b'a' + 10),
        b'A'..=b'F' => Some(b - b'A' + 10),
        _ => None,
    }
}

/// `urllib.parse.unquote` semantics: bad escapes stay literal, invalid UTF-8 becomes U+FFFD.
fn percent_decode_lossy(s: &str) -> String {
    let b = s.as_bytes();
    let mut out = Vec::with_capacity(b.len());
    let mut i = 0;
    while i < b.len() {
        if b[i] == b'%' && i + 2 < b.len() {
            if let (Some(h), Some(l)) = (hex_val(b[i + 1]), hex_val(b[i + 2])) {
                out.push(h * 16 + l);
                i += 3;
                continue;
            }
        }
        out.push(b[i]);
        i += 1;
    }
    String::from_utf8_lossy(&out).into_owned()
}

/// `urllib.parse.quote_plus` with an empty safe set.
fn encode_query_component(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    for b in s.bytes() {
        if is_unreserved(b) {
            out.push(b as char);
        } else if b == b' ' {
            out.push('+');
        } else {
            out.push_str(&format!("%{b:02X}"));
        }
    }
    out
}

/// `parse_qs(keep_blank_values=True)`, drop tracking keys, sort, `urlencode(doseq=True)`.
fn canonical_query(query: &str) -> String {
    let mut params: BTreeMap<String, Vec<String>> = BTreeMap::new();
    for segment in query.split('&') {
        if segment.is_empty() {
            continue;
        }
        let (name, value) = segment.split_once('=').unwrap_or((segment, ""));
        let name = percent_decode_lossy(&name.replace('+', " "));
        let value = percent_decode_lossy(&value.replace('+', " "));
        params.entry(name).or_default().push(value);
    }
    params
        .iter()
        .filter(|(key, _)| !is_tracking(key))
        .flat_map(|(key, values)| {
            values.iter().map(move |v| {
                format!(
                    "{}={}",
                    encode_query_component(key),
                    encode_query_component(v)
                )
            })
        })
        .collect::<Vec<_>>()
        .join("&")
}

/// NFKC + UTF-8 percent-encoding for non-ASCII paths; decode only unreserved escapes (#207).
fn canonical_path(path: &str) -> String {
    let quoted = if path.is_ascii() {
        path.to_string()
    } else {
        let nfkc: String = path.nfkc().collect();
        let mut q = String::with_capacity(nfkc.len() * 3);
        for b in nfkc.bytes() {
            if b.is_ascii_alphanumeric() || b"_.-~".contains(&b) || PATH_SAFE.contains(&b) {
                q.push(b as char);
            } else {
                q.push_str(&format!("%{b:02X}"));
            }
        }
        q
    };
    if !quoted.contains('%') {
        return quoted;
    }
    // `quoted` is ASCII at this point, so byte indexing is safe.
    let b = quoted.as_bytes();
    let mut out = String::with_capacity(quoted.len());
    let mut i = 0;
    while i < b.len() {
        if b[i] == b'%' && i + 2 < b.len() {
            if let (Some(h), Some(l)) = (hex_val(b[i + 1]), hex_val(b[i + 2])) {
                let v = h * 16 + l;
                if is_unreserved(v) {
                    out.push(v as char);
                } else {
                    out.push_str(&quoted[i..i + 3]);
                }
                i += 3;
                continue;
            }
        }
        out.push(b[i] as char);
        i += 1;
    }
    out
}

/// Lowercase, NFKC + IDNA (punycode) host. `None` if it cannot be encoded (#207).
fn canonical_host(host: &str) -> Option<String> {
    let host = if host == "." || host.is_empty() {
        host
    } else {
        host.trim_end_matches('.')
    };
    let host = if host.is_ascii() {
        let lower = host.to_ascii_lowercase();
        if !lower.contains("xn--") {
            return Some(lower);
        }
        lower
    } else {
        host.to_string()
    };
    let normalized: String = host
        .nfkc()
        .collect::<String>()
        .to_lowercase()
        .replace('\u{3002}', ".");
    let mut labels = Vec::new();
    for label in normalized.split('.') {
        if label.is_empty() {
            labels.push(String::new());
        } else if label.is_ascii() {
            if label.len() > 63 {
                return None;
            }
            labels.push(label.to_string());
        } else {
            labels.push(idna::domain_to_ascii(label).ok()?);
        }
    }
    Some(labels.join("."))
}

fn canonical_netloc(netloc: &str) -> Option<String> {
    let (userinfo, at, hostport) = match netloc.rfind('@') {
        Some(i) => (&netloc[..i], "@", &netloc[i + 1..]),
        None => ("", "", netloc),
    };
    if hostport.starts_with('[') {
        // IPv6 literal: lowercase the whole thing, as the Python code does.
        return Some(format!("{userinfo}{at}{hostport}").to_lowercase());
    }
    let (mut host, mut colon, mut port) = match hostport.rfind(':') {
        Some(i) => (&hostport[..i], ":", &hostport[i + 1..]),
        None => (hostport, "", ""),
    };
    if !colon.is_empty() && (port.is_empty() || !port.chars().all(|c| c.is_ascii_digit())) {
        host = hostport;
        colon = "";
        port = "";
    }
    let canon = canonical_host(host)?;
    if canon.is_empty() {
        return None;
    }
    Some(format!(
        "{}{}{}{}",
        format!("{userinfo}{at}").to_lowercase(),
        canon,
        colon,
        port
    ))
}

/// Canonical form of `url`, or `None` if it is not an http(s) URL with a host.
pub fn canonicalize_url(url: &str) -> Option<String> {
    let cleaned: String = url
        .trim()
        .chars()
        .filter(|c| !matches!(c, '\t' | '\r' | '\n'))
        .collect();
    let s = cleaned.trim_start_matches(|c: char| c <= ' ');

    // Scheme: ASCII letter, then letters, digits, "+", "-", "."; followed by ":".
    let colon = s.find(':')?;
    let raw_scheme = &s[..colon];
    let valid_scheme = raw_scheme.starts_with(|c: char| c.is_ascii_alphabetic())
        && raw_scheme
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || matches!(c, '+' | '-' | '.'));
    if !valid_scheme {
        return None;
    }
    let scheme = raw_scheme.to_ascii_lowercase();
    if scheme != "http" && scheme != "https" {
        return None;
    }

    // Authority ends at the first "/", "?" or "#".
    let rest = s[colon + 1..].strip_prefix("//")?;
    let netloc_end = rest.find(['/', '?', '#']).unwrap_or(rest.len());
    let netloc = &rest[..netloc_end];
    if netloc.contains('[') != netloc.contains(']') {
        return None;
    }
    let remainder = rest[netloc_end..].split('#').next().unwrap_or("");
    let (mut path, query) = match remainder.find('?') {
        Some(i) => (&remainder[..i], &remainder[i + 1..]),
        None => (remainder, ""),
    };
    // urllib splits ";params" off the last path segment; the canonical form never keeps them.
    let start = path.rfind('/').unwrap_or(0);
    if let Some(j) = path[start..].find(';') {
        path = &path[..start + j];
    }

    if netloc.is_empty() {
        return None;
    }
    let netloc = canonical_netloc(netloc)?;
    let netloc = if scheme == "http" && netloc.ends_with(":80") {
        netloc[..netloc.len() - 3].to_string()
    } else if scheme == "https" && netloc.ends_with(":443") {
        netloc[..netloc.len() - 4].to_string()
    } else {
        netloc
    };

    let path = if path.is_empty() { "/" } else { path };
    let mut path = canonical_path(path).to_lowercase();
    if path.len() > 1 && path.ends_with('/') {
        let trimmed = path.trim_end_matches('/');
        path = if trimmed.is_empty() {
            "/".to_string()
        } else {
            trimmed.to_string()
        };
    }

    let query = if query.is_empty() {
        String::new()
    } else {
        canonical_query(query)
    };
    let mut out = format!("{scheme}://{netloc}{path}");
    if !query.is_empty() {
        out.push('?');
        out.push_str(&query);
    }
    Some(out)
}

/// Canonical URL, falling back to the input for non-http(s) strings.
pub fn canonical_or_raw(url: &str) -> String {
    canonicalize_url(url).unwrap_or_else(|| url.to_string())
}

/// The pipeline-wide `url_hash`: first 16 hex chars of SHA-256 over the canonical URL.
pub fn url_hash(url: &str) -> String {
    let digest = Sha256::digest(canonical_or_raw(url).as_bytes());
    digest.iter().take(8).map(|b| format!("{b:02x}")).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    const CANON: &str = "https://uconn.edu/admissions";

    #[test]
    fn variants_share_canonical_url_and_hash() {
        let variants = [
            "https://UConn.EDU/Admissions/",
            "https://uconn.edu/admissions",
            "https://uconn.edu:443/admissions/",
            "https://uconn.edu/admissions?utm_source=email&utm_medium=x",
            "https://uconn.edu/admissions/?fbclid=abc#apply",
            "HTTPS://uconn.edu/admissions?utm_custom_thing=1",
        ];
        for v in variants {
            assert_eq!(canonicalize_url(v).as_deref(), Some(CANON), "variant {v}");
            assert_eq!(url_hash(v), url_hash(CANON), "variant {v}");
        }
    }

    #[test]
    fn trailing_slash_host_case_and_utm() {
        assert_eq!(
            canonicalize_url("http://Example.edu:80/a/b/").as_deref(),
            Some("http://example.edu/a/b")
        );
        assert_eq!(
            canonicalize_url("https://example.edu/").as_deref(),
            Some("https://example.edu/")
        );
        assert_eq!(
            canonicalize_url("https://example.edu").as_deref(),
            Some("https://example.edu/")
        );
        assert_eq!(
            canonicalize_url("https://x.edu/p?b=2&a=1&utm_campaign=z").as_deref(),
            Some("https://x.edu/p?a=1&b=2")
        );
    }

    #[test]
    fn non_tracking_params_kept() {
        assert_eq!(
            canonicalize_url("https://x.edu/s?reference=7&sources=all").as_deref(),
            Some("https://x.edu/s?reference=7&sources=all")
        );
    }

    #[test]
    fn non_http_rejected() {
        for bad in [
            "mailto:a@b.edu",
            "javascript:void(0)",
            "/relative/path",
            "",
            "ftp://x.edu/f",
        ] {
            assert_eq!(canonicalize_url(bad), None, "input {bad:?}");
            assert_eq!(canonical_or_raw(bad), bad);
        }
    }

    #[test]
    fn idempotent() {
        for v in [
            "https://UConn.EDU/Admissions/",
            "https://x.edu/a?z=1&a=%20x+y",
            "https://[2001:DB8::1]:8443/y/",
        ] {
            let once = canonicalize_url(v).unwrap();
            assert_eq!(canonicalize_url(&once).unwrap(), once);
        }
    }

    #[test]
    fn unicode_host_is_punycoded() {
        assert_eq!(
            canonicalize_url("https://bücher.de/").as_deref(),
            Some("https://xn--bcher-kva.de/")
        );
        assert_eq!(
            canonicalize_url("https://xn--bcher-kva.de/").as_deref(),
            Some("https://xn--bcher-kva.de/")
        );
    }

    #[test]
    fn path_escapes_decoded_only_when_unreserved() {
        assert_eq!(
            canonicalize_url("https://x.edu/%7Euser/%2fdoc").as_deref(),
            Some("https://x.edu/~user/%2fdoc")
        );
        // Overlong UTF-8 for "/" must never be decoded (path-traversal guard, #207).
        assert_eq!(
            canonicalize_url("https://x.edu/%C0%AF../etc").as_deref(),
            Some("https://x.edu/%c0%af../etc")
        );
    }

    #[test]
    fn path_parameters_are_dropped_like_urllib() {
        assert_eq!(
            canonicalize_url("https://x.edu/a;b").as_deref(),
            Some("https://x.edu/a")
        );
        assert_eq!(
            canonicalize_url("https://x.edu/;p/a").as_deref(),
            Some("https://x.edu/;p/a")
        );
    }

    #[test]
    fn ipv6_and_port_handling() {
        assert_eq!(
            canonicalize_url("http://[::1]:80/x").as_deref(),
            Some("http://[::1]/x")
        );
        assert_eq!(
            canonicalize_url("https://[2001:DB8::1]:8443/y/").as_deref(),
            Some("https://[2001:db8::1]:8443/y")
        );
        assert_eq!(
            canonicalize_url("https://host.edu:abc/z").as_deref(),
            Some("https://host.edu:abc/z")
        );
        assert_eq!(
            canonicalize_url("https://host.edu./trail").as_deref(),
            Some("https://host.edu/trail")
        );
    }

    #[test]
    fn url_hash_is_16_lowercase_hex_chars() {
        let h = url_hash(CANON);
        assert_eq!(h.len(), 16);
        assert!(h
            .chars()
            .all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase()));
    }
}
