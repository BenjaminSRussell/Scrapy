//! Port of `js_spider_enabled` and `count_pending` from `src/stage1/js_queue.py` (#645).
//! The Python function reads `$ENABLE_JS_SPIDER` and the project config itself. Here the caller
//! passes both: `env` is the variable's value (or None) and `config` holds the two config keys.
use serde_json::{Map, Value};

pub const CONFIG_KEYS: [&str; 2] = ["stage1.enable_js_spider", "stages.stage1.enable_js_spider"];

/// `_as_bool`: strings match `1/true/yes/on` after strip and lower; other values use truthiness.
fn as_bool(v: &Value) -> bool {
    match v {
        Value::String(s) => matches!(
            s.trim().to_lowercase().as_str(),
            "1" | "true" | "yes" | "on"
        ),
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().is_some_and(|x| x != 0.0),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}

/// `js_spider_enabled(config, enabled)`: explicit flag, then env, then config, then True.
/// A JSON null in `enabled` counts as not given.
#[must_use]
pub fn js_spider_enabled(
    enabled: Option<&Value>,
    env: Option<&str>,
    config: &Map<String, Value>,
) -> bool {
    if let Some(v) = enabled.filter(|v| !v.is_null()) {
        return as_bool(v);
    }
    if let Some(e) = env.filter(|e| !e.trim().is_empty()) {
        return as_bool(&Value::String(e.to_string()));
    }
    for key in CONFIG_KEYS {
        match config.get(key) {
            Some(v) if !v.is_null() => return as_bool(v),
            _ => {}
        }
    }
    true
}

/// `count_pending`: rows whose `status` is missing, null, or "pending".
#[must_use]
pub fn count_pending(rows: Option<&[Value]>) -> usize {
    rows.unwrap_or(&[])
        .iter()
        .filter(|row| match row.get("status") {
            None | Some(Value::Null) => true,
            Some(Value::String(s)) => s == "pending",
            _ => false,
        })
        .count()
}
