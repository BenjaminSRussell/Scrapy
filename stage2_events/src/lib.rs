//! Rust port of the stage 2 events extractor, `src/stage2/intelligent_analyzer.py`:
//! schema.org Event stubs from JSON-LD and microdata, and h-event stubs.
//!
//! Parity is by golden: `scripts/stage2_events_golden.py` writes the Python output for
//! each fixture in `tests/fixtures`, and `tests/parity.rs` compares this crate to it.
//!
//! Known differences from the Python original (BeautifulSoup `html.parser`):
//! the Rust side parses with `scraper` (html5ever), so malformed markup can build a
//! different tree; JSON numbers use Python's `str()` for ints and for floats with a
//! fraction, but exponent-form floats may print differently; `serde_json` rejects the
//! non-standard `NaN`/`Infinity` that Python's `json` accepts.

use scraper::{ElementRef, Html, Node};
use serde_json::{Map, Value};
use std::collections::HashSet;

pub mod people;

/// `_EVENT_STUB_CAP`: at most this many stubs per page.
pub const EVENT_STUB_CAP: usize = 50;
const MAX_DEPTH: usize = 12;

/// One event stub. Field order is the output order.
#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct Stub {
    pub source: String,
    pub name: String,
    pub start: String,
    pub end: String,
    pub url: String,
    pub location: String,
}

/// `events_json_field` with the flag on: a compact JSON array, `ensure_ascii=False`.
pub fn events_json_field(html: &str) -> String {
    let items: Vec<String> = extract_event_stubs(html)
        .iter()
        .map(|s| {
            format!(
                "{{\"source\":{},\"name\":{},\"start\":{},\"end\":{},\"url\":{},\"location\":{}}}",
                js(&s.source),
                js(&s.name),
                js(&s.start),
                js(&s.end),
                js(&s.url),
                js(&s.location)
            )
        })
        .collect();
    format!("[{}]", items.join(","))
}

fn js(s: &str) -> String {
    serde_json::to_string(s).expect("a string always serialises")
}

/// `extract_event_stubs`: JSON-LD, then microdata, then h-event, capped and de-duplicated.
pub fn extract_event_stubs(html: &str) -> Vec<Stub> {
    if html.is_empty() {
        return Vec::new();
    }
    let doc = Html::parse_document(html);
    let mut rows = jsonld_event_stubs(&doc);
    rows.extend(microdata_event_stubs(&doc));
    rows.extend(h_event_stubs(&doc));
    cap_event_stubs(rows)
}

fn cap_event_stubs(rows: Vec<Stub>) -> Vec<Stub> {
    let mut seen: HashSet<(String, String, String, String)> = HashSet::new();
    let mut kept = Vec::new();
    for row in rows {
        if row.name.is_empty() && row.start.is_empty() && row.url.is_empty() {
            continue;
        }
        let key = (
            row.source.clone(),
            row.name.clone(),
            row.start.clone(),
            row.url.clone(),
        );
        if !seen.insert(key) {
            continue;
        }
        kept.push(row);
        if kept.len() >= EVENT_STUB_CAP {
            break;
        }
    }
    kept
}

fn all_elements(doc: &Html) -> impl Iterator<Item = ElementRef<'_>> {
    doc.tree.root().descendants().filter_map(ElementRef::wrap)
}

// ---- JSON-LD ----------------------------------------------------------------

fn jsonld_event_stubs(doc: &Html) -> Vec<Stub> {
    let mut rows: Vec<Stub> = Vec::new();
    for script in all_elements(doc).filter(|e| e.value().name() == "script") {
        let kind = script.value().attr("type").unwrap_or("");
        if !kind.to_lowercase().contains("ld+json") {
            continue;
        }
        let mut payload = own_text(script).trim().to_string();
        if let Some(rest) = payload.strip_prefix("<!--") {
            payload = rest.strip_suffix("-->").unwrap_or(rest).trim().to_string();
        }
        if payload.is_empty() {
            continue;
        }
        let Ok(data) = serde_json::from_str::<Value>(&payload) else {
            continue;
        };
        walk_jsonld(&data, &mut rows, 0);
        if rows.len() >= EVENT_STUB_CAP {
            break;
        }
    }
    rows
}

/// `_walk_jsonld`: an event node adds a stub, then its children are walked.
fn walk_jsonld(node: &Value, rows: &mut Vec<Stub>, depth: usize) {
    if depth > MAX_DEPTH || rows.len() >= EVENT_STUB_CAP {
        return;
    }
    match node {
        Value::Array(items) => {
            for item in items {
                walk_jsonld(item, rows, depth + 1);
            }
        }
        Value::Object(map) => {
            if is_schema_event(map.get("@type")) {
                rows.push(schema_stub(map));
            }
            for (key, value) in map {
                if key == "@type" || !(value.is_object() || value.is_array()) {
                    continue;
                }
                walk_jsonld(value, rows, depth + 1);
            }
        }
        _ => {}
    }
}

fn schema_stub(map: &Map<String, Value>) -> Stub {
    let url = text_value(map.get("url"));
    let url = if url.is_empty() {
        text_value(map.get("@id"))
    } else {
        url
    };
    Stub {
        source: "schema.org".into(),
        name: text_value(map.get("name")),
        start: text_value(map.get("startDate")),
        end: text_value(map.get("endDate")),
        url,
        location: text_value(map.get("location")),
    }
}

/// `_text_value`: a string is trimmed; an object gives its name, url or @id; a list joins its parts with ", ".
fn text_value(value: Option<&Value>) -> String {
    match value {
        None | Some(Value::Null) | Some(Value::Bool(_)) => String::new(),
        Some(Value::String(s)) => s.trim().to_string(),
        Some(Value::Number(n)) => python_number(n),
        Some(Value::Object(map)) => {
            for key in ["name", "url", "@id"] {
                let text = text_value(map.get(key));
                if !text.is_empty() {
                    return text;
                }
            }
            String::new()
        }
        Some(Value::Array(items)) => items
            .iter()
            .map(|item| text_value(Some(item)))
            .filter(|t| !t.is_empty())
            .collect::<Vec<_>>()
            .join(", "),
    }
}

/// Python `str()` for a JSON number: ints as they are, floats always with a point (`2026.0`).
fn python_number(n: &serde_json::Number) -> String {
    if let Some(i) = n.as_i64() {
        return i.to_string();
    }
    if let Some(u) = n.as_u64() {
        return u.to_string();
    }
    let f = n.as_f64().unwrap_or(f64::NAN);
    if f.fract() == 0.0 && f.abs() < 1e16 {
        format!("{f:.1}")
    } else {
        f.to_string()
    }
}

/// `_is_schema_event`: `Event`, or any type name ending in `Event`, after the local name.
fn is_schema_event(value: Option<&Value>) -> bool {
    schema_type_names(value)
        .iter()
        .any(|n| n == "Event" || n.ends_with("Event"))
}

fn is_schema_event_token(token: &str) -> bool {
    is_schema_event(Some(&Value::String(token.to_string())))
}

fn schema_type_names(value: Option<&Value>) -> Vec<String> {
    let raw: Vec<&str> = match value {
        Some(Value::String(s)) => vec![s.as_str()],
        Some(Value::Array(items)) => items.iter().filter_map(Value::as_str).collect(),
        _ => Vec::new(),
    };
    raw.into_iter()
        .filter(|t| !t.trim().is_empty())
        .map(local_schema_name)
        .collect()
}

/// `_local_schema_name`: the part after the last `/` and then after the last `:`.
fn local_schema_name(token: &str) -> String {
    let after_slash = token.rsplit('/').next().unwrap_or(token);
    after_slash
        .rsplit(':')
        .next()
        .unwrap_or(after_slash)
        .trim()
        .to_string()
}

// ---- microdata and h-event --------------------------------------------------

fn attr_tokens<'a>(el: &ElementRef<'a>, name: &str) -> Vec<&'a str> {
    el.value()
        .attr(name)
        .map(|s| s.split_whitespace().collect())
        .unwrap_or_default()
}

fn is_h_event(el: &ElementRef) -> bool {
    attr_tokens(el, "class").contains(&"h-event")
}

fn is_microdata_event(el: &ElementRef) -> bool {
    attr_tokens(el, "itemtype")
        .iter()
        .any(|t| is_schema_event_token(t))
}

/// `_inside_nested`: true when an ancestor of `node`, below `root`, matches `marker`.
fn inside_nested(
    root: &ElementRef,
    node: &ElementRef,
    marker: impl Fn(&ElementRef) -> bool,
) -> bool {
    let mut current = node.parent();
    while let Some(c) = current {
        if c.id() == root.id() {
            break;
        }
        if let Some(el) = ElementRef::wrap(c) {
            if marker(&el) {
                return true;
            }
        }
        current = c.parent();
    }
    false
}

fn microdata_event_stubs(doc: &Html) -> Vec<Stub> {
    let mut rows = Vec::new();
    for tag in all_elements(doc) {
        if !is_microdata_event(&tag) || inside_nested(&tag, &tag, is_microdata_event) {
            continue;
        }
        rows.push(Stub {
            source: "schema.org".into(),
            name: prop_text(&tag, "name"),
            start: prop_text(&tag, "startDate"),
            end: prop_text(&tag, "endDate"),
            url: prop_text(&tag, "url"),
            location: prop_text(&tag, "location"),
        });
    }
    rows
}

fn h_event_stubs(doc: &Html) -> Vec<Stub> {
    let mut rows = Vec::new();
    for tag in all_elements(doc) {
        if !is_h_event(&tag) || inside_nested(&tag, &tag, is_h_event) {
            continue;
        }
        rows.push(Stub {
            source: "h-event".into(),
            name: mf_text(&tag, "p-name"),
            start: mf_text(&tag, "dt-start"),
            end: mf_text(&tag, "dt-end"),
            url: mf_text(&tag, "u-url"),
            location: mf_text(&tag, "p-location"),
        });
    }
    rows
}

/// `_prop_text`: the first `itemprop` element below `root`, outside any nested item.
fn prop_text(root: &ElementRef, prop: &str) -> String {
    for node in root.descendants().skip(1).filter_map(ElementRef::wrap) {
        if !attr_tokens(&node, "itemprop").contains(&prop) {
            continue;
        }
        if inside_nested(root, &node, |t| t.value().attr("itemscope").is_some()) {
            continue;
        }
        let name = node.value().name();
        if prop == "url" && name == "a" {
            if let Some(href) = node
                .value()
                .attr("href")
                .map(str::trim)
                .filter(|h| !h.is_empty())
            {
                return href.to_string();
            }
        }
        if name == "time" {
            if let Some(when) = node
                .value()
                .attr("datetime")
                .map(str::trim)
                .filter(|w| !w.is_empty())
            {
                return when.to_string();
            }
        }
        let text = get_text(&node);
        if !text.is_empty() {
            return text;
        }
    }
    String::new()
}

/// `_mf_text`: the first element with the microformat class below `root`, outside any nested h-event.
fn mf_text(root: &ElementRef, class_name: &str) -> String {
    for node in root.descendants().skip(1).filter_map(ElementRef::wrap) {
        if !attr_tokens(&node, "class").contains(&class_name) {
            continue;
        }
        if inside_nested(root, &node, is_h_event) {
            continue;
        }
        let name = node.value().name();
        if class_name.starts_with("dt-") {
            if let Some(when) = node
                .value()
                .attr("datetime")
                .map(str::trim)
                .filter(|w| !w.is_empty())
            {
                return when.to_string();
            }
        }
        if class_name.starts_with("u-") && name == "a" {
            if let Some(href) = node
                .value()
                .attr("href")
                .map(str::trim)
                .filter(|h| !h.is_empty())
            {
                return href.to_string();
            }
        }
        let text = get_text(&node);
        if !text.is_empty() {
            return text;
        }
    }
    String::new()
}

/// BeautifulSoup `get_text(" ", strip=True)`: stripped text pieces joined by a space.
/// Text inside `<script>` or `<style>` is left out, as bs4 leaves out its Script and
/// Stylesheet strings, unless the element itself is the script or style.
fn get_text(el: &ElementRef) -> String {
    let own_raw = is_raw_text(el.value().name());
    let mut pieces: Vec<String> = Vec::new();
    for node in el.descendants() {
        let Node::Text(text) = node.value() else {
            continue;
        };
        let raw_below = node.ancestors().take_while(|a| a.id() != el.id()).any(|a| {
            a.value()
                .as_element()
                .is_some_and(|e| is_raw_text(e.name()))
        });
        if !own_raw && raw_below {
            continue;
        }
        let piece = text.text.trim();
        if !piece.is_empty() {
            pieces.push(piece.to_string());
        }
    }
    pieces.join(" ")
}

fn is_raw_text(name: &str) -> bool {
    name == "script" || name == "style"
}

/// The text children of a script: the payload of its `.string`.
fn own_text(el: ElementRef) -> String {
    el.children()
        .filter_map(|c| match c.value() {
            Node::Text(t) => Some(t.text.to_string()),
            _ => None,
        })
        .collect()
}
