//! Port of the key helpers in `src/stage1/discovery_dedup.py`: `url_hash`, `site_key`,
//! `seen_claim_key`, `mutex_key`. `site_key` uses `urlparse`'s netloc and path, following the same
//! splitting rules as Python's `urllib.parse.urlsplit` for the parts used here.

use sha2::{Digest, Sha256};

/// `url_hash(url)`: first 16 hex chars of SHA-256 over the UTF-8 bytes.
#[must_use]
pub fn url_hash(url: &str) -> String {
    let digest = Sha256::digest(url.as_bytes());
    let hex: String = digest.iter().map(|b| format!("{b:02x}")).collect();
    hex[..16].to_string()
}

/// `urlsplit` pieces used by `site_key`: the netloc and the path.
fn netloc_and_path(url: &str) -> (String, String) {
    // leading C0 controls and space stripped; tab, CR, LF removed everywhere
    let cleaned: String = url
        .trim_start_matches(|c: char| c <= ' ')
        .chars()
        .filter(|c| !matches!(c, '\t' | '\r' | '\n'))
        .collect();
    let mut rest = cleaned.as_str();
    let mut scheme = String::new();
    if let Some(i) = rest.find(':') {
        let prefix = &rest[..i];
        let valid = i > 0
            && prefix
                .chars()
                .next()
                .is_some_and(|c| c.is_ascii_alphabetic())
            && prefix
                .chars()
                .all(|c| c.is_ascii_alphanumeric() || matches!(c, '+' | '-' | '.'));
        if valid {
            scheme = prefix.to_ascii_lowercase();
            rest = &rest[i + 1..];
        }
    }
    let mut netloc = String::new();
    if let Some(after) = rest.strip_prefix("//") {
        let end = after.find(['/', '?', '#']).unwrap_or(after.len());
        netloc = after[..end].to_string();
        rest = &after[end..];
    }
    if let Some(i) = rest.find('#') {
        rest = &rest[..i];
    }
    if let Some(i) = rest.find('?') {
        rest = &rest[..i];
    }
    // urlparse splits ';params' off the path for these schemes (Python's uses_params list)
    if USES_PARAMS.contains(&scheme.as_str()) {
        let cut = match rest.rfind('/') {
            Some(slash) => rest[slash..].find(';').map(|i| slash + i),
            None => rest.find(';'),
        };
        if let Some(i) = cut {
            rest = &rest[..i];
        }
    }
    (netloc, rest.to_string())
}

/// Schemes for which Python's urlparse splits ';params' from the path (urllib.parse.uses_params).
const USES_PARAMS: &[&str] = &[
    "", "ftp", "hdl", "prospero", "http", "imap", "https", "shttp", "rtsp", "rtspu", "sip", "sips",
    "mms", "sftp", "tel",
];

/// Python's ipaddress rule for an IPv6 literal: an optional zone after the first '%', non-empty, with no '%'.
fn is_ipv6_literal(s: &str) -> bool {
    match s.split_once('%') {
        None => s.parse::<std::net::Ipv6Addr>().is_ok(),
        Some((addr, zone)) => {
            !zone.is_empty() && !zone.contains('%') && addr.parse::<std::net::Ipv6Addr>().is_ok()
        }
    }
}

/// `site_key(url_or_host)`: lowercased netloc (or path, or the input), `www.` dropped.
/// Errors as `urlsplit` does for an unbalanced IPv6 bracket: "Invalid IPv6 URL".
pub fn site_key(url_or_host: &str) -> Result<String, String> {
    let target = if url_or_host.contains("://") {
        url_or_host.to_string()
    } else {
        format!("https://{url_or_host}")
    };
    let (netloc, path) = netloc_and_path(&target);
    if (netloc.contains('[') && !netloc.contains(']'))
        || (netloc.contains(']') && !netloc.contains('['))
    {
        return Err("Invalid IPv6 URL".to_string());
    }
    // urlsplit: the text between the first '[' and the next ']' must be an IP address (no IPvFuture)
    if let Some(after_open) = netloc.split_once('[').map(|(_, rest)| rest) {
        let bracketed = after_open.split(']').next().unwrap_or("");
        let ok = is_ipv6_literal(bracketed) || bracketed.parse::<std::net::Ipv4Addr>().is_ok();
        if !ok {
            return Err(format!(
                "'{bracketed}' does not appear to be an IPv4 or IPv6 address"
            ));
        }
    }
    let mut host = if !netloc.is_empty() {
        netloc
    } else if !path.is_empty() {
        path
    } else {
        url_or_host.to_string()
    };
    host = host.to_lowercase().trim().to_string();
    Ok(match host.strip_prefix("www.") {
        Some(rest) => rest.to_string(),
        None => host,
    })
}

/// `seen_claim_key(site, hashed, job_id)`: `seen:{job}:{site}:{hash}` when `job_id` is non-empty.
pub fn seen_claim_key(site: &str, hashed: &str, job_id: Option<&str>) -> Result<String, String> {
    let site_norm = site_key(site)?;
    Ok(match job_id.filter(|j| !j.is_empty()) {
        Some(job) => format!("seen:{job}:{site_norm}:{hashed}"),
        None => format!("seen:{site_norm}:{hashed}"),
    })
}

/// `mutex_key(site, job_id)`: `discovery_mutex:{job}:{site}`.
pub fn mutex_key(site: &str, job_id: &str) -> Result<String, String> {
    Ok(format!("discovery_mutex:{job_id}:{}", site_key(site)?))
}
