//! Port of the deterministic part of `IntelligentAnalyzer._extract_citations`:
//! `<meta>` citation rows (source "meta") and DOI-scan rows (source "doi"), in
//! the same order the Python code appends them. The optional scholarly parser,
//! the dedupe and the cap stay in Python, so behaviour is unchanged there.
//!
//! Known approximations (listed in the PR as NOT verified): `\d` and `\w` are
//! ASCII-digit and Unicode-alphanumeric here, not the exact Python Unicode
//! categories; meta tags come from html5ever, not html.parser, so malformed
//! HTML can differ.

use scraper::{Html, Selector};
use serde::Serialize;
use std::collections::HashMap;

use crate::is_py_space;

/// `_SCAN_LIMIT` in Python: DOI scanning stops after this many characters.
const SCAN_LIMIT: usize = 500_000;
const MAX_AUTHORS: usize = 30;
const META_DOI: [&str; 5] = [
    "citation_doi",
    "dc.identifier.doi",
    "prism.doi",
    "doi",
    "dc.identifier",
];
const META_TITLE: [&str; 3] = ["citation_title", "dc.title", "prism.title"];
const META_AUTHOR: [&str; 3] = ["citation_author", "citation_authors", "dc.creator"];
const META_JOURNAL: [&str; 2] = ["citation_journal_title", "prism.publicationname"];
const META_DATE: [&str; 4] = [
    "citation_publication_date",
    "citation_date",
    "prism.publicationdate",
    "dc.date",
];

#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct Citation {
    pub doi: String,
    pub title: String,
    pub authors: Vec<String>,
    pub journal: String,
    pub year: String,
    pub raw: String,
    pub source: String,
}

/// Python `_citation()`: the same truncation as the Python helper.
fn citation(
    doi: &str,
    title: &str,
    authors: Vec<String>,
    journal: &str,
    year: &str,
    raw: &str,
    source: &str,
) -> Citation {
    Citation {
        doi: doi.to_string(),
        title: title.chars().take(500).collect(),
        authors,
        journal: journal.chars().take(300).collect(),
        year: year.to_string(),
        raw: raw.chars().take(500).collect(),
        source: source.to_string(),
    }
}

fn py_strip(s: &str) -> &str {
    s.trim_matches(is_py_space)
}

/// Python `\w` for str (approximation: alphanumeric or underscore).
fn is_word(c: char) -> bool {
    c == '_' || c.is_alphanumeric()
}

fn is_digit(c: char) -> bool {
    c.is_ascii_digit()
}

/// The `[-._;()/:A-Za-z0-9]` class of `_DOI_BODY`.
fn is_body(c: char) -> bool {
    matches!(c, '-' | '.' | '_' | ';' | '(' | ')' | '/' | ':') || c.is_ascii_alphanumeric()
}

/// End index of `10\.\d{4,9}/[body]+` starting exactly at `i`, if it matches.
/// The pattern needs no backtracking: after the digits only `/` can follow.
fn doi_match_end(chars: &[char], i: usize) -> Option<usize> {
    if chars.get(i..i + 3) != Some(&['1', '0', '.'][..]) {
        return None;
    }
    let mut j = i + 3;
    while j < chars.len() && is_digit(chars[j]) {
        j += 1;
    }
    let digits = j - (i + 3);
    if !(4..=9).contains(&digits) || chars.get(j) != Some(&'/') {
        return None;
    }
    let mut k = j + 1;
    while k < chars.len() && is_body(chars[k]) {
        k += 1;
    }
    (k > j + 1).then_some(k)
}

/// All non-overlapping matches of `_DOI_FIND` as `(start, end)` char indices.
/// `(?<![\w.])` is checked by hand: the match may not follow a word char or dot.
fn doi_matches(chars: &[char]) -> Vec<(usize, usize)> {
    let mut found = Vec::new();
    let mut i = 0;
    while i < chars.len() {
        let preceded_ok = i == 0 || !(is_word(chars[i - 1]) || chars[i - 1] == '.');
        match doi_match_end(chars, i) {
            Some(end) if preceded_ok => {
                found.push((i, end));
                i = end;
            }
            _ => i += 1,
        }
    }
    found
}

/// Python `_strip_doi`: drop trailing `.,;:` and unbalanced closers.
fn strip_doi(raw: &str) -> String {
    let mut doi: Vec<char> = py_strip(raw).chars().collect();
    while let Some(&last) = doi.last() {
        if matches!(last, '.' | ',' | ';' | ':') {
            doi.pop();
            continue;
        }
        let opener = match last {
            ')' => Some('('),
            ']' => Some('['),
            '}' => Some('{'),
            '>' => Some('<'),
            _ => None,
        };
        if let Some(open) = opener {
            let closers = doi.iter().filter(|&&c| c == last).count();
            let openers = doi.iter().filter(|&&c| c == open).count();
            if closers > openers {
                doi.pop();
                continue;
            }
        }
        break;
    }
    doi.into_iter().collect()
}

/// `_DOI_EXACT.fullmatch`: `10\.\d{4,9}/[body]+` over the whole string.
fn is_doi_exact(s: &str) -> bool {
    let chars: Vec<char> = s.chars().collect();
    doi_match_end(&chars, 0) == Some(chars.len())
}

/// Python `_normalize_doi`: first DOI in the stripped value, or "".
pub fn normalize_doi(value: &str) -> String {
    let chars: Vec<char> = py_strip(value).chars().collect();
    let Some(&(start, end)) = doi_matches(&chars).first() else {
        return String::new();
    };
    let doi = strip_doi(&chars[start..end].iter().collect::<String>());
    if doi.is_empty() || doi.chars().count() > 256 || !is_doi_exact(&doi) {
        return String::new();
    }
    doi
}

/// Python `_dois_in`: every valid DOI in the first `SCAN_LIMIT` characters.
pub fn dois_in(blob: &str) -> Vec<String> {
    if blob.is_empty() {
        return Vec::new();
    }
    let chars: Vec<char> = blob.chars().take(SCAN_LIMIT).collect();
    doi_matches(&chars)
        .into_iter()
        .map(|(start, end)| strip_doi(&chars[start..end].iter().collect::<String>()))
        .filter(|doi| !doi.is_empty() && doi.chars().count() <= 256 && is_doi_exact(doi))
        .collect()
}

/// Python `_year`: the first `\b(1[6-9]\d{2}|20\d{2})\b` in the value.
pub fn year(value: &str) -> String {
    let chars: Vec<char> = value.chars().collect();
    for i in 0..chars.len().saturating_sub(3) {
        let w = &chars[i..i + 4];
        let plausible =
            (w[0] == '1' && ('6'..='9').contains(&w[1]) && is_digit(w[2]) && is_digit(w[3]))
                || (w[0] == '2' && w[1] == '0' && is_digit(w[2]) && is_digit(w[3]));
        let before_ok = i == 0 || !is_word(chars[i - 1]);
        let after_ok = i + 4 == chars.len() || !is_word(chars[i + 4]);
        if plausible && before_ok && after_ok {
            return w.iter().collect();
        }
    }
    String::new()
}

/// Python `_authors` for a list of strings: stripped, at most 30, 300 chars each.
fn authors(values: &[String]) -> Vec<String> {
    let mut names = Vec::new();
    for value in values {
        let text = py_strip(value);
        if !text.is_empty() {
            names.push(text.chars().take(300).collect());
        }
        if names.len() >= MAX_AUTHORS {
            break;
        }
    }
    names
}

/// Python `_meta_groups`: lowercased key (name, else property, else itemprop)
/// to the stripped non-empty `content` values, in document order.
fn meta_groups(html: &str) -> HashMap<String, Vec<String>> {
    let mut grouped: HashMap<String, Vec<String>> = HashMap::new();
    let document = Html::parse_document(html);
    let selector = Selector::parse("meta").expect("static selector");
    for tag in document.select(&selector) {
        let attrs = tag.value();
        // Python: `tag.get("name") or tag.get("property") or ...`, so the first truthy raw value wins.
        let key = [
            attrs.attr("name"),
            attrs.attr("property"),
            attrs.attr("itemprop"),
        ]
        .into_iter()
        .flatten()
        .find(|v| !v.is_empty())
        .unwrap_or("");
        let key_text = py_strip(key).to_lowercase();
        let Some(content) = attrs.attr("content") else {
            continue;
        };
        let content = py_strip(content);
        if key_text.is_empty() || content.is_empty() {
            continue;
        }
        grouped
            .entry(key_text)
            .or_default()
            .push(content.to_string());
    }
    grouped
}

fn first_meta(grouped: &HashMap<String, Vec<String>>, names: &[&str]) -> String {
    for name in names {
        if let Some(values) = grouped.get(*name) {
            if let Some(first) = values.first() {
                return first.clone();
            }
        }
    }
    String::new()
}

fn all_meta(grouped: &HashMap<String, Vec<String>>, names: &[&str]) -> Vec<String> {
    names
        .iter()
        .flat_map(|name| grouped.get(*name).cloned().unwrap_or_default())
        .collect()
}

/// Python `_meta_and_doi_rows`: the `meta` row (if any), then `doi` rows.
pub fn citation_rows(html: &str, text: &str) -> Vec<Citation> {
    let grouped = meta_groups(html);
    let mut rows = Vec::new();

    let mut doi = String::new();
    let mut raw_meta = String::new();
    for name in META_DOI {
        for value in grouped.get(name).map(Vec::as_slice).unwrap_or_default() {
            doi = normalize_doi(value);
            if !doi.is_empty() {
                raw_meta = value.clone();
                break;
            }
        }
        if !doi.is_empty() {
            break;
        }
    }
    let title = first_meta(&grouped, &META_TITLE);
    let author_list = authors(&all_meta(&grouped, &META_AUTHOR));
    let journal = first_meta(&grouped, &META_JOURNAL);
    let year_text = year(&first_meta(&grouped, &META_DATE));
    if !doi.is_empty()
        || (grouped.contains_key("citation_title") && !title.is_empty() && !author_list.is_empty())
    {
        rows.push(citation(
            &doi,
            &title,
            author_list,
            &journal,
            &year_text,
            &raw_meta,
            "meta",
        ));
    }

    let mut scanned: Vec<&str> = Vec::new();
    for blob in [html, text] {
        if blob.is_empty() || scanned.contains(&blob) {
            continue;
        }
        scanned.push(blob);
        for found in dois_in(blob) {
            rows.push(citation(&found, "", Vec::new(), "", "", &found, "doi"));
        }
    }
    rows
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn doi_lookbehind_and_strip() {
        assert_eq!(normalize_doi("doi:10.1234/abc."), "10.1234/abc");
        assert_eq!(normalize_doi("(10.1000/xyz)"), "10.1000/xyz");
        assert_eq!(normalize_doi("x10.1234/abc"), "");
        assert_eq!(normalize_doi("a.10.1234/abc"), "");
        assert_eq!(normalize_doi("10.123/abc"), "");
        assert_eq!(normalize_doi("10.1234/"), "");
        assert_eq!(normalize_doi("10.1234/a(b)"), "10.1234/a(b)");
        assert_eq!(
            dois_in("10.1234/a 10.5555/b, 10.1234/a"),
            vec!["10.1234/a", "10.5555/b", "10.1234/a"]
        );
    }

    #[test]
    fn year_boundaries() {
        assert_eq!(year("2024-01-05"), "2024");
        assert_eq!(year("12024"), "");
        assert_eq!(year("x1999"), "");
        assert_eq!(year("published 1850."), "1850");
        assert_eq!(year("2100"), "");
    }

    #[test]
    fn meta_row_and_doi_rows() {
        let html = r#"<html><head><meta name="citation_title" content=" T ">
            <meta name="citation_author" content="A B"><meta name="citation_author" content="C D">
            <meta property="citation_journal_title" content="J"><meta name="citation_date" content="2020-01-01">
            </head><body>see 10.1111/xyz.</body></html>"#;
        let rows = citation_rows(html, "");
        assert_eq!(rows.len(), 2);
        assert_eq!(rows[0].source, "meta");
        assert_eq!(rows[0].title, "T");
        assert_eq!(rows[0].authors, vec!["A B", "C D"]);
        assert_eq!(rows[0].year, "2020");
        assert_eq!(rows[1].doi, "10.1111/xyz");
    }
}
