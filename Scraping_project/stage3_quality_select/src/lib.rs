//! Keep rule of Stage 3 quality selection (`src/stage3/stage3_worker.py` `select_quality_documents`).
//!
//! Python reduces each document to four truthiness values before calling in (`is_low_quality`, `is_massive_doc`,
//! `has_error`, `text_content`, with the same defaults as the original `.get` calls). The rule here is the boolean
//! combination only.
pub mod wire;

/// A document is kept when it is not low quality, not massive, has no error and has text.
#[must_use]
pub fn keep(low: bool, massive: bool, error: bool, has_text: bool) -> bool {
    !low && !massive && !error && has_text
}

/// One flag per row, rows being `[low, massive, error, has_text]`.
#[must_use]
pub fn keep_rows(rows: &[[bool; 4]]) -> Vec<bool> {
    rows.iter().map(|r| keep(r[0], r[1], r[2], r[3])).collect()
}
