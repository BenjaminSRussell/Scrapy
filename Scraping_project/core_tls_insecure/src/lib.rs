//! Port of the decision in `tls_insecure_enabled` in `src/core/tls_policy.py`: only the exact value `1`
//! turns verification off. A missing value is off.
pub mod wire;

#[must_use]
pub fn tls_insecure_enabled(value: Option<&str>) -> bool {
    value.unwrap_or("") == "1"
}
