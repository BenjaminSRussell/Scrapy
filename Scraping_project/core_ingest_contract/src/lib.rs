//! Port of `missing_ingest_fields` in `src/core/ingest_contract.py`: the required fields that are missing,
//! not strings, or blank after Python-style strip, in the contract order.
pub mod wire;

use serde_json::{Map, Value};

pub const REQUIRED_INGEST_FIELDS: [&str; 3] = ["url", "scraped_at_utc", "spider_name"];

/// Python `str.isspace` (also covers U+001C..U+001F).
#[must_use]
pub fn py_isspace(c: char) -> bool {
    c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c)
}

#[must_use]
pub fn missing_ingest_fields(record: &Map<String, Value>) -> Vec<String> {
    REQUIRED_INGEST_FIELDS
        .iter()
        .filter(|field| match record.get(**field) {
            Some(Value::String(s)) => s.trim_matches(py_isspace).is_empty(),
            _ => true,
        })
        .map(std::string::ToString::to_string)
        .collect()
}
