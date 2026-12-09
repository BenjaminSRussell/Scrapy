//! Regressions from the differential fuzz of the bridges against Python (run-and-use pass 3, 2026-12-09).
//! IPv6 zone identifiers: Python's ipaddress accepts a zone after the first '%' (non-empty, no '%'); the Rust
//! port rejected them, so a site_key for 'http://[fe80::1%25eth0]' failed with the flag on and worked with it off.
use stage1_keys::site_key;

#[test]
fn ipv6_zone_identifier_is_accepted_as_in_python() {
    assert_eq!(site_key("http://[fe80::1%25eth0]:65536/a").unwrap(), "[fe80::1%25eth0]:65536");
    assert_eq!(site_key("http://[fe80::1%eth0]/x").unwrap(), "[fe80::1%eth0]");
    assert_eq!(site_key("http://[fe80::1%a b]/x").unwrap(), "[fe80::1%a b]");
}

#[test]
fn malformed_zone_identifier_is_still_refused() {
    assert!(site_key("http://[fe80::1%]/x").is_err());
    assert!(site_key("http://[fe80::1%a%b]/x").is_err());
    assert!(site_key("http://[::1%%]/x").is_err());
}
