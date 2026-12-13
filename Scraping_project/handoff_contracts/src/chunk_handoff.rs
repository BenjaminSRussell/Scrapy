//! Port of `src/stage3/chunk_handoff.py` (`validate_handoff`, `serialize_handoff`) and
//! `src/stage4/chunk_handoff.py` (`deserialize_handoff`). Errors are the Python messages.
use crate::pyrepr::{canonical_pretty, list_repr, repr, repr_str};
use serde_json::{json, Map, Value};

pub const SCHEMA_VERSION: i64 = 1;
pub const MAX_CHUNK_CHARS: usize = 5000;
const ENVELOPE_FIELDS: [&str; 4] = ["chunks", "schema_version", "source_url", "source_url_hash"];
const CHUNK_FIELDS: [&str; 8] = [
    "schema_version",
    "chunk_id",
    "chunk_index",
    "source_url",
    "source_url_hash",
    "text",
    "start",
    "end",
];

pub type Result<T> = std::result::Result<T, String>;

/// `_is_int`: JSON integers only; floats such as `1.0` and bools are rejected.
fn as_int(v: &Value) -> Option<i64> {
    match v {
        Value::Number(n) if n.is_i64() => n.as_i64(),
        _ => None,
    }
}

fn require_version(v: Option<&Value>) -> Result<()> {
    let null = Value::Null;
    let got = v.unwrap_or(&null);
    match as_int(got) {
        Some(x) if x == SCHEMA_VERSION => Ok(()),
        _ => Err(format!(
            "unsupported schema_version {}; expected {}",
            repr(got),
            SCHEMA_VERSION
        )),
    }
}

fn require_int(v: Option<&Value>, field: &str) -> Result<i64> {
    v.and_then(as_int)
        .ok_or_else(|| format!("{field} must be an int"))
}

fn require_token(v: Option<&Value>, field: &str) -> Result<String> {
    match v {
        Some(Value::String(s)) if !s.is_empty() && s == s.trim() => Ok(s.clone()),
        _ => Err(format!("{field} must be a non-empty string")),
    }
}

fn require_text(v: Option<&Value>, field: &str) -> Result<String> {
    match v {
        Some(Value::String(s)) => {
            let len = s.chars().count();
            if len > MAX_CHUNK_CHARS {
                return Err(format!(
                    "{field} length {len} exceeds boundary {MAX_CHUNK_CHARS}"
                ));
            }
            Ok(s.clone())
        }
        _ => Err(format!("{field} must be a string")),
    }
}

/// Python `set(payload) != set(FIELDS)` message: sorted missing and extra names.
fn field_mismatch(obj: &Map<String, Value>, expected: &[&str], prefix: &str) -> Option<String> {
    let mut missing: Vec<String> = expected
        .iter()
        .filter(|f| !obj.contains_key(**f))
        .map(std::string::ToString::to_string)
        .collect();
    let mut extra: Vec<String> = obj
        .keys()
        .filter(|k| !expected.contains(&k.as_str()))
        .cloned()
        .collect();
    if missing.is_empty() && extra.is_empty() {
        return None;
    }
    missing.sort();
    extra.sort();
    Some(format!(
        "{prefix} fields mismatch; missing={} extra={}",
        list_repr(&missing),
        list_repr(&extra)
    ))
}

/// `validate_handoff`: a canonical copy of a valid handoff, or the Python error message.
pub fn validate_handoff(payload: &Value) -> Result<Value> {
    let Value::Object(obj) = payload else {
        return Err("handoff must be a JSON object".into());
    };
    require_version(obj.get("schema_version"))?;
    if let Some(msg) = field_mismatch(obj, &ENVELOPE_FIELDS, "handoff") {
        return Err(msg);
    }
    let source_url = require_token(obj.get("source_url"), "source_url")?;
    let source_url_hash = require_token(obj.get("source_url_hash"), "source_url_hash")?;
    let Some(Value::Array(raw_chunks)) = obj.get("chunks") else {
        return Err("chunks must be a list".into());
    };
    let mut chunks = Vec::with_capacity(raw_chunks.len());
    let mut seen: Vec<String> = Vec::new();
    for (index, raw) in raw_chunks.iter().enumerate() {
        let chunk = validate_chunk(raw, index, &source_url, &source_url_hash)?;
        let id = chunk["chunk_id"].as_str().unwrap_or("").to_string();
        if seen.contains(&id) {
            return Err(format!("duplicate chunk_id {}", repr_str(&id)));
        }
        seen.push(id);
        chunks.push(chunk);
    }
    Ok(json!({
        "schema_version": SCHEMA_VERSION,
        "source_url": source_url,
        "source_url_hash": source_url_hash,
        "chunks": chunks,
    }))
}

fn validate_chunk(
    raw: &Value,
    index: usize,
    source_url: &str,
    source_url_hash: &str,
) -> Result<Value> {
    let where_ = format!("chunks[{index}]");
    let Value::Object(obj) = raw else {
        return Err(format!("{where_} must be an object"));
    };
    require_version(obj.get("schema_version"))?;
    if let Some(msg) = field_mismatch(obj, &CHUNK_FIELDS, &where_) {
        return Err(msg);
    }
    let chunk_index = require_int(obj.get("chunk_index"), &format!("{where_}.chunk_index"))?;
    if chunk_index != index as i64 {
        return Err(format!(
            "{where_}.chunk_index must be {index} to keep order, got {chunk_index}"
        ));
    }
    let text = require_text(obj.get("text"), &format!("{where_}.text"))?;
    let start = require_int(obj.get("start"), &format!("{where_}.start"))?;
    let end = require_int(obj.get("end"), &format!("{where_}.end"))?;
    let text_len = text.chars().count() as i64;
    if start < 0 || end < start || end - start != text_len {
        return Err(format!(
            "{where_} span {start}:{end} does not match text length {text_len}"
        ));
    }
    let chunk_source = require_token(obj.get("source_url"), &format!("{where_}.source_url"))?;
    let chunk_hash = require_token(
        obj.get("source_url_hash"),
        &format!("{where_}.source_url_hash"),
    )?;
    if chunk_source != source_url || chunk_hash != source_url_hash {
        return Err(format!(
            "{where_} source reference does not match the handoff"
        ));
    }
    let chunk_id = require_token(obj.get("chunk_id"), &format!("{where_}.chunk_id"))?;
    Ok(json!({
        "schema_version": SCHEMA_VERSION,
        "chunk_id": chunk_id,
        "chunk_index": chunk_index,
        "source_url": chunk_source,
        "source_url_hash": chunk_hash,
        "text": text,
        "start": start,
        "end": end,
    }))
}

/// `serialize_handoff`: canonical pretty JSON with a trailing newline.
pub fn serialize_handoff(
    source_url: &str,
    source_url_hash: &str,
    chunks: &Value,
) -> Result<String> {
    let envelope = validate_handoff(&json!({
        "schema_version": SCHEMA_VERSION,
        "source_url": source_url,
        "source_url_hash": source_url_hash,
        "chunks": chunks,
    }))?;
    Ok(format!("{}\n", canonical_pretty(&envelope)))
}

/// `deserialize_handoff`: JSON text or an object, validated.
pub fn deserialize_handoff(payload: &Value) -> Result<Value> {
    match payload {
        Value::Object(_) => validate_handoff(payload),
        Value::String(text) => {
            let loaded: Value =
                serde_json::from_str(text).map_err(|_| "handoff is not valid JSON".to_string())?;
            validate_handoff(&loaded)
        }
        _ => Err("handoff must be a JSON object or text".into()),
    }
}
