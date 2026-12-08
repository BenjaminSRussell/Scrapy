//! Port of `client_id_for_group` in `src/utils/kafka_consumer_groups.py`: `<group_id>-<suffix>` after the
//! same whitespace and hyphen checks. The Python side supplies the suffix (the process id by default).
pub mod wire;

pub const GROUP_ERROR: &str = "group id must be non-empty and have no whitespace";
pub const SUFFIX_ERROR: &str = "client.id suffix must be one hyphen-free segment";

/// Python `str.isspace` (also covers U+001C..U+001F).
#[must_use]
pub fn py_isspace(c: char) -> bool {
    c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c)
}

fn has_space(s: &str) -> bool {
    s.chars().any(py_isspace)
}

pub fn client_id_for_group(group_id: &str, suffix: &str) -> Result<String, String> {
    if group_id.is_empty() || has_space(group_id) {
        return Err(GROUP_ERROR.to_string());
    }
    if suffix.is_empty() || suffix.contains('-') || has_space(suffix) {
        return Err(SUFFIX_ERROR.to_string());
    }
    Ok(format!("{group_id}-{suffix}"))
}
