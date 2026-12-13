//! Port of the two pure helpers in `src/stage1/middlewares/spider_config.py`. Floats cross the wire as
//! 16 hex digits of their IEEE-754 bit pattern, so parity is exact.
pub mod wire;

pub const MIN_AUTOTHROTTLE_MAX_DELAY: f64 = 30.0;

/// `polite_autothrottle_max_delay`: a missing or non-numeric value is the floor; below the floor is the floor.
#[must_use]
pub fn autothrottle_max_delay(value: Option<f64>) -> f64 {
    let delay = value.unwrap_or(MIN_AUTOTHROTTLE_MAX_DELAY);
    if delay < MIN_AUTOTHROTTLE_MAX_DELAY {
        MIN_AUTOTHROTTLE_MAX_DELAY
    } else {
        delay
    }
}

/// `polite_target_concurrency`: target (default 1.0), capped at `per_domain` (default target), floored at 1.0.
#[must_use]
pub fn target_concurrency(value: Option<f64>, per_domain: Option<f64>) -> f64 {
    let target = value.unwrap_or(1.0);
    let cap = per_domain.unwrap_or(target);
    let m = if cap < target { cap } else { target };
    if m > 1.0 {
        m
    } else {
        1.0
    }
}
