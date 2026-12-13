//! `_decode_body` (`src/stage2/stage2_worker.py`) for bodies with no declared charset, or a utf-8 one.
//!
//! Valid UTF-8 decodes as it is. Anything else decodes as cp1252 with each byte that cp1252 leaves undefined
//! replaced by U+FFFD, which is what Python's `decode("cp1252", errors="replace")` does. Other charsets are
//! declined by the Python caller, because Python's codec lookup and error handling for them is not reproduced.
pub mod wire;

/// cp1252 for bytes 0x80 to 0x9F. `None` marks the five undefined bytes (0x81, 0x8D, 0x8F, 0x90, 0x9D).
const CP1252_HIGH: [Option<char>; 32] = [
    Some('\u{20ac}'),
    None,
    Some('\u{201a}'),
    Some('\u{0192}'),
    Some('\u{201e}'),
    Some('\u{2026}'),
    Some('\u{2020}'),
    Some('\u{2021}'),
    Some('\u{02c6}'),
    Some('\u{2030}'),
    Some('\u{0160}'),
    Some('\u{2039}'),
    Some('\u{0152}'),
    None,
    Some('\u{017d}'),
    None,
    None,
    Some('\u{2018}'),
    Some('\u{2019}'),
    Some('\u{201c}'),
    Some('\u{201d}'),
    Some('\u{2022}'),
    Some('\u{2013}'),
    Some('\u{2014}'),
    Some('\u{02dc}'),
    Some('\u{2122}'),
    Some('\u{0161}'),
    Some('\u{203a}'),
    Some('\u{0153}'),
    None,
    Some('\u{017e}'),
    Some('\u{0178}'),
];

fn cp1252_char(b: u8) -> char {
    match b {
        0x80..=0x9f => CP1252_HIGH[usize::from(b - 0x80)].unwrap_or('\u{fffd}'),
        _ => char::from(b),
    }
}

#[must_use]
pub fn decode_body(body: &[u8]) -> String {
    match std::str::from_utf8(body) {
        Ok(text) => text.to_string(),
        Err(_) => body.iter().map(|&b| cp1252_char(b)).collect(),
    }
}
