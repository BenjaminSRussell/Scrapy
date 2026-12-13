//! Jitter formula of `jittered_idle_seconds` (`src/stage2/stage2_worker.py`).
//!
//! Python draws the uniform value (`random.random()`, and only when the jitter is not `<= 0`, as the Python
//! function does) and passes it in, so the random stream is the same with the flag on or off. The result is
//! `max(0.0, base - jitter + draw * (jitter * 2.0))`, or `max(0.0, base)` when the jitter is `<= 0`. Python's
//! `max(0.0, x)` returns 0.0 for NaN, and so does this.
pub mod wire;

/// Python `max(0.0, x)`: the first argument unless `x` is greater.
#[must_use]
pub fn max_zero(x: f64) -> f64 {
    if x > 0.0 {
        x
    } else {
        0.0
    }
}

#[must_use]
pub fn jittered_idle_seconds(base: f64, jitter: f64, draw: f64) -> f64 {
    if jitter <= 0.0 {
        return max_zero(base);
    }
    max_zero(base - jitter + draw * (jitter * 2.0))
}
