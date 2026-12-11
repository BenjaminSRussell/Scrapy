//! Regression: `priority` clamps to 0..=100 (clippy manual_clamp was failing `-D warnings`).
use stage1_url_processor::priority;

#[test]
fn priority_is_clamped_to_zero_and_one_hundred() {
    assert_eq!(priority(250, 0, 0.0), 100);
    assert_eq!(priority(-40, 0, 0.0), 0);
    assert_eq!(priority(50, 0, 0.9), 60);
    assert_eq!(priority(50, 10, 0.0), 20);
}
