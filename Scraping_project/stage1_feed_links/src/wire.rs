//! Wire format for the bin and the golden test. Canonical JSON (sorted keys, compact, non-ASCII escaped).
use crate::{atom_choose, kind, rss_choose, unique, AtomEntry, RssItem};
use serde_json::{json, Value};
use std::fmt::Write as _;

#[must_use]
pub fn canonical(v: &Value) -> String {
    let s = serde_json::to_string(v).expect("json serialises");
    let mut out = String::with_capacity(s.len());
    for c in s.chars() {
        if (' '..='~').contains(&c) {
            out.push(c);
        } else {
            let mut units = [0u16; 2];
            for u in c.encode_utf16(&mut units) {
                let _ = write!(out, "{}u{:04x}", char::from(92u8), u);
            }
        }
    }
    out
}

fn opt_str(v: &Value) -> Option<String> {
    v.as_str().map(str::to_string)
}

fn parse_rss(items: &Value) -> Vec<RssItem> {
    items.as_array().map_or_default(|a| {
        a.iter()
            .map(|it| RssItem {
                link: opt_str(&it["link"]),
                guids: it["guids"].as_array().map_or_default(|gs| {
                    gs.iter()
                        .map(|g| (opt_str(&g[0]), g[1].as_str().unwrap_or("").to_string()))
                        .collect()
                }),
            })
            .collect()
    })
}

fn parse_atom(entries: &Value) -> Vec<AtomEntry> {
    entries.as_array().map_or_default(|a| {
        a.iter()
            .map(|e| AtomEntry {
                links: e["links"].as_array().map_or_default(|ls| {
                    ls.iter()
                        .map(|l| {
                            (
                                opt_str(&l["rel"]),
                                l["href"].as_str().unwrap_or("").to_string(),
                            )
                        })
                        .collect()
                }),
                id: opt_str(&e["id"]),
            })
            .collect()
    })
}

#[must_use]
pub fn respond(op: &str, args: &Value) -> Value {
    match op {
        "kind" => {
            json!({"ok": true, "value": kind(args["name"].as_str().unwrap_or("")), "error": null})
        }
        "rss_choose" => {
            json!({"ok": true, "value": rss_choose(&parse_rss(&args["items"])), "error": null})
        }
        "atom_choose" => {
            json!({"ok": true, "value": atom_choose(&parse_atom(&args["entries"])), "error": null})
        }
        "unique" => {
            let urls: Vec<String> = args["urls"].as_array().map_or_default(|a| {
                a.iter()
                    .map(|v| v.as_str().unwrap_or("").to_string())
                    .collect()
            });
            let limit = args["limit"].as_i64().unwrap_or(0);
            json!({"ok": true, "value": unique(&urls, limit), "error": null})
        }
        other => json!({"ok": false, "value": null, "error": format!("unknown op {other}")}),
    }
}
