//! Port of the pure parsing in src/utils/probe.py. `stat_state` and `stat_ppid` read the fields after the
//! last ')' of a /proc/<pid>/stat line (Python `rsplit(")", 1)[1].split()`). `tcp_deps` splits the
//! `HEALTHCHECK_TCP` value like the Python loop does (strip, drop empties, rpartition on ':').
//! Python keeps `isdigit` and the socket checks: Python accepts non-ASCII digits, so that decision stays there.
pub mod wire;

/// Python `str.isspace` for the characters `str.strip()` removes.
fn is_py_space(c: char) -> bool {
    c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c)
}

fn py_strip(s: &str) -> &str {
    s.trim_matches(is_py_space)
}

/// The fields after the last ')', or None when there is no ')'.
fn after_comm(stat: &str) -> Option<&str> {
    stat.rsplit_once(')').map(|(_, rest)| rest)
}

/// Process state (field 3): first field after the last ')'.
pub fn stat_state(stat: &str) -> Option<String> {
    after_comm(stat)?
        .split_whitespace()
        .next()
        .map(str::to_string)
}

/// Parent pid (field 4): second field after the last ')'. None when missing or not a plain integer;
/// Python's `int()` also accepts underscores and non-ASCII digits, so the Python fallback covers those.
#[must_use]
pub fn stat_ppid(stat: &str) -> Option<i64> {
    after_comm(stat)?
        .split_whitespace()
        .nth(1)?
        .parse::<i64>()
        .ok()
}

/// Each `HEALTHCHECK_TCP` entry as (entry, host, port), in order. Entries are stripped and empties dropped;
/// the host and port are `str.rpartition(":")` (no colon gives host "" and port = the entry).
pub fn tcp_deps(value: &str) -> Vec<(String, String, String)> {
    value
        .split(',')
        .map(py_strip)
        .filter(|d| !d.is_empty())
        .map(|dep| match dep.rfind(':') {
            Some(i) => (
                dep.to_string(),
                dep[..i].to_string(),
                dep[i + 1..].to_string(),
            ),
            None => (dep.to_string(), String::new(), dep.to_string()),
        })
        .collect()
}
