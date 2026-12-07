//! Port of `hour_in_quiet_window` and `allow_notice` in src/utils/job_notice_prefs.py.
//! Error messages match the Python `ValueError` texts exactly.
pub mod wire;

pub const HOUR_ERROR: &str = "quiet-hours endpoints and local hour must be integers 0..23";

/// `_as_hour`: an int in 0..=23 (bool and float are rejected, as in Python).
pub fn as_hour(value: &serde_json::Value) -> Result<i64, String> {
    match value.as_i64() {
        Some(h) if (0..=23).contains(&h) && value.is_i64() => Ok(h),
        _ => Err(HOUR_ERROR.to_string()),
    }
}

/// True when `hour` is inside a set window. `None` and empty `(s, s)` windows match nothing.
/// `start > end` wraps midnight.
fn in_window(hour: i64, quiet: Option<(i64, i64)>) -> bool {
    let Some((start, end)) = quiet else { return false };
    if start == end {
        return false;
    }
    if start < end {
        start <= hour && hour < end
    } else {
        hour >= start || hour < end
    }
}

/// `hour_in_quiet_window(local_hour, quiet_hours)`. The hour is only validated when a window is set.
pub fn hour_in_quiet_window(local_hour: &serde_json::Value, quiet: Option<(i64, i64)>) -> Result<bool, String> {
    if quiet.is_none() {
        return Ok(false);
    }
    let hour = as_hour(local_hour)?;
    Ok(in_window(hour, quiet))
}

pub const PAIR_ERROR: &str = "quiet_hours must be a pair of hours or empty";

/// `parse_quiet_hours(value)`: `None` for null or an empty array; otherwise exactly two valid hours.
/// Only arrays are sequences here (strings, objects and numbers are rejected, as in Python).
pub fn parse_quiet_hours(value: &serde_json::Value) -> Result<Option<(i64, i64)>, String> {
    match value {
        serde_json::Value::Null => Ok(None),
        serde_json::Value::Array(items) if items.is_empty() => Ok(None),
        serde_json::Value::Array(items) if items.len() == 2 => Ok(Some((as_hour(&items[0])?, as_hour(&items[1])?))),
        serde_json::Value::Array(_) => Err(PAIR_ERROR.to_string()),
        _ => Err(PAIR_ERROR.to_string()),
    }
}

#[derive(Debug, Clone, Copy)]
pub struct Prefs {
    pub notify_fail: bool,
    pub notify_success: bool,
    pub notify_stall: bool,
    pub quiet: Option<(i64, i64)>,
}

/// `allow_notice(kind, prefs, local_hour)`. Kind is checked first, then the hour.
pub fn allow_notice(kind: &str, prefs: &Prefs, local_hour: &serde_json::Value) -> Result<bool, String> {
    if !matches!(kind, "fail" | "success" | "stall") {
        return Err(format!("unknown notice kind: {kind}"));
    }
    let hour = as_hour(local_hour)?;
    if in_window(hour, prefs.quiet) {
        return Ok(false);
    }
    Ok(match kind {
        "fail" => prefs.notify_fail,
        "success" => prefs.notify_success,
        _ => prefs.notify_stall,
    })
}
