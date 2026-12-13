//! Port of the decision in `LastmodWatermarks.is_unchanged` (`src/stage1/sitemap_parser.py)`: a stored
//! entry is trusted only while it is younger than `max_age`; then an entry whose lastmod is not newer
//! than the stored lastmod is unchanged. The Redis read and the clock stay in Python.
pub mod wire;

/// `now - recorded_at > max_age` makes the entry stale (not unchanged); otherwise `lastmod <= stored`.
#[must_use]
pub fn unchanged(
    lastmod: f64,
    stored_lastmod: f64,
    recorded_at: f64,
    now: f64,
    max_age: f64,
) -> bool {
    if now - recorded_at > max_age {
        return false;
    }
    lastmod <= stored_lastmod
}
