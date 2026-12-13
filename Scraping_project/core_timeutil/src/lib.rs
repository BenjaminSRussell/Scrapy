//! Port of the ISO-8601 formatting in src/core/timeutil.py (`utc_now_iso`) for an aware UTC moment, given
//! as components. The clock is not read here; the caller supplies the moment.
pub mod wire;

/// `isoformat()` of an aware UTC datetime with `+00:00` replaced by `Z`. The fraction appears only when
/// microseconds are non-zero, as Python does.
#[must_use]
pub fn format_utc_iso(
    year: i64,
    month: i64,
    day: i64,
    hour: i64,
    minute: i64,
    second: i64,
    microsecond: i64,
) -> String {
    let base = format!("{year:04}-{month:02}-{day:02}T{hour:02}:{minute:02}:{second:02}");
    if microsecond != 0 {
        format!("{base}.{microsecond:06}Z")
    } else {
        format!("{base}Z")
    }
}
