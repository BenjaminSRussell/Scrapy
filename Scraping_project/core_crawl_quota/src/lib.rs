//! Admission decision of `src/core/crawl_profile.py` `admit_job`, over plain numbers. The ledger, the lock,
//! the metric and the message text stay in Python. Error codes: `concurrent_jobs`, `urls_unbounded`, `urls_over`.
pub mod wire;

#[derive(Debug, PartialEq, Eq)]
pub struct Admission {
    pub holds_slot: bool,
    pub charged: i64,
}

pub fn decide(
    job_cap: Option<i64>,
    active: i64,
    url_cap: Option<i64>,
    used: i64,
    urls: Option<i64>,
) -> Result<Admission, &'static str> {
    if let Some(cap) = job_cap {
        if active + 1 > cap {
            return Err("concurrent_jobs");
        }
    }
    if url_cap.is_some() && urls.is_none() {
        return Err("urls_unbounded");
    }
    if let (Some(cap), Some(u)) = (url_cap, urls) {
        if used + u > cap {
            return Err("urls_over");
        }
    }
    let charged = if url_cap.is_some() { urls.unwrap_or(0) } else { 0 };
    Ok(Admission { holds_slot: job_cap.is_some(), charged })
}
