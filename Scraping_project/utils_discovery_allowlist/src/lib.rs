//! Port of `normalize_domains` and `host_in_domains` in `src/utils/discovery_allowlist.py` (#940).
//! `py_isspace` mirrors Python's `str.isspace()` for `str.strip()`.
pub mod wire;

#[must_use]
pub fn py_isspace(c: char) -> bool {
    c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c)
}

/// `normalize_domains(domains)`: strip, lowercase, drop leading dots, drop a `*.` prefix, drop empty
/// entries, de-duplicate keeping first occurrence. A single string counts as one entry.
pub fn normalize_domains(domains: &[String]) -> Vec<String> {
    let mut out: Vec<String> = Vec::new();
    for raw in domains {
        let mut domain = raw.trim_matches(py_isspace).to_lowercase();
        domain = domain.trim_start_matches('.').to_string();
        if let Some(rest) = domain.strip_prefix("*.") {
            domain = rest.to_string();
        }
        if !domain.is_empty() && !out.contains(&domain) {
            out.push(domain);
        }
    }
    out
}

/// `host_in_domains(host, domains)`: exact or subdomain match. `domains` are used as given.
pub fn host_in_domains(host: &str, domains: &[String]) -> bool {
    let host = host.trim_matches(py_isspace).to_lowercase();
    let host = host.trim_end_matches('.');
    !host.is_empty()
        && domains
            .iter()
            .any(|d| host == d || host.ends_with(&format!(".{d}")))
}
