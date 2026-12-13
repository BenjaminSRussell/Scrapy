//! Port of `calculate_weighted_average` and `get_decay_half_life` in `src/common/scoring_metrics.py`. Errors are
//! codes (`empty`, `length`, `range:<index>`, `nonpositive`); the Python side builds the messages.
pub mod wire;

use std::f64::consts::LN_2;

pub fn weighted_average(values: &[f64], recency: &[f64]) -> Result<f64, String> {
    if values.is_empty() || recency.is_empty() {
        return Err("empty".to_string());
    }
    if values.len() != recency.len() {
        return Err("length".to_string());
    }
    for (i, w) in recency.iter().enumerate() {
        if !(0.0 <= *w && *w <= 1.0) {
            return Err(format!("range:{i}"));
        }
    }
    let weighted_sum = values
        .iter()
        .zip(recency)
        .fold(0.0, |acc, (v, w)| acc + v * w);
    let total_weight = recency.iter().fold(0.0, |acc, w| acc + w);
    if total_weight == 0.0 {
        return Ok(values.iter().fold(0.0, |acc, v| acc + v) / values.len() as f64);
    }
    Ok(weighted_sum / total_weight)
}

/// `calculate_decay_score` tail: exp(-k * days) clamped to [0, 1]. Python parses the datetimes and
/// passes the elapsed seconds (`total_seconds`) across.
#[must_use]
pub fn decay_score(total_seconds: f64, decay_constant: f64) -> f64 {
    let days_elapsed = total_seconds / 86400.0;
    let score = (-decay_constant * days_elapsed).exp();
    let m = if 0.0 > score { 0.0 } else { score };
    if 1.0 < m {
        1.0
    } else {
        m
    }
}

pub fn decay_half_life(decay_constant: f64) -> Result<f64, String> {
    // NaN is rejected too, like the Python `not decay_constant > 0`.
    if decay_constant.is_nan() || decay_constant <= 0.0 {
        return Err("nonpositive".to_string());
    }
    Ok(LN_2 / decay_constant)
}
