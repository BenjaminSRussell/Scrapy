//! Branch table of Stage 3 `_deduplicate_documents` (`src/stage3/stage3_worker.py`).
//!
//! Inputs: `has_text` (the document has text), `seen` (its `url_hash` is already in this batch's seen set),
//! `similar` (the fingerprint store reports a near match; None when the store was not asked, i.e. `seen` or
//! no text), and `added` (the store accepted the key; None when `similar` short-circuited the add).
//! Output: `(keep, mark_seen)`.
pub mod wire;

#[must_use]
pub fn dedupe_step(
    has_text: bool,
    seen: bool,
    similar: Option<bool>,
    added: Option<bool>,
) -> (bool, bool) {
    if !has_text {
        return (false, false);
    }
    if seen {
        return (false, false);
    }
    if similar.unwrap_or(false) {
        return (false, true);
    }
    // Not similar: the store was asked to add. A refused add (duplicate key) is a skip.
    let added = added.unwrap_or(false);
    (added, true)
}
