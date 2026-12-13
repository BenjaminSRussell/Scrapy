//! Port of `src/stage2/people_directory.py` (#642): faculty/staff person cards on one page.
//!
//! Parity is by golden: `scripts/stage2_people_golden.py` writes the Python output for each
//! HTML fixture, and `tests/people_parity.rs` compares this module to it.
//!
//! Known differences from the Python original:
//! - BeautifulSoup `html.parser` vs `scraper` (html5ever): malformed markup can build a
//!   different tree. The fixtures are well formed.
//! - `str.casefold()` is approximated by `to_lowercase()` plus `ß` → `ss`.
//! - Python `str.isalpha`/`isdigit` vs Rust `is_alphabetic`/`is_numeric`: they can disagree on
//!   rare Unicode categories.
//! - Python's `unicodedata.combining(c)` (non-zero canonical combining class) is used directly.

use regex::Regex;
use scraper::{ElementRef, Html, Node};
use serde_json::{json, Value};
use std::collections::{HashMap, HashSet};
use std::sync::OnceLock;
use unicode_normalization::char::canonical_combining_class;
use unicode_normalization::UnicodeNormalization;

const MAX_CARD_CHARS: usize = 900;
/// `round(PersonItem.MIN_CONFIDENCE * 100)`
const EMIT_SCORE: i64 = 85;
const STRUCTURE_SCHEMA: i64 = 50;
const STRUCTURE_VCARD: i64 = 45;
const STRUCTURE_CARD: i64 = 35;
const STRUCTURE_LOOSE: i64 = 20;
const POINTS_MARKED_NAME: i64 = 20;
const POINTS_EMAIL: i64 = 15;
const POINTS_MARKED_TITLE: i64 = 20;

const VCARD_CLASSES: &[&str] = &["vcard", "h-card", "hcard"];
const STRONG_CARD: &[&str] = &[
    "person-card",
    "faculty-card",
    "profile-card",
    "directory-card",
    "staff-card",
    "faculty-member",
    "staff-member",
    "directory-entry",
];
const LOOSE_CARD: &[&str] = &["person", "profile"];
const NAME_CLASSES: &[&str] = &[
    "fn",
    "p-name",
    "person-name",
    "faculty-name",
    "profile-name",
    "directory-name",
];
const TITLE_CLASSES: &[&str] = &[
    "p-job-title",
    "job-title",
    "jobtitle",
    "faculty-title",
    "person-title",
    "rank",
];
const VCARD_TITLE_CLASSES: &[&str] = &["title", "role"];
const EMAIL_CLASSES: &[&str] = &["email", "u-email", "p-email", "person-email"];

const GENERIC_LOCAL: &[&str] = &[
    "info",
    "contact",
    "contacts",
    "webmaster",
    "admin",
    "administrator",
    "admissions",
    "office",
    "help",
    "support",
    "noreply",
    "no-reply",
    "donotreply",
    "department",
    "dept",
    "faculty",
    "staff",
    "directory",
    "registrar",
    "hr",
    "communications",
    "media",
    "press",
    "news",
    "feedback",
    "hello",
    "team",
    "dean",
    "deansoffice",
    "chair",
    "undergrad",
    "graduate",
    "students",
    "mailbox",
    "email",
    "mail",
    "jobs",
    "careers",
    "security",
    "privacy",
    "postmaster",
    "root",
    "abuse",
    "marketing",
    "events",
    "calendar",
    "library",
    "helpdesk",
    "service",
    "services",
    "general",
    "enquiries",
    "inquiries",
];
const NAME_STOP: &[&str] = &[
    "university",
    "department",
    "dept",
    "office",
    "college",
    "school",
    "faculty",
    "staff",
    "directory",
    "contact",
    "admissions",
    "committee",
    "center",
    "centre",
    "institute",
    "program",
    "programme",
    "services",
    "service",
    "information",
    "webmaster",
    "news",
    "about",
    "undergraduate",
    "graduate",
    "students",
    "student",
    "homepage",
    "welcome",
    "research",
    "professor",
    "lecturer",
    "instructor",
];
const TITLE_BAN: &[&str] = &[
    "published",
    "today",
    "please",
    "click",
    "contact",
    "http",
    "https",
    "www",
    "teaches",
    "advises",
    "joined",
    "welcome",
    "homepage",
    "news",
    "read",
];

/// One person, as `PersonItem.to_record()` gives it.
#[derive(Debug, Clone, PartialEq)]
pub struct Person {
    pub name: String,
    pub email: String,
    pub title: String,
    pub source_url: String,
    /// `min(score, 100) / 100.0`
    pub confidence: f64,
}

fn person_prefix() -> &'static Regex {
    static R: OnceLock<Regex> = OnceLock::new();
    R.get_or_init(|| Regex::new(r"(?i)^(?:(?:dr|prof|mr|mrs|ms|mx|miss)\.?\s+)+").unwrap())
}

fn person_suffix() -> &'static Regex {
    static R: OnceLock<Regex> = OnceLock::new();
    R.get_or_init(|| {
        Regex::new(
            r"(?i)(?:,?\s+(?:ph\.?d\.?|m\.?d\.?|ed\.?d\.?|j\.?d\.?|m\.?s\.?|m\.?a\.?|b\.?s\.?|b\.?a\.?|jr\.?|sr\.?|ii|iii|iv))+$",
        )
        .unwrap()
    })
}

fn title_re() -> &'static Regex {
    static R: OnceLock<Regex> = OnceLock::new();
    R.get_or_init(|| {
        Regex::new(
            r"(?i)^(?:(?:(?:associate|assistant|adjunct|clinical|visiting|research|emeritus|distinguished|full)\s+){0,2}(?:professor|lecturer|instructor|dean|chair|chairperson|director|librarian)(?:\s+emerit(?:us|a))?(?:\s+and\s+(?:chair|chairperson|director|dean|professor))?(?:\s+(?:of|for)\s+[a-z][\w'’\-]*(?:\s+(?:and|&)\s+[a-z][\w'’\-]*|\s+[a-z][\w'’\-]*){0,6})?|(?:department|dept\.)\s+(?:head|chair)|head of (?:the )?department)$",
        )
        .unwrap()
    })
}

fn email_re() -> &'static Regex {
    static R: OnceLock<Regex> = OnceLock::new();
    R.get_or_init(|| Regex::new(r"^[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,}$").unwrap())
}

/// `extract_people(html, source_url, enabled=True)`. Empty for blank input.
pub fn extract_people(html: &str, source_url: &str) -> Vec<Person> {
    if html.trim().is_empty() {
        return Vec::new();
    }
    let page_url = source_url.trim();
    let doc = Html::parse_document(html);
    let root = doc.root_element();
    let mut all = vec![root];
    all.extend(descendants(root));
    let cards = innermost(all.into_iter().filter(is_card).collect());

    let mut best: HashMap<(String, String), Person> = HashMap::new();
    for card in cards {
        if let Some(item) = parse_card(card, page_url) {
            let key = (casefold(&item.name), item.email.clone());
            let replace = match best.get(&key) {
                None => true,
                Some(prev) => item.confidence > prev.confidence,
            };
            if replace {
                best.insert(key, item);
            }
        }
    }
    let mut rows: Vec<Person> = best.into_values().collect();
    rows.sort_by(|a, b| {
        casefold(&a.name)
            .cmp(&casefold(&b.name))
            .then_with(|| a.email.cmp(&b.email))
    });
    rows
}

/// JSON the Python bridge expects: a list of the `to_record()` dicts, `ensure_ascii=False`,
/// compact separators.
pub fn people_json(html: &str, source_url: &str) -> String {
    let rows: Vec<Value> = extract_people(html, source_url)
        .into_iter()
        .map(|p| {
            json!({
                "name": p.name,
                "email": p.email,
                "title": p.title,
                "source_url": p.source_url,
                "confidence": p.confidence,
            })
        })
        .collect();
    serde_json::to_string(&Value::Array(rows)).expect("json serialises")
}

/// Element descendants in document order, skipping script/style/noscript/template subtrees
/// (BeautifulSoup decomposes those before the walk).
fn descendants(el: ElementRef) -> Vec<ElementRef> {
    // Explicit stack (pre-order), so deeply nested HTML cannot overflow the thread stack.
    let mut out = Vec::new();
    let mut stack: Vec<ElementRef> = el.children().rev().filter_map(ElementRef::wrap).collect();
    while let Some(ce) = stack.pop() {
        if is_excluded(ce.value().name()) {
            continue;
        }
        out.push(ce);
        stack.extend(ce.children().rev().filter_map(ElementRef::wrap));
    }
    out
}

fn is_excluded(name: &str) -> bool {
    matches!(name, "script" | "style" | "noscript" | "template")
}

/// BeautifulSoup `get_text(" ", strip=True)`: stripped non-empty text nodes, joined by a space.
/// Comments are not text; excluded subtrees are skipped.
fn get_text(el: ElementRef) -> String {
    let mut parts: Vec<String> = Vec::new();
    text_parts(el, &mut parts);
    parts.join(" ")
}

fn text_parts(el: ElementRef, parts: &mut Vec<String>) {
    // Explicit stack (pre-order), so deeply nested HTML cannot overflow the thread stack.
    let mut stack: Vec<_> = el.children().rev().collect();
    while let Some(child) = stack.pop() {
        match child.value() {
            Node::Text(t) => {
                let s = t.trim();
                if !s.is_empty() {
                    parts.push(s.to_string());
                }
            }
            Node::Element(_) => {
                if let Some(ce) = ElementRef::wrap(child) {
                    if !is_excluded(ce.value().name()) {
                        stack.extend(ce.children().rev());
                    }
                }
            }
            _ => {}
        }
    }
}

fn is_card(el: &ElementRef) -> bool {
    if itemtypes(el).contains("person") {
        return true;
    }
    let classes = class_tokens(el);
    if any_in(&classes, VCARD_CLASSES) || any_in(&classes, STRONG_CARD) {
        return true;
    }
    any_in(&classes, LOOSE_CARD) && has_mailto(el)
}

fn parse_card(card: ElementRef, source_url: &str) -> Option<Person> {
    if text_len(card) > MAX_CARD_CHARS {
        return None;
    }
    let (structure, kind) = structure(card);
    if structure <= 0 {
        return None;
    }
    let (name, name_marked) = name_from_card(card)?;
    let (title, title_marked) = title_from_card(card, kind == "vcard")?;
    if casefold(&title) == casefold(&name) {
        return None;
    }
    let matched = matched_emails(card, &name);
    if matched.len() != 1 {
        return None;
    }
    let mut score = structure + POINTS_EMAIL;
    if name_marked {
        score += POINTS_MARKED_NAME;
    }
    if title_marked {
        score += POINTS_MARKED_TITLE;
    }
    if score < EMIT_SCORE {
        return None;
    }
    Some(Person {
        name,
        email: matched[0].clone(),
        title,
        source_url: source_url.to_string(),
        confidence: score.min(100) as f64 / 100.0,
    })
}

fn name_from_card(card: ElementRef) -> Option<(String, bool)> {
    let marked: Vec<ElementRef> =
        innermost(descendants(card).into_iter().filter(is_name_node).collect());
    if !marked.is_empty() {
        let names = unique_person_names(&marked);
        return if names.len() == 1 {
            Some((names[0].clone(), true))
        } else {
            None
        };
    }
    let headings: Vec<ElementRef> = descendants(card)
        .into_iter()
        .filter(|e| matches!(e.value().name(), "h1" | "h2" | "h3" | "h4"))
        .collect();
    let names = unique_person_names(&innermost(headings));
    if names.len() == 1 {
        Some((names[0].clone(), false))
    } else {
        None
    }
}

fn title_from_card(card: ElementRef, vcard_titles: bool) -> Option<(String, bool)> {
    let marked: Vec<ElementRef> = innermost(
        descendants(card)
            .into_iter()
            .filter(|e| is_title_node(e, vcard_titles))
            .collect(),
    );
    if !marked.is_empty() {
        let titles = unique_titles(&marked);
        return if titles.len() == 1 {
            Some((titles[0].clone(), true))
        } else {
            None
        };
    }
    let candidates: Vec<ElementRef> = descendants(card)
        .into_iter()
        .filter(|e| title_ok(&node_text(e)).is_some())
        .collect();
    let titles = unique_titles(&innermost(candidates));
    if titles.len() == 1 {
        Some((titles[0].clone(), false))
    } else {
        None
    }
}

fn matched_emails(card: ElementRef, name: &str) -> Vec<String> {
    let mut found: Vec<String> = Vec::new();
    for email in emails(card) {
        if email_matches_name(&email, name) && !found.contains(&email) {
            found.push(email);
        }
    }
    found
}

fn emails(card: ElementRef) -> Vec<String> {
    let mut found: Vec<String> = Vec::new();
    for node in descendants(card) {
        if let Some(href) = node.value().attr("href") {
            push_email(&mut found, href);
        }
        if prop_set(&node).contains("email") || any_in(&class_tokens(&node), EMAIL_CLASSES) {
            if let Some(content) = node.value().attr("content") {
                push_email(&mut found, content);
            }
            push_email(&mut found, &get_text(node));
        }
    }
    found
}

fn push_email(found: &mut Vec<String>, raw: &str) {
    if let Some(email) = parse_email(raw) {
        if !found.contains(&email) {
            found.push(email);
        }
    }
}

fn parse_email(raw: &str) -> Option<String> {
    let mut text = raw.trim();
    if text.is_empty() {
        return None;
    }
    if text.len() >= 7 && text.is_char_boundary(7) && text[..7].eq_ignore_ascii_case("mailto:") {
        text = &text[7..];
    }
    let decoded = unquote(text);
    let head = decoded.split('?').next().unwrap_or("");
    let head = head.split(',').next().unwrap_or("").trim();
    let head = head
        .trim_matches(|c| c == '<' || c == '>')
        .trim()
        .to_lowercase();
    if email_re().is_match(&head) {
        Some(head)
    } else {
        None
    }
}

/// `urllib.parse.unquote` (UTF-8, invalid bytes replaced).
fn unquote(s: &str) -> String {
    let bytes = s.as_bytes();
    let mut out: Vec<u8> = Vec::with_capacity(bytes.len());
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'%' && i + 2 < bytes.len() {
            let hex = std::str::from_utf8(&bytes[i + 1..i + 3]).ok();
            if let Some(v) = hex.and_then(|h| u8::from_str_radix(h, 16).ok()) {
                out.push(v);
                i += 3;
                continue;
            }
        }
        out.push(bytes[i]);
        i += 1;
    }
    String::from_utf8_lossy(&out).into_owned()
}

fn email_matches_name(email: &str, name: &str) -> bool {
    let before_at = email.split('@').next().unwrap_or("");
    let before_plus = before_at.split('+').next().unwrap_or("");
    let local = before_plus.trim().to_lowercase();
    if local.is_empty() {
        return false;
    }
    let folded_local = fold(&local);
    if GENERIC_LOCAL.contains(&folded_local.as_str()) {
        return false;
    }
    let head = folded_local.split(is_sep).next().unwrap_or("");
    if GENERIC_LOCAL.contains(&head) {
        return false;
    }
    let tokens = name_tokens(name);
    if tokens.len() < 2 {
        return false;
    }
    let first = tokens[0].as_str();
    let last = tokens[tokens.len() - 1].as_str();
    let parts: Vec<&str> = folded_local
        .split(is_sep)
        .filter(|p| !p.is_empty())
        .collect();
    if parts.len() >= 2 {
        if !parts.iter().all(|p| p.chars().all(char::is_alphabetic)) {
            return false;
        }
        let has_first = parts.iter().any(|part| {
            *part == first
                || part.starts_with(first)
                || (first.starts_with(part) && part.chars().count() >= 2)
        });
        let has_last = parts.iter().any(|part| {
            *part == last
                || part.starts_with(last)
                || (last.starts_with(part) && part.chars().count() >= 3)
        });
        return has_first && has_last;
    }
    let compact: String = parts.concat();
    if compact.is_empty() || !compact.chars().all(char::is_alphabetic) {
        return false;
    }
    let f0 = first.chars().next().unwrap_or_default();
    let l0 = last.chars().next().unwrap_or_default();
    let candidates = [
        format!("{f0}{last}"),
        format!("{first}{last}"),
        format!("{last}{f0}"),
        format!("{first}{l0}"),
    ];
    candidates.contains(&compact)
}

/// Separator class of `re.split(r"[._-]", ...)`.
fn is_sep(c: char) -> bool {
    c == '.' || c == '_' || c == '-'
}

fn person_name(text: &str) -> Option<String> {
    let mut cleaned = squash(text);
    cleaned = person_prefix().replace(&cleaned, "").into_owned();
    cleaned = person_suffix().replace(&cleaned, "").into_owned();
    let cleaned = cleaned.trim_matches(|c| c == ' ' || c == ',').to_string();
    if cleaned.is_empty() {
        return None;
    }
    let parts: Vec<&str> = cleaned.split(' ').collect();
    if !(2..=4).contains(&parts.len()) {
        return None;
    }
    let mut initials = 0;
    let mut words = 0;
    for part in &parts {
        if NAME_STOP.contains(&fold(part).as_str()) {
            return None;
        }
        if is_initial(part) {
            initials += 1;
            continue;
        }
        if !name_word(part) {
            return None;
        }
        words += 1;
    }
    if words < 2 || initials > 1 {
        return None;
    }
    Some(cleaned)
}

/// `re.fullmatch(r"[A-Z]\.?", part)`
fn is_initial(part: &str) -> bool {
    let b = part.as_bytes();
    match b {
        [c] => c.is_ascii_uppercase(),
        [c, b'.'] => c.is_ascii_uppercase(),
        _ => false,
    }
}

fn name_word(token: &str) -> bool {
    let chars: Vec<char> = token.chars().collect();
    if chars.len() < 2 || !chars[0].is_uppercase() {
        return false;
    }
    if chars.iter().any(|c| c.is_numeric()) {
        return false;
    }
    if !chars
        .iter()
        .all(|c| c.is_alphabetic() || "'’-.".contains(*c))
    {
        return false;
    }
    let letters: Vec<&char> = chars.iter().filter(|c| c.is_alphabetic()).collect();
    letters.len() >= 2 && letters.iter().any(|c| c.is_lowercase())
}

fn title_ok(text: &str) -> Option<String> {
    let cleaned = squash(text);
    if cleaned.is_empty() || cleaned.chars().count() > 80 || !title_re().is_match(&cleaned) {
        return None;
    }
    let banned = cleaned.split_whitespace().any(|tok| {
        let t = casefold(tok);
        let t = t.trim_matches(|c| c == '.' || c == ',');
        TITLE_BAN.contains(&t)
    });
    if banned {
        None
    } else {
        Some(cleaned)
    }
}

fn unique_person_names(nodes: &[ElementRef]) -> Vec<String> {
    let mut names: Vec<String> = Vec::new();
    for node in nodes {
        if let Some(name) = person_name(&node_text(node)) {
            if !names.contains(&name) {
                names.push(name);
            }
        }
    }
    names
}

fn unique_titles(nodes: &[ElementRef]) -> Vec<String> {
    let mut titles: Vec<String> = Vec::new();
    for node in nodes {
        if let Some(title) = title_ok(&node_text(node)) {
            if !titles.contains(&title) {
                titles.push(title);
            }
        }
    }
    titles
}

fn is_name_node(el: &ElementRef) -> bool {
    prop_set(el).contains("name") || any_in(&class_tokens(el), NAME_CLASSES)
}

fn is_title_node(el: &ElementRef, vcard_titles: bool) -> bool {
    if prop_set(el).contains("jobtitle") {
        return true;
    }
    let classes = class_tokens(el);
    any_in(&classes, TITLE_CLASSES) || (vcard_titles && any_in(&classes, VCARD_TITLE_CLASSES))
}

fn structure(card: ElementRef) -> (i64, &'static str) {
    if itemtypes(&card).contains("person") {
        return (STRUCTURE_SCHEMA, "schema");
    }
    let classes = class_tokens(&card);
    if any_in(&classes, VCARD_CLASSES) {
        return (STRUCTURE_VCARD, "vcard");
    }
    if any_in(&classes, STRONG_CARD) {
        return (STRUCTURE_CARD, "card");
    }
    if any_in(&classes, LOOSE_CARD) {
        return (STRUCTURE_LOOSE, "loose");
    }
    (0, "")
}

/// `_itemtypes`: the last path segment of each itemtype URL, lowercased.
fn itemtypes(el: &ElementRef) -> HashSet<String> {
    let raw = el.value().attr("itemtype").unwrap_or("").replace(',', " ");
    let mut found = HashSet::new();
    for part in raw.split_whitespace() {
        let before_hash = part.split('#').next().unwrap_or("");
        let trimmed = before_hash.trim_end_matches('/');
        let token = trimmed
            .rsplit('/')
            .next()
            .unwrap_or("")
            .trim()
            .to_lowercase();
        if !token.is_empty() {
            found.insert(token);
        }
    }
    found
}

fn class_tokens(el: &ElementRef) -> HashSet<String> {
    el.value()
        .attr("class")
        .unwrap_or("")
        .split_whitespace()
        .map(|s| s.to_lowercase())
        .collect()
}

fn prop_set(el: &ElementRef) -> HashSet<String> {
    el.value()
        .attr("itemprop")
        .unwrap_or("")
        .split_whitespace()
        .map(|s| s.to_lowercase())
        .collect()
}

fn any_in(set: &HashSet<String>, names: &[&str]) -> bool {
    names.iter().any(|n| set.contains(*n))
}

/// `_node_text`: the `content` attribute when it has text, else the element's text.
fn node_text(node: &ElementRef) -> String {
    match node.value().attr("content") {
        Some(c) if !c.trim().is_empty() => c.to_string(),
        _ => get_text(*node),
    }
}

fn has_mailto(el: &ElementRef) -> bool {
    descendants(*el).iter().any(|node| {
        node.value().name() == "a"
            && node
                .value()
                .attr("href")
                .is_some_and(|h| h.to_lowercase().starts_with("mailto:"))
    })
}

fn text_len(el: ElementRef) -> usize {
    squash(&get_text(el)).chars().count()
}

/// `_innermost`: drop any node that is an ancestor of another node in the list.
fn innermost(nodes: Vec<ElementRef>) -> Vec<ElementRef> {
    nodes
        .iter()
        .filter(|n| {
            !nodes
                .iter()
                .any(|o| o.id() != n.id() && o.ancestors().any(|a| a.id() == n.id()))
        })
        .copied()
        .collect()
}

/// `_name_tokens`
fn name_tokens(name: &str) -> Vec<String> {
    let cleaned = name
        .replace(['\'', '’'], "")
        .replace('-', " ");
    let mut tokens = Vec::new();
    for raw in cleaned.split_whitespace() {
        let folded = fold(raw);
        let folded = folded.trim_end_matches('.');
        if folded.chars().count() >= 2 && folded.chars().all(char::is_alphabetic) {
            tokens.push(folded.to_string());
        }
    }
    tokens
}

/// `_fold`: NFKD, drop combining characters, casefold.
fn fold(text: &str) -> String {
    let stripped: String = text
        .nfkd()
        .filter(|c| canonical_combining_class(*c) == 0)
        .collect();
    casefold(&stripped)
}

/// Approximation of `str.casefold()`.
fn casefold(text: &str) -> String {
    text.to_lowercase().replace('ß', "ss")
}

/// `_squash`: collapse whitespace runs to one space and strip.
fn squash(text: &str) -> String {
    text.split_whitespace().collect::<Vec<_>>().join(" ")
}
