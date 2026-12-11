//! Port of `idempotence_required` in `src/utils/kafka_config.py` for an explicit string or bool value:
//! a bool is itself; a string is true when stripped and lowercased it is one of 1, true, yes, on.
pub mod wire;

const TRUE_TOKENS: [&str; 4] = ["1", "true", "yes", "on"];

/// Python `str.isspace` (also covers U+001C..U+001F).
#[must_use]
pub fn py_isspace(c: char) -> bool {
    c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c)
}

pub fn idempotence_required_str(raw: &str) -> bool {
    let token = raw.trim_matches(py_isspace).to_lowercase();
    TRUE_TOKENS.contains(&token.as_str())
}
