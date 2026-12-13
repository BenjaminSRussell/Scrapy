//! Port of `rule_matches`, `_first_match` and `decide` in `src/stage1/url_policy.py` (#633).
//!
//! Matching uses `fnmatchcase` (case-sensitive, the Linux behaviour that the Docker pipeline runs).
//! On Windows Python's `fnmatch` also lowercases both sides, so goldens are written with
//! `fnmatchcase`. `*`, `?` and `[...]` (with `!` negation and ranges) are supported.

/// `urlsplit` + `urlparse` pieces used here: scheme (lowercase), netloc, path (with `;params`
/// removed), query.
#[derive(Debug, PartialEq, Eq)]
pub struct Parsed {
    pub scheme: String,
    pub netloc: String,
    pub path: String,
    pub query: String,
}

const USES_PARAMS: &[&str] = &[
    "", "ftp", "hdl", "prospero", "http", "imap", "https", "shttp", "rtsp", "rtspu", "sip", "sips",
    "mms", "sftp", "tel",
];

#[must_use]
pub fn urlparse(url: &str) -> Parsed {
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
            && prefix.chars().next().is_some_and(|c| c.is_ascii_alphabetic())
            && prefix.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '+' | '-' | '.'));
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
    let (mut path, query) = match rest.find('?') {
        Some(i) => (rest[..i].to_string(), rest[i + 1..].to_string()),
        None => (rest.to_string(), String::new()),
    };
    if USES_PARAMS.contains(&scheme.as_str()) && path.contains(';') {
        let idx = if path.contains('/') {
            path.rfind('/').and_then(|slash| path[slash..].find(';').map(|i| slash + i))
        } else {
            path.find(';')
        };
        if let Some(i) = idx {
            path.truncate(i);
        }
    }
    Parsed { scheme, netloc, path, query }
}

/// `_netloc_host`: lowercase, drop userinfo and port, unwrap `[...]`, drop a trailing dot
/// (`evil.edu.` is the same host as `evil.edu`).
#[must_use]
pub fn netloc_host(netloc: &str) -> String {
    let mut host = netloc.to_lowercase();
    if let Some(at) = host.rfind('@') {
        host = host[at + 1..].to_string();
    }
    if let Some(rest) = host.strip_prefix('[') {
        return match rest.find(']') {
            Some(end) => rest[..end].to_string(),
            None => host.clone(),
        };
    }
    host.split(':')
        .next()
        .unwrap_or("")
        .trim_end_matches('.')
        .to_string()
}

/// `_host_matches`: exact host or a subdomain.
#[must_use]
pub fn host_matches(host: &str, rule_host: &str) -> bool {
    let host = netloc_host(host);
    let rule = rule_host.to_lowercase().trim().trim_matches('.').to_string();
    if host.is_empty() || rule.is_empty() {
        return false;
    }
    host == rule || host.ends_with(&format!(".{rule}"))
}

/// `_path_prefix`: `/calendar` matches `/calendar` and `/calendar/2024`, not `/calendar-archive`.
#[must_use]
pub fn path_prefix(path: &str, rule: &str) -> bool {
    let path = if path.is_empty() { "/" } else { path };
    let rule = if rule.starts_with('/') { rule.to_string() } else { format!("/{rule}") };
    if path == rule || path.trim_end_matches('/') == rule.trim_end_matches('/') {
        return true;
    }
    let base = if rule.ends_with('/') { rule.clone() } else { format!("{rule}/") };
    path.starts_with(&base)
}

fn class_matches(content: &[char], ch: char) -> bool {
    let (negate, body) = match content.first() {
        Some('!') => (true, &content[1..]),
        _ => (false, content),
    };
    let mut hit = false;
    let mut k = 0;
    while k < body.len() {
        if k + 2 < body.len() && body[k + 1] == '-' {
            if body[k] <= ch && ch <= body[k + 2] {
                hit = true;
            }
            k += 3;
        } else {
            if body[k] == ch {
                hit = true;
            }
            k += 1;
        }
    }
    hit != negate
}

fn fnmatch_chars(p: &[char], s: &[char]) -> bool {
    let Some(&c) = p.first() else {
        return s.is_empty();
    };
    match c {
        '*' => (0..=s.len()).any(|k| fnmatch_chars(&p[1..], &s[k..])),
        '?' => !s.is_empty() && fnmatch_chars(&p[1..], &s[1..]),
        '[' => {
            // find the closing bracket the way fnmatch's translate does
            let mut j = 1;
            if p.get(j) == Some(&'!') {
                j += 1;
            }
            if p.get(j) == Some(&']') {
                j += 1;
            }
            while j < p.len() && p[j] != ']' {
                j += 1;
            }
            if j >= p.len() {
                // unclosed: literal '['
                return !s.is_empty() && s[0] == '[' && fnmatch_chars(&p[1..], &s[1..]);
            }
            if s.is_empty() || !class_matches(&p[1..j], s[0]) {
                return false;
            }
            fnmatch_chars(&p[j + 1..], &s[1..])
        }
        lit => !s.is_empty() && s[0] == lit && fnmatch_chars(&p[1..], &s[1..]),
    }
}

/// `fnmatchcase(name, pat)`.
#[must_use]
pub fn fnmatchcase(name: &str, pat: &str) -> bool {
    let p: Vec<char> = pat.chars().collect();
    let s: Vec<char> = name.chars().collect();
    fnmatch_chars(&p, &s)
}

/// `rule_matches(rule, url)`.
#[must_use]
pub fn rule_matches(rule: &str, url: &str) -> bool {
    let rule = rule.trim();
    let url = url.trim();
    if rule.is_empty() || url.is_empty() {
        return false;
    }
    if url == rule {
        return true;
    }
    let parsed = urlparse(url);
    let path = if parsed.path.is_empty() { "/".to_string() } else { parsed.path.clone() };
    let host = netloc_host(&parsed.netloc);
    if rule.contains('*') {
        return fnmatchcase(url, rule) || fnmatchcase(&path, rule) || fnmatchcase(&host, &rule.to_lowercase());
    }
    if rule.contains("://") {
        let wanted = urlparse(rule);
        if parsed.scheme != wanted.scheme.to_lowercase() {
            return false;
        }
        if netloc_host(&parsed.netloc) != netloc_host(&wanted.netloc) {
            return false;
        }
        if !wanted.query.is_empty() && parsed.query != wanted.query {
            return false;
        }
        let want_path = if wanted.path.is_empty() { "/".to_string() } else { wanted.path.clone() };
        return path_prefix(&path, &want_path);
    }
    if rule.starts_with('/') {
        return path_prefix(&path, rule);
    }
    if let Some((rule_host, rule_path)) = rule.split_once('/') {
        return host_matches(&host, rule_host) && path_prefix(&path, &format!("/{rule_path}"));
    }
    host_matches(&host, rule)
}

/// `_first_match(rules, url)`: the first matching rule in the given order, or "".
#[must_use]
pub fn first_match(rules: &[String], url: &str) -> String {
    rules.iter().find(|r| rule_matches(r, url)).cloned().unwrap_or_default()
}

#[derive(Debug, PartialEq, Eq)]
pub struct Decision {
    pub allowed: bool,
    pub reason: String,
    pub rule: String,
}

/// `decide(url, yaml_allow, yaml_block, redis_allow, redis_block)`. Block wins; an empty combined
/// allow list means the allowlist is off. `redis_allow` is sorted here, as Python does.
#[must_use]
pub fn decide(url: &str, yaml_allow: &[String], yaml_block: &[String], redis_allow: &[String], redis_block: &[String]) -> Decision {
    let blocked = {
        let b = first_match(yaml_block, url);
        if b.is_empty() { first_match(redis_block, url) } else { b }
    };
    if !blocked.is_empty() {
        return Decision { allowed: false, reason: "block".into(), rule: blocked };
    }
    let mut redis_sorted = redis_allow.to_vec();
    redis_sorted.sort();
    let mut allow_rules: Vec<String> = yaml_allow.to_vec();
    allow_rules.extend(redis_sorted);
    if allow_rules.is_empty() {
        return Decision { allowed: true, reason: "allow".into(), rule: String::new() };
    }
    let allowed = first_match(&allow_rules, url);
    if !allowed.is_empty() {
        return Decision { allowed: true, reason: "allow".into(), rule: allowed };
    }
    Decision { allowed: false, reason: "not_allowlisted".into(), rule: String::new() }
}
pub mod wire;

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn trailing_dot_host_still_hits_block_rules() {
        let block = vec!["evil.edu".to_string()];
        for url in [
            "http://evil.edu./x",
            "http://EVIL.EDU../x",
            "http://www.evil.edu./x",
            "http://u@evil.edu.:80/x",
        ] {
            assert!(rule_matches("evil.edu", url), "{url}");
            let d = decide(url, &[], &block, &[], &[]);
            assert!(!d.allowed, "{url}");
            assert_eq!(d.reason, "block");
        }
        assert!(rule_matches("evil.edu/x", "http://evil.edu./x/y"));
        assert!(rule_matches("http://evil.edu/x", "http://evil.edu./x"));
        assert!(rule_matches("*.evil.edu", "http://www.evil.edu./"));
        assert!(!rule_matches("evil.edu", "http://notevil.edu./x"));
    }
}
