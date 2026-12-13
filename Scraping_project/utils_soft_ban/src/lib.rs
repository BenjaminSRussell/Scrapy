//! Port of `_visible_words` in `src/utils/soft_ban.py`: strip script, style and tags, then count the
//! whitespace-separated words. Python `re` and the Rust `regex` crate agree on these patterns; the
//! split uses `py_isspace` to match `str.split()`.
pub mod wire;

use regex::Regex;
use std::sync::OnceLock;

#[must_use]
pub fn py_isspace(c: char) -> bool {
    c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c)
}

fn tag_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(r"(?i)<script[\s\S]*?</script>|<style[\s\S]*?</style>|<[^>]+>")
            .expect("static pattern")
    })
}

/// `len(_TAG_RE.sub(" ", html).split())`.
pub fn visible_words(html: &str) -> usize {
    tag_re()
        .replace_all(html, " ")
        .split(py_isspace)
        .filter(|w| !w.is_empty())
        .count()
}
