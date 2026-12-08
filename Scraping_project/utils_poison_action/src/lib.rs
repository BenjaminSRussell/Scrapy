//! Port of `poison_action` in `src/utils/kafka_poison_policy.py`: `dlq_and_commit` once the failure
//! count reaches the limit (a limit below 1 counts as 1), otherwise `retry`.
pub mod wire;

pub const RETRY: &str = "retry";
pub const DLQ_AND_COMMIT: &str = "dlq_and_commit";

#[must_use]
pub fn poison_action(failures: i64, max_failures: i64) -> &'static str {
    let limit = max_failures.max(1);
    if failures >= limit {
        DLQ_AND_COMMIT
    } else {
        RETRY
    }
}
