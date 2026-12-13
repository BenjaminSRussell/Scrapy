//! Partition step of `split_stage2_results` (`src/stage2/stage2_worker.py`).
//!
//! Python keeps the type work: it drops the results that are not dicts and reduces each remaining row's
//! `has_error` to its truthiness. What reaches this crate is one bool per dict row, in order. The output is the
//! indices of the accepted rows (no error) and of the quarantined rows (error), each in ascending order.
pub mod wire;

#[derive(Debug, PartialEq, Eq)]
pub struct Split {
    pub accepted: Vec<usize>,
    pub quarantined: Vec<usize>,
}

#[must_use]
pub fn partition(errors: &[bool]) -> Split {
    let mut split = Split {
        accepted: Vec::new(),
        quarantined: Vec::new(),
    };
    for (i, &has_error) in errors.iter().enumerate() {
        if has_error {
            split.quarantined.push(i);
        } else {
            split.accepted.push(i);
        }
    }
    split
}
