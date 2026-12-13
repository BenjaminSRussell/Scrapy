//! Port of `quantized_offline_summary` (`src/stage3/quantized_model.py`, #652): first two sentences
//! split on ".", stripped, joined with ". ", then a final "." and `truncate_text` when too long.
use crate::text_truncate::{truncate_text, ELLIPSIS};

pub const QUANTIZED_MAX_SENTENCES: usize = 2;

pub fn quantized_offline_summary(text: &str, max_chars: i64) -> String {
    let body = text
        .split('.')
        .take(QUANTIZED_MAX_SENTENCES)
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .collect::<Vec<_>>()
        .join(". ");
    let summary = if body.is_empty() {
        String::new()
    } else {
        format!("{body}.")
    };
    if (summary.chars().count() as i64) > max_chars {
        return truncate_text(&summary, max_chars, ELLIPSIS, 0.5);
    }
    summary
}
