//! Port of `truncate_text` (`src/utils/text_truncate.py`). Works on code points (`Vec<char>`).
//! The sentence-end regex `[.!?…。！？]["'”’)\]]*(?=\s|$)` is matched by hand: the `$` in
//! Python also matches at the search window's end (`endpos = limit + 1`), which is reproduced.
use unicode_normalization::char::canonical_combining_class;

pub const ELLIPSIS: &str = "…";
const SENTENCE_END: &[char] = &['.', '!', '?', '…', '。', '！', '？'];
const CLOSERS: &[char] = &['"', '\'', '”', '’', ')', ']'];
const JOINERS: &[char] = &['\u{200d}'];
const ABBREVIATIONS: &[&str] = &[
    "e.g", "i.e", "etc", "vs", "dr", "mr", "mrs", "ms", "prof", "sr", "jr", "st", "no", "fig",
    "u.s", "u.k", "a.m", "p.m", "inc", "ltd", "co", "dept", "univ", "approx", "al",
];

fn is_abbreviation(t: &[char], dot: usize) -> bool {
    if t[dot] != '.' {
        return false;
    }
    let mut start = dot;
    while start > 0 && (t[start - 1].is_alphabetic() || t[start - 1] == '.') {
        start -= 1;
    }
    let word: String = t[start..dot].iter().collect::<String>().to_lowercase();
    if word.is_empty() {
        return false;
    }
    if word.chars().count() == 1 && word.chars().all(char::is_alphabetic) {
        return true;
    }
    ABBREVIATIONS.contains(&word.as_str())
}

fn attached(ch: char) -> bool {
    canonical_combining_class(ch) != 0
        || JOINERS.contains(&ch)
        || ('\u{fe00}'..='\u{fe0f}').contains(&ch)
        || ('\u{1f3fb}'..='\u{1f3ff}').contains(&ch)
}

/// Largest cut `<= index` that keeps combining marks, joiners and variation selectors with their base.
#[must_use]
pub fn safe_cut(t: &[char], index: usize) -> usize {
    let mut i = index.min(t.len());
    while 0 < i && i < t.len() && (attached(t[i]) || JOINERS.contains(&t[i - 1])) {
        i -= 1;
    }
    i
}

fn collect(t: &[char], end: usize) -> String {
    t[..end].iter().collect()
}

/// `truncate_text(text, limit, ellipsis=..., min_ratio=...)`.
#[must_use]
pub fn truncate_text(text: &str, limit: i64, ellipsis: &str, min_ratio: f64) -> String {
    if limit <= 0 {
        return String::new();
    }
    let t: Vec<char> = text.chars().collect();
    let n = t.len();
    if (n as i64) <= limit {
        return text.to_string();
    }
    let limit = limit as usize;
    let budget = limit as i64 - ellipsis.chars().count() as i64;
    if budget <= 0 {
        return collect(&t, safe_cut(&t, limit));
    }
    let budget = budget as usize;

    // 2) last complete sentence whose end is within the limit
    let window_end = (limit + 1).min(n);
    let mut best: i64 = -1;
    let mut i = 0;
    while i < window_end {
        if !SENTENCE_END.contains(&t[i]) {
            i += 1;
            continue;
        }
        let mut j = i + 1;
        while j < window_end && CLOSERS.contains(&t[j]) {
            j += 1;
        }
        let lookahead_ok = j == window_end || t[j].is_whitespace();
        if !lookahead_ok {
            i += 1;
            continue;
        }
        if j > limit {
            break;
        }
        if !is_abbreviation(&t, i) {
            best = j as i64;
        }
        i = j;
    }
    let threshold = 1.max((budget as f64 * min_ratio) as i64);
    if best >= threshold {
        return collect(&t, best as usize).trim_end().to_string();
    }

    // 3) last word boundary inside the budget
    let window = &t[..(budget + 1).min(n)];
    let ws = window.iter().rposition(|c| matches!(c, ' ' | '\n' | '\t'));
    if let Some(ws) = ws {
        if ws > 0 && !collect(&t, ws).trim().is_empty() {
            return format!("{}{}", collect(&t, ws).trim_end(), ellipsis);
        }
    }

    // 4) hard cut, grapheme-safe
    format!("{}{}", collect(&t, safe_cut(&t, budget)), ellipsis)
}
