//! Port of `config_from_mapping` and `_coerce` / `_validate` in `src/stage4/entity_config.py` (#483).
//! YAML loading and the `$STAGE4_ENTITY_CONFIG` lookup stay in Python.
//!
//! Input keeps the caller's key order (`serde_json` `preserve_order`), because Python reports the
//! first bad key in insertion order. The `date_format` check renders a fixed date
//! (2024-01-31) with a small set of strftime directives. Unknown directives are rejected with the
//! Windows message "Invalid format string"; Python on Linux passes them through, so that case is
//! platform-dependent and not in the goldens.

use serde_json::{json, Map, Value};

pub const INPUT_SOURCES: [&str; 2] = ["delta", "kafka"];
pub const WRITE_MODES: [&str; 1] = ["append"];
pub const CITATION_STYLES: [&str; 1] = ["inline"];
pub const LOG_LEVELS: [&str; 5] = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"];

/// (name, python type name, default).
type Field = (&'static str, &'static str, fn() -> Value);

/// Every config field, in dataclass field order.
const FIELDS: [Field; 21] = [
    ("embedding_model", "str", || {
        json!("sentence-transformers/all-MiniLM-L6-v2")
    }),
    ("summarization_model", "str", || {
        json!("facebook/bart-large-cnn")
    }),
    ("similarity_threshold", "float", || json!(0.85)),
    ("min_fact_length", "int", || json!(20)),
    ("max_fact_length", "int", || json!(500)),
    ("summary_max_length", "int", || json!(300)),
    ("summary_min_length", "int", || json!(100)),
    ("batch_size", "int", || json!(100)),
    ("device", "int", || json!(-1)),
    ("delta_table_name", "str", || json!("entity_summaries")),
    ("delta_write_mode", "str", || json!("append")),
    ("input_source", "str", || json!("delta")),
    ("delta_input_table", "str", || json!("stage3_analytics")),
    ("kafka_input_topic", "str", || json!("final_categorized")),
    ("kafka_consumer_group", "str", || {
        json!("entity-worker-group")
    }),
    ("enable_date_prefixes", "bool", || json!(true)),
    ("date_format", "str", || json!("%Y-%m-%d")),
    ("enable_citations", "bool", || json!(true)),
    ("citation_style", "str", || json!("inline")),
    ("log_level", "str", || json!("INFO")),
    ("verbose", "bool", || json!(false)),
];

pub type Result<T> = std::result::Result<T, String>;

/// Python `repr()` for the JSON values this config can hold.
pub fn repr(v: &Value) -> String {
    match v {
        Value::Null => "None".into(),
        Value::Bool(true) => "True".into(),
        Value::Bool(false) => "False".into(),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() {
                i.to_string()
            } else {
                py_float(n.as_f64().unwrap_or(f64::NAN))
            }
        }
        Value::String(s) => repr_str(s),
        Value::Array(items) => format!(
            "[{}]",
            items.iter().map(repr).collect::<Vec<_>>().join(", ")
        ),
        Value::Object(map) => format!(
            "{{{}}}",
            map.iter()
                .map(|(k, v)| format!("{}: {}", repr_str(k), repr(v)))
                .collect::<Vec<_>>()
                .join(", ")
        ),
    }
}

/// Python `repr(str)`: single quotes unless the text has a single quote and no double quote.
#[must_use]
pub fn repr_str(s: &str) -> String {
    if s.contains('\'') && !s.contains('"') {
        format!("\"{s}\"")
    } else {
        format!("'{}'", s.replace('\'', "\\'"))
    }
}

/// Python `str(float)` for the plain values used here: always a fraction or exponent point.
#[must_use]
pub fn py_float(x: f64) -> String {
    if x.fract() == 0.0 && x.abs() < 1e16 {
        format!("{x:.1}")
    } else {
        format!("{x}")
    }
}

fn py_type_name(v: &Value) -> &'static str {
    match v {
        Value::Null => "NoneType",
        Value::Bool(_) => "bool",
        Value::Number(n) if n.is_i64() => "int",
        Value::Number(_) => "float",
        Value::String(_) => "str",
        Value::Array(_) => "list",
        Value::Object(_) => "dict",
    }
}

fn py_truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().is_some_and(|x| x != 0.0),
        Value::String(s) => !s.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}

fn tuple_repr(items: &[&str]) -> String {
    match items.len() {
        1 => format!("({},)", repr_str(items[0])),
        _ => format!(
            "({})",
            items
                .iter()
                .map(|s| repr_str(s))
                .collect::<Vec<_>>()
                .join(", ")
        ),
    }
}

fn coerce(name: &str, ty: &str, value: &Value, source: &str) -> Result<Value> {
    let bad = || {
        format!(
            "{source}: entity_summarization.{name} must be {ty}, got {}",
            repr(value)
        )
    };
    match ty {
        "bool" => match value {
            Value::Bool(_) => Ok(value.clone()),
            _ => Err(bad()),
        },
        "int" => match value {
            Value::Number(n) if n.is_i64() => Ok(value.clone()),
            _ => Err(bad()),
        },
        "float" => match value {
            Value::Number(n) => Ok(json!(n.as_f64().unwrap_or(0.0))),
            _ => Err(bad()),
        },
        _ => match value {
            Value::String(s) if !s.trim().is_empty() => Ok(json!(s.trim())),
            _ => Err(bad()),
        },
    }
}

/// `strftime` of 2024-01-31 for the directives used here. Unknown directive: "Invalid format string".
pub fn render_date(fmt: &str) -> Result<String> {
    let mut out = String::new();
    let mut chars = fmt.chars();
    while let Some(c) = chars.next() {
        if c != '%' {
            out.push(c);
            continue;
        }
        let Some(d) = chars.next() else {
            return Err("Invalid format string".into());
        };
        out.push_str(match d {
            'Y' => "2024",
            'y' => "24",
            'm' => "01",
            'd' => "31",
            'H' | 'M' | 'S' => "00",
            'I' => "12",
            'p' => "AM",
            'b' => "Jan",
            'B' => "January",
            'a' => "Wed",
            'A' => "Wednesday",
            'j' => "031",
            '%' => "%",
            _ => return Err("Invalid format string".into()),
        });
    }
    Ok(out)
}

fn validate(cfg: &Map<String, Value>, source: &str) -> Result<()> {
    let fail = |msg: String| Err(format!("{source}: entity_summarization.{msg}"));
    let f = |k: &str| cfg[k].as_f64().unwrap_or(0.0);
    let i = |k: &str| cfg[k].as_i64().unwrap_or(0);
    let s = |k: &str| cfg[k].as_str().unwrap_or("").to_string();

    if !(0.0..=1.0).contains(&f("similarity_threshold")) {
        return fail(format!(
            "similarity_threshold must be within [0, 1], got {}",
            py_float(f("similarity_threshold"))
        ));
    }
    if i("min_fact_length") < 1 {
        return fail(format!(
            "min_fact_length must be >= 1, got {}",
            i("min_fact_length")
        ));
    }
    if i("max_fact_length") <= i("min_fact_length") {
        return fail(format!(
            "max_fact_length ({}) must exceed min_fact_length ({})",
            i("max_fact_length"),
            i("min_fact_length")
        ));
    }
    if i("summary_min_length") < 1 {
        return fail(format!(
            "summary_min_length must be >= 1, got {}",
            i("summary_min_length")
        ));
    }
    if i("summary_max_length") <= i("summary_min_length") {
        return fail(format!(
            "summary_max_length ({}) must exceed summary_min_length ({})",
            i("summary_max_length"),
            i("summary_min_length")
        ));
    }
    if i("batch_size") < 1 {
        return fail(format!("batch_size must be >= 1, got {}", i("batch_size")));
    }
    if i("device") < -1 {
        return fail(format!(
            "device must be -1 (CPU) or a GPU index >= 0, got {}",
            i("device")
        ));
    }
    let enums: [(&str, &[&str]); 3] = [
        ("input_source", &INPUT_SOURCES),
        ("delta_write_mode", &WRITE_MODES),
        ("citation_style", &CITATION_STYLES),
    ];
    for (name, allowed) in enums {
        if !allowed.contains(&s(name).as_str()) {
            return fail(format!(
                "{name} must be one of {}, got {}",
                tuple_repr(allowed),
                repr_str(&s(name))
            ));
        }
    }
    if !LOG_LEVELS.contains(&s("log_level").to_uppercase().as_str()) {
        return fail(format!(
            "log_level must be one of {}, got {}",
            tuple_repr(&LOG_LEVELS),
            repr_str(&s("log_level"))
        ));
    }
    let fmt = s("date_format");
    match render_date(&fmt) {
        Err(e) => fail(format!("date_format {} is invalid: {e}", repr_str(&fmt))),
        Ok(rendered) if rendered == fmt => fail(format!(
            "date_format {} has no date directives",
            repr_str(&fmt)
        )),
        Ok(_) => Ok(()),
    }
}

/// `config_from_mapping(raw, source)`: the validated config as an object in field order, or the
/// Python `EntityConfigError` message.
pub fn config_from_mapping(raw: &Value, source: &str) -> Result<Value> {
    let mut raw = match raw {
        Value::Null => Value::Object(Map::new()),
        other => other.clone(),
    };
    let Value::Object(map) = &raw else {
        return Err(format!(
            "{source}: expected a mapping, got {}",
            py_type_name(&raw)
        ));
    };
    if map.len() == 1 && map.contains_key("entity_summarization") {
        let inner = &map["entity_summarization"];
        raw = if py_truthy(inner) {
            inner.clone()
        } else {
            Value::Object(Map::new())
        };
        if !raw.is_object() {
            return Err(format!("{source}: entity_summarization must be a mapping"));
        }
    }
    let Value::Object(map) = &raw else {
        unreachable!()
    };
    let known: Vec<&str> = FIELDS.iter().map(|f| f.0).collect();
    let mut unknown: Vec<String> = map
        .keys()
        .filter(|k| !known.contains(&k.as_str()))
        .cloned()
        .collect();
    if !unknown.is_empty() {
        unknown.sort();
        let mut valid = known
            .iter()
            .map(std::string::ToString::to_string)
            .collect::<Vec<_>>();
        valid.sort();
        return Err(format!(
            "{source}: unknown entity_summarization key(s) [{}]; valid: [{}]",
            unknown
                .iter()
                .map(|k| repr_str(k))
                .collect::<Vec<_>>()
                .join(", "),
            valid
                .iter()
                .map(|k| repr_str(k))
                .collect::<Vec<_>>()
                .join(", "),
        ));
    }
    let mut values: Map<String, Value> = Map::new();
    for (name, value) in map {
        let ty = FIELDS.iter().find(|f| f.0 == name).map_or("", |f| f.1);
        values.insert(name.clone(), coerce(name, ty, value, source)?);
    }
    let mut out = Map::new();
    for (name, _ty, default) in &FIELDS {
        let v = values.get(*name).cloned().unwrap_or_else(default);
        out.insert(name.to_string(), v);
    }
    validate(&out, source)?;
    Ok(Value::Object(out))
}
