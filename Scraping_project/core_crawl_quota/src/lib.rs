//! Admission decision of `src/core/crawl_profile.py` `admit_job`, over plain numbers. The ledger, the lock,
//! the metric and the message text stay in Python. Error codes: `concurrent_jobs`, `urls_unbounded`, `urls_over`.
pub mod wire;

#[derive(Debug, PartialEq, Eq)]
pub struct Admission {
    pub holds_slot: bool,
    pub charged: i64,
}

/// `a + b` without wrapping, like Python's unbounded ints (an `i64` sum always fits in `i128`).
fn used_plus(a: i64, b: i64) -> i128 {
    i128::from(a) + i128::from(b)
}

pub fn decide(
    job_cap: Option<i64>,
    active: i64,
    url_cap: Option<i64>,
    used: i64,
    urls: Option<i64>,
) -> Result<Admission, &'static str> {
    if let Some(cap) = job_cap {
        if used_plus(active, 1) > i128::from(cap) {
            return Err("concurrent_jobs");
        }
    }
    if url_cap.is_some() && urls.is_none() {
        return Err("urls_unbounded");
    }
    if let (Some(cap), Some(u)) = (url_cap, urls) {
        if used_plus(used, u) > i128::from(cap) {
            return Err("urls_over");
        }
    }
    let charged = if url_cap.is_some() {
        urls.unwrap_or(0)
    } else {
        0
    };
    Ok(Admission {
        holds_slot: job_cap.is_some(),
        charged,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn huge_urls_request_is_over_the_cap_not_admitted() {
        // Python ints don't wrap: 5 + i64::MAX > 1000 is urls_over.
        assert_eq!(
            decide(None, 0, Some(1000), 5, Some(i64::MAX)),
            Err("urls_over")
        );
        assert_eq!(
            decide(None, 0, Some(i64::MAX), i64::MAX, Some(1)),
            Err("urls_over")
        );
        assert_eq!(
            decide(None, 0, Some(i64::MAX), 0, Some(i64::MAX)),
            Ok(Admission {
                holds_slot: false,
                charged: i64::MAX
            })
        );
    }

    #[test]
    fn active_at_i64_max_is_over_the_job_cap() {
        assert_eq!(
            decide(Some(i64::MAX), i64::MAX, None, 0, None),
            Err("concurrent_jobs")
        );
    }

    #[test]
    fn huge_urls_over_the_cap_in_release_arithmetic() {
        // The same request built with wrapping arithmetic (what a release build did) must still be refused.
        assert!(5i64.wrapping_add(i64::MAX) < 1000);
        assert_eq!(
            decide(Some(10), 0, Some(1000), 5, Some(i64::MAX)),
            Err("urls_over")
        );
    }
}
