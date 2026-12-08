//! Wire format for the bin and the golden test. Canonical JSON (sorted keys, compact, non-ASCII escaped).
use crate::{is_likely_template, is_skipped_href, is_valid_components, looks_like_url, trim_match};
use serde_json::{Value, json};

pub fn canonical(v: &Value) -> String {
    let s = serde_json::to_string(v).expect("json serialises");
    let mut out = String::with_capacity(s.len());
    for c in s.chars() {
        if c.is_ascii() {
            out.push(c);
        } else {
            let mut units = [0u16; 2];
            for u in c.encode_utf16(&mut units) {
                out.push_str(&format!("{}u{:04x}", char::from(92u8), u));
            }
        }
    }
    out
}

pub fn respond(op: &str, args: &Value) -> Value {
    let s = |k: &str| args[k].as_str().unwrap_or("").to_string();
    match op {
        "is_likely_template" => json!({"ok": true, "value": is_likely_template(&s("url")), "error": null}),
        "looks_like_url" => json!({"ok": true, "value": looks_like_url(&s("decoded")), "error": null}),
        "trim_match" => json!({"ok": true, "value": trim_match(&s("match")), "error": null}),
        "is_skipped_href" => json!({"ok": true, "value": is_skipped_href(&s("url")), "error": null}),
        "is_valid_components" => {
            let allowed: Vec<String> = args["allowed_domains"]
                .as_array()
                .map(|a| a.iter().map(|v| v.as_str().unwrap_or("").to_string()).collect())
                .unwrap_or_default();
            json!({"ok": true, "value": is_valid_components(&s("scheme"), &s("netloc"), &allowed), "error": null})
        }
        other => json!({"ok": false, "value": null, "error": format!("unknown op {other}")}),
    }
}
