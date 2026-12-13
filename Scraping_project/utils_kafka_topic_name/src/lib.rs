//! Port of `topic_name` in `src/utils/kafka_topics.py`: the configured topic name, or the default for
//! the logical topic when the setting is empty or missing.
pub mod wire;

/// `DEFAULT_TOPIC_NAMES` in `kafka_topics.py`.
#[must_use]
pub fn default_name(logical: &str) -> Option<&'static str> {
    match logical {
        "scraped_items" => Some("scraped-items"),
        "dead_letter" => Some("scraped-items-dlq"),
        "validation_failures" => Some("validation_failures"),
        _ => None,
    }
}

/// `str(configured or DEFAULT_TOPIC_NAMES[logical])`. Python looks up the default only when the value
/// is falsy, so an unknown logical name is an error only then; the error text is the `KeyError` text.
pub fn topic_name(configured: Option<&str>, logical: &str) -> Result<String, String> {
    match configured {
        Some(v) if !v.is_empty() => Ok(v.to_string()),
        _ => default_name(logical)
            .map(str::to_string)
            .ok_or_else(|| format!("'{logical}'")),
    }
}
