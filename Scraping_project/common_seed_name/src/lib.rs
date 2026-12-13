//! Port of the pure name check in `_validate_name` (`src/common/seed_sets.py)`: the name is stripped, then
//! must match `[A-Za-z0-9][A-Za-z0-9_.-]{0,63}` as a whole. The caller formats the error message.
pub mod wire;

/// Python `str.isspace` (also covers U+001C..U+001F).
#[must_use]
pub fn py_isspace(c: char) -> bool {
    c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c)
}

/// Returns (`is_valid`, stripped name).
pub fn validate_name(name: &str) -> (bool, String) {
    let text = name.trim_matches(py_isspace).to_string();
    let mut chars = text.chars();
    let valid = match chars.next() {
        Some(c) if c.is_ascii_alphanumeric() => {
            let rest: Vec<char> = chars.collect();
            rest.len() <= 63
                && rest
                    .iter()
                    .all(|c| c.is_ascii_alphanumeric() || matches!(c, '_' | '.' | '-'))
        }
        _ => false,
    };
    (valid, text)
}
