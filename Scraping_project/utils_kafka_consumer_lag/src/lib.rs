//! Port of `records_lag` in `src/utils/kafka_consumer_lag.py`. A committed offset below 0 means the
//! group has never committed (Python `_NO_COMMIT = 0`, so `committed < 0`).
pub mod wire;

/// `records_lag(log_end, committed, log_start)`: non-negative lag for one partition.
#[must_use]
pub fn records_lag(log_end: i64, committed: Option<i64>, log_start: i64) -> i64 {
    if log_end < log_start {
        return 0;
    }
    match committed {
        Some(c) if c >= 0 => {
            let pos = c.max(log_start);
            if log_end <= pos {
                0
            } else {
                log_end - pos
            }
        }
        _ => log_end - log_start,
    }
}
