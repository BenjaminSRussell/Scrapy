//! Port of the deterministic core of `IntelligentAnalyzer._analyze_html`:
//! boilerplate-stripped text, word/char counts, text-to-HTML ratio, quality score
//! and `.pdf` link detection. Keywords (YAKE), citations, events and people stay
//! in Python. Thresholds (`is_low_quality`, `is_massive_doc`) are applied by the
//! caller so config stays in one place.

use ego_tree::NodeRef;
use scraper::{Html, Node};
use serde::Serialize;

pub mod citations;

const SKIPPED: [&str; 7] = [
    "script", "style", "nav", "header", "footer", "aside", "iframe",
];

/// Python `str.isspace` / regex `\s` for str.
pub(crate) fn is_py_space(c: char) -> bool {
    c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c)
}

#[derive(Debug, Serialize, PartialEq)]
pub struct Metrics {
    pub text: String,
    pub word_count: usize,
    pub content_length: usize,
    pub html_length: usize,
    pub text_to_html_ratio: f64,
    pub pdf_links: Vec<String>,
    pub quality_score: f64,
}

/// Python `round(x, 3)` (correctly rounded, ties to even) via exact decimal formatting.
pub fn round3(x: f64) -> f64 {
    format!("{x:.3}").parse().unwrap_or(x)
}

pub fn quality_score(word_count: usize, ratio: f64) -> f64 {
    let word_score = (word_count as f64 / 1000.0).min(0.6);
    let ratio_score = (ratio * 0.4).min(0.4);
    round3(word_score + ratio_score)
}

/// Mirror of `_is_pdf_link`: `posixpath.splitext(urlparse(href).path)[1].lower() == ".pdf"`.
pub fn is_pdf_link(href: &str) -> bool {
    // urlsplit drops tab/CR/LF anywhere and strips leading C0 controls and space.
    let cleaned: String = href
        .chars()
        .filter(|c| !matches!(c, '\t' | '\r' | '\n'))
        .collect();
    let mut rest = cleaned.trim_start_matches(|c: char| c <= ' ');
    if let Some(i) = rest.find('#') {
        rest = &rest[..i];
    }
    if let Some(i) = rest.find('?') {
        rest = &rest[..i];
    }
    // scheme
    if let Some(i) = rest.find(':') {
        let scheme = &rest[..i];
        let mut cs = scheme.chars();
        let ok = cs.next().is_some_and(|c| c.is_ascii_alphabetic())
            && cs.all(|c| c.is_ascii_alphanumeric() || matches!(c, '+' | '-' | '.'));
        if ok {
            rest = &rest[i + 1..];
        }
    }
    // netloc
    if let Some(after) = rest.strip_prefix("//") {
        rest = match after.find('/') {
            Some(i) => &after[i..],
            None => "",
        };
    }
    // urlparse splits ;params off the last path segment only
    let seg_start = rest.rfind('/').map_or(0, |i| i + 1);
    let path = match rest[seg_start..].find(';') {
        Some(i) => &rest[..seg_start + i],
        None => rest,
    };
    // posixpath.splitext
    let base = &path[path.rfind('/').map_or(0, |i| i + 1)..];
    let trimmed = base.trim_start_matches('.');
    if trimmed.is_empty() {
        return false;
    }
    let lead = base.len() - trimmed.len();
    match trimmed.rfind('.') {
        Some(i) => base[lead + i..].to_lowercase() == ".pdf",
        None => false,
    }
}

/// Document-order walk with an explicit stack, so deeply nested HTML cannot overflow
/// the thread stack (review M1). Skipped elements drop their whole subtree.
fn walk(root: NodeRef<Node>, tokens: &mut Vec<String>, hrefs: &mut Vec<String>) {
    let mut stack = vec![root];
    while let Some(node) = stack.pop() {
        match node.value() {
            Node::Element(el) => {
                if SKIPPED.contains(&el.name()) {
                    continue;
                }
                if el.name() == "a" {
                    if let Some(h) = el.attr("href") {
                        hrefs.push(h.to_string());
                    }
                }
            }
            Node::Text(t) => {
                for w in t.split(is_py_space).filter(|w| !w.is_empty()) {
                    tokens.push(w.to_string());
                }
            }
            _ => {}
        }
        // Reverse so the first child is popped (visited) first.
        stack.extend(node.children().rev());
    }
}

pub fn analyze_html(html: &str) -> Metrics {
    let doc = Html::parse_document(html);
    let mut tokens = Vec::new();
    let mut hrefs = Vec::new();
    walk(doc.tree.root(), &mut tokens, &mut hrefs);
    let text = tokens.join(" ");
    let word_count = tokens.len();
    let content_length = text.chars().count();
    let html_length = html.chars().count();
    let ratio = if html_length > 0 {
        content_length as f64 / html_length as f64
    } else {
        0.0
    };
    Metrics {
        text,
        word_count,
        content_length,
        html_length,
        text_to_html_ratio: round3(ratio),
        pdf_links: hrefs.into_iter().filter(|h| is_pdf_link(h)).collect(),
        quality_score: quality_score(word_count, ratio),
    }
}
