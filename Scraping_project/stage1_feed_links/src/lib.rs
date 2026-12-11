//! Port of the pure parts of `src/stage1/feed_parser.py`: root kind, RSS and Atom link choice, href
//! preparation and the unique-with-limit walk. The XML walk (`ElementTree`, defusedxml) and urljoin /
//! `url_rejection_reason` stay in Python.
pub mod wire;

const SKIP_HREF_PREFIXES: [&str; 4] = ["#", "javascript:", "mailto:", "data:"];
const SKIP_ATOM_RELS: [&str; 6] = ["self", "enclosure", "replies", "via", "edit", "edit-media"];

/// Python `str.isspace` for the characters that `str.strip()` removes.
#[must_use]
pub fn is_py_space(c: char) -> bool {
    c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c)
}

pub fn py_strip(s: &str) -> &str {
    s.trim_matches(is_py_space)
}

/// Root element kind from its local name: `feed` is atom, `rss`/`rdf`/`channel` are rss.
#[must_use]
pub fn kind(name: &str) -> &'static str {
    match name.to_lowercase().as_str() {
        "feed" => "atom",
        "rss" | "rdf" | "channel" => "rss",
        _ => "unknown",
    }
}

/// One RSS `item`: `link` is the first non-empty stripped `link` child text (None if absent);
/// `guids` are `(isPermaLink attribute, stripped text)` for each `guid` child, in document order.
pub struct RssItem {
    pub link: Option<String>,
    pub guids: Vec<(Option<String>, String)>,
}

/// One Atom `entry`: `links` are `(rel attribute, href)` for each `link` child, where href is
/// the stripped href attribute or else the stripped text; `id` is the stripped `id` child text.
pub struct AtomEntry {
    pub links: Vec<(Option<String>, String)>,
    pub id: Option<String>,
}

/// Strip; an empty href or one starting with a skip prefix gives None. Otherwise the stripped href.
#[must_use]
pub fn prepare_href(href: &str) -> Option<String> {
    let s = py_strip(href);
    if s.is_empty() || SKIP_HREF_PREFIXES.iter().any(|p| s.starts_with(p)) {
        None
    } else {
        Some(s.to_string())
    }
}

/// Per item: the link when truthy (no guid fallback), else the first guid whose isPermaLink is not
/// "false" and whose text is non-empty. Each result is prepared with `prepare_href`.
#[must_use]
pub fn rss_choose(items: &[RssItem]) -> Vec<Option<String>> {
    items
        .iter()
        .map(|item| {
            let chosen: Option<String> = match &item.link {
                Some(link) if !link.is_empty() => Some(link.clone()),
                _ => item.guids.iter().find_map(|(attr, text)| {
                    let raw = match attr {
                        Some(a) if !a.is_empty() => a.as_str(),
                        _ => "true",
                    };
                    let permalink = py_strip(raw).to_lowercase();
                    if permalink == "false" || text.is_empty() {
                        None
                    } else {
                        Some(text.clone())
                    }
                }),
            };
            chosen.and_then(|c| prepare_href(&c))
        })
        .collect()
}

/// Per entry: the first `alternate` link wins outright; otherwise the first other allowed link.
/// Links with an empty href or a skipped rel are ignored. Without a link, an `id` starting with
/// http:// or https:// is used. Each result is prepared with `prepare_href`.
#[must_use]
pub fn atom_choose(entries: &[AtomEntry]) -> Vec<Option<String>> {
    entries
        .iter()
        .map(|entry| {
            let mut chosen: Option<String> = None;
            for (rel_raw, href) in &entry.links {
                let raw = match rel_raw {
                    Some(r) if !r.is_empty() => r.as_str(),
                    _ => "alternate",
                };
                let rel = py_strip(raw).to_lowercase();
                if href.is_empty() || SKIP_ATOM_RELS.contains(&rel.as_str()) {
                    continue;
                }
                if rel == "alternate" {
                    chosen = Some(href.clone());
                    break;
                }
                if chosen.is_none() {
                    chosen = Some(href.clone());
                }
            }
            if chosen.is_none() {
                if let Some(id) = &entry.id {
                    if id.starts_with("http://") || id.starts_with("https://") {
                        chosen = Some(id.clone());
                    }
                }
            }
            chosen.and_then(|c| if c.is_empty() { None } else { prepare_href(&c) })
        })
        .collect()
}

/// Distinct URLs in order. Stops after appending when the count reaches `limit`, so a limit of 0
/// still returns the first URL (kept to match the Python behaviour).
#[must_use]
pub fn unique(urls: &[String], limit: i64) -> Vec<String> {
    let mut out: Vec<String> = Vec::new();
    let mut seen: std::collections::HashSet<&str> = std::collections::HashSet::new();
    for url in urls {
        if !seen.insert(url.as_str()) {
            continue;
        }
        out.push(url.clone());
        if out.len() as i64 >= limit {
            break;
        }
    }
    out
}
