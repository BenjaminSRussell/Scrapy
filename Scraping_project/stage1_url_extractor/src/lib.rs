//! Port of the pure decisions in `src/stage1/processors/url_extractor.py`: template markers, the
//! looks-like-URL test for decoded payloads, trimming of regex matches, skipped hrefs and the
//! component checks in `_is_valid_url`. The regex scanning, urljoin, urlparse and decoding stay in Python.
pub mod wire;

const TEMPLATE_INDICATORS: [&str; 12] = [
    "{", "}", "{{", "}}", "${", "}", "<%", "%>", "[%", "%]", "__", "##",
];
const TRAILING_PUNCT: &[char] = &['.', ',', ';', ':', '!', '?', '*', '\'', '"'];
const PLACEHOLDER_DOMAINS: [&str; 6] = [
    "example.com",
    "example.org",
    "localhost",
    "127.0.0.1",
    "test.com",
    "domain.com",
];

/// Python `str.isspace` for the characters `str.strip()` removes.
fn is_py_space(c: char) -> bool {
    c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c)
}

#[must_use]
pub fn is_likely_template(url: &str) -> bool {
    TEMPLATE_INDICATORS.iter().any(|ind| url.contains(ind))
}

#[must_use]
pub fn looks_like_url(decoded: &str) -> bool {
    decoded.contains("http") || decoded.starts_with('/')
}

/// `_regex_urls` trimming: drop trailing sentence punctuation and unbalanced ")", then give a bare
/// host the https scheme. None when nothing is left.
#[must_use]
pub fn trim_match(matched: &str) -> Option<String> {
    let mut url = matched.to_string();
    while let Some(last) = url.chars().last() {
        let unbalanced_close = last == ')' && url.matches('(').count() < url.matches(')').count();
        if TRAILING_PUNCT.contains(&last) || unbalanced_close {
            url.pop();
        } else {
            break;
        }
    }
    if url.is_empty() {
        return None;
    }
    if !url.starts_with("//") && !url.contains("://") {
        url = format!("https://{url}");
    }
    Some(url)
}

/// `_add_url` skips: empty after strip, "#", or a javascript:, mailto:, tel: or data: scheme.
pub fn is_skipped_href(url: &str) -> bool {
    let s = url.trim_matches(is_py_space);
    s.is_empty()
        || s == "#"
        || ["javascript:", "mailto:", "tel:", "data:"]
            .iter()
            .any(|p| s.starts_with(p))
}

/// Host part of a netloc: drops userinfo and the port; keeps brackets off IPv6 literals.
fn host_of_netloc(netloc: &str) -> &str {
    let after_user = netloc.rsplit_once('@').map_or(netloc, |(_, h)| h);
    if let Some(rest) = after_user.strip_prefix('[') {
        return rest.split_once(']').map_or(rest, |(h, _)| h);
    }
    match after_user.rsplit_once(':') {
        Some((h, port)) if !port.is_empty() && port.bytes().all(|b| b.is_ascii_digit()) => h,
        _ => after_user,
    }
}

/// `_is_valid_url` on parsed components: http or https, a netloc, and, when allowed domains are
/// given, a match on the domain or a subdomain; with none given, placeholder hosts are refused.
#[must_use]
pub fn is_valid_components(scheme: &str, netloc: &str, allowed_domains: &[String]) -> bool {
    if scheme.is_empty() || netloc.is_empty() {
        return false;
    }
    if scheme != "http" && scheme != "https" {
        return false;
    }
    if !allowed_domains.is_empty() {
        // Compare the host only, as the Python does: the port is not part of the host.
        let host = host_of_netloc(netloc);
        let matched = allowed_domains
            .iter()
            .any(|d| host == d || host.ends_with(&format!(".{d}")));
        if !matched {
            return false;
        }
    }
    !(allowed_domains.is_empty() && PLACEHOLDER_DOMAINS.iter().any(|p| netloc.contains(p)))
}
