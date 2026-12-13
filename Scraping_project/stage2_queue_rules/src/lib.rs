//! Branch table of `plan_queue_updates` (`src/stage2/stage2_worker.py`).
//!
//! Inputs, each already reduced by Python: `has_url` (the row has a truthy url), `has_error` (truthy `has_error`),
//! `over_max` (attempts >= `max_retries`; attempts counted by Python), and `terminal` (the result of
//! `_is_terminal_error`, which Python evaluates only when `over_max` is false; None otherwise).
//! Output: "skip" (no url), "complete" (success), "fail" (retries exhausted or terminal), "retry".
pub mod wire;

#[must_use]
pub fn queue_step(
    has_url: bool,
    has_error: bool,
    over_max: bool,
    terminal: Option<bool>,
) -> &'static str {
    if !has_url {
        return "skip";
    }
    if !has_error {
        return "complete";
    }
    if over_max {
        return "fail";
    }
    if terminal.unwrap_or(false) {
        "fail"
    } else {
        "retry"
    }
}
