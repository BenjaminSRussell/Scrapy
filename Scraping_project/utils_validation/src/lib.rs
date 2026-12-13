//! Port of `sanitize_text` and `is_safe_filename` in src/utils/validation.py.
//! Python's `\s`, `str.split()` and `str.strip()` all use `str.isspace()`; `py_isspace` mirrors it.
pub mod wire;

/// `str.isspace()` for one char. Python also counts \x1c-\x1f, which Rust's `is_whitespace` does not.
#[must_use]
pub fn py_isspace(c: char) -> bool {
    c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c)
}

/// `sanitize_text(text, max_length)`: collapse whitespace runs to one space, strip, then truncate to
/// `max(0, max_length)` code points and rstrip. A missing or non-string text gives "".
pub fn sanitize_text(text: Option<&str>, max_length: Option<i64>) -> String {
    let Some(text) = text else {
        return String::new();
    };
    if text.is_empty() {
        return String::new();
    }
    let collapsed = text
        .split(py_isspace)
        .filter(|w| !w.is_empty())
        .collect::<Vec<_>>()
        .join(" ");
    match max_length {
        Some(limit) => {
            let limit = limit.max(0) as usize;
            if collapsed.chars().count() > limit {
                let cut: String = collapsed.chars().take(limit).collect();
                cut.trim_end_matches(py_isspace).to_string()
            } else {
                collapsed
            }
        }
        None => collapsed,
    }
}

/// `is_safe_filename(filename)`: 1-255 chars of `[A-Za-z0-9_.-]`, not "." and no "..", "/" or "\".
/// `re.match(r'^...+$')` lets `$` match before one final newline, so one trailing "\n" is accepted
/// in the pattern check (the length and the path checks still see the whole string).
#[must_use]
pub fn is_safe_filename(filename: Option<&str>) -> bool {
    let Some(s) = filename else { return false };
    if s.is_empty() || s == "." || s.contains("..") || s.contains('/') || s.contains('\\') {
        return false;
    }
    if s.chars().count() > 255 {
        return false;
    }
    let core = s.strip_suffix('\n').unwrap_or(s);
    !core.is_empty()
        && core
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || matches!(c, '_' | '.' | '-'))
}
