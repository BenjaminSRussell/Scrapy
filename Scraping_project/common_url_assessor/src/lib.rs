//! Port of the pure decisions in `src/common/url_value_assessor.py`. The score composition in `assess_url`,
//! the historical lookups and the pattern weights stay in Python.
pub mod wire;

use regex::Regex;
use std::sync::OnceLock;

// Same pattern lists as URLValueAssessor.JS_PATTERNS and DEPTH_PATTERNS (regex syntax, case-insensitive).
const JS_PATTERNS: [&str; 9] = [
    "/app/",
    "/dashboard/",
    "/portal/",
    "/console/",
    "/admin/",
    "/editor/",
    "/viewer/",
    "/#/",
    "/spa/",
];
const DEPTH_PATTERNS: [&str; 10] = [
    "/archive/",
    "/collection/",
    "/gallery/",
    "/library/",
    "/database/",
    "/search",
    "/browse/",
    "/category/",
    "/tag/",
    "/topic/",
];

fn js_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(&format!("(?i){}", JS_PATTERNS.join("|"))).expect("static pattern")
    })
}

fn depth_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(&format!("(?i){}", DEPTH_PATTERNS.join("|"))).expect("static pattern")
    })
}

/// `_host_suffix_is`: the host's last label (after stripping trailing dots, lowercased) equals `tld`.
#[must_use]
pub fn host_suffix_is(host: &str, tld: &str) -> bool {
    let trimmed = host.trim_end_matches('.').to_lowercase();
    trimmed.rsplit('.').next() == Some(tld)
}

/// Base domain score (the part of `_assess_domain_value` after the historical lookup):
/// +10 for .edu/.gov, -5 when the host has more than two subdomain labels.
#[must_use]
pub fn domain_base_score(domain: &str) -> i64 {
    let lower = domain.to_lowercase();
    let host_with_port = lower.rsplit('@').next().unwrap_or("");
    let host = host_with_port.split(':').next().unwrap_or("");
    let mut base: i64 = 0;
    if host_suffix_is(host, "edu") || host_suffix_is(host, "gov") {
        base = 10;
    }
    let subdomain_count = host.trim_end_matches('.').split('.').count() as i64 - 2;
    if subdomain_count > 2 {
        base -= 5;
    }
    base
}

/// `_assess_js_requirement` for a clamped confidence in [0, 1].
#[must_use]
pub fn js_requirement(url: &str, js_confidence: f64) -> i64 {
    if js_confidence > 0.7 {
        return 20;
    }
    if js_re().is_match(&url.to_lowercase()) {
        return 15;
    }
    if url.contains("/#/") || url.to_lowercase().contains("/app/") {
        return 25;
    }
    0
}

/// `_recommend_spider` for a clamped confidence in [0, 1]: js, js, depth, else scout.
#[must_use]
pub fn recommend_spider(url: &str, js_confidence: f64) -> &'static str {
    let lower = url.to_lowercase();
    if js_confidence > 0.6 {
        return "js";
    }
    if js_re().is_match(&lower) {
        return "js";
    }
    if depth_re().is_match(&lower) {
        return "depth";
    }
    "scout"
}
