//! Port of `bounded_site_token` and `bound_stage` in `src/utils/metric_labels.py` (#243).
//! Python's `str.strip()` and `str.lower()` are reproduced; `py_isspace` mirrors `str.isspace()`.
pub mod wire;

pub const REJECTED: &str = "rejected";

/// `str.isspace()` for one char. Python also counts \x1c-\x1f, which Rust's `is_whitespace` does not.
#[must_use]
pub fn py_isspace(c: char) -> bool {
    c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c)
}

fn py_strip(s: &str) -> &str {
    s.trim_matches(py_isspace)
}

/// `^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$`, fullmatch.
fn site_ok(s: &str) -> bool {
    let mut chars = s.chars();
    let Some(first) = chars.next() else {
        return false;
    };
    if !first.is_ascii_alphanumeric() {
        return false;
    }
    let rest = chars.as_str();
    rest.chars().count() <= 127
        && rest
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || matches!(c, '.' | '_' | '-'))
}

/// `^[a-z][a-z0-9_]{0,31}$`, fullmatch.
fn stage_ok(s: &str) -> bool {
    let mut chars = s.chars();
    let Some(first) = chars.next() else {
        return false;
    };
    if !first.is_ascii_lowercase() {
        return false;
    }
    let rest = chars.as_str();
    rest.chars().count() <= 31
        && rest
            .chars()
            .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '_')
}

/// `bounded_site_token(value)`: the stripped value when it matches the site pattern, else `rejected`.
#[must_use]
pub fn bounded_site_token(value: Option<&str>) -> String {
    let text = py_strip(value.unwrap_or(""));
    if site_ok(text) {
        text.to_string()
    } else {
        REJECTED.to_string()
    }
}

/// `bound_stage(value, default)`: lowercased stripped value (or the default when empty), else `rejected`.
#[must_use]
pub fn bound_stage(value: Option<&str>, default: &str) -> String {
    let mut text = py_strip(value.unwrap_or("")).to_lowercase();
    if text.is_empty() {
        text = py_strip(default).to_lowercase();
    }
    if stage_ok(&text) {
        text
    } else {
        REJECTED.to_string()
    }
}
