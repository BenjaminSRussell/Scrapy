//! Port of `resolve_org_id` in `src/utils/org_catalog.py`: None or blank gives `local`; otherwise the
//! stripped id must match `[A-Za-z0-9][A-Za-z0-9._-]{0,127}` as a whole.
pub mod wire;

pub const DEFAULT_ORG_ID: &str = "local";
pub const ID_ERROR: &str = "org_id must match [A-Za-z0-9][A-Za-z0-9._-]{0,127}";

/// Python `str.isspace` (also covers U+001C..U+001F).
#[must_use]
pub fn py_isspace(c: char) -> bool {
    c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c)
}

fn valid_id(text: &str) -> bool {
    let mut chars = text.chars();
    match chars.next() {
        Some(c) if c.is_ascii_alphanumeric() => {}
        _ => return false,
    }
    let rest: Vec<char> = chars.collect();
    rest.len() <= 127
        && rest
            .iter()
            .all(|c| c.is_ascii_alphanumeric() || matches!(c, '.' | '_' | '-'))
}

pub fn resolve_org_id(org_id: Option<&str>) -> Result<String, String> {
    let Some(raw) = org_id else {
        return Ok(DEFAULT_ORG_ID.to_string());
    };
    let text = raw.trim_matches(py_isspace);
    if text.is_empty() {
        return Ok(DEFAULT_ORG_ID.to_string());
    }
    if !valid_id(text) {
        return Err(ID_ERROR.to_string());
    }
    Ok(text.to_string())
}
