//! Regression (run-and-use pass, 2026-12-09): the allowlist compares the host, not host:port.
use stage1_url_extractor::is_valid_components;

#[test]
fn port_is_not_part_of_the_host() {
    let allowed = vec!["uconn.edu".to_string()];
    assert!(is_valid_components("https", "www.uconn.edu:8443", &allowed));
    assert!(is_valid_components("https", "uconn.edu:443", &allowed));
    assert!(!is_valid_components("https", "evil.test:8443", &allowed));
    assert!(!is_valid_components(
        "https",
        "uconn.edu.evil.test:8443",
        &allowed
    ));
}

#[test]
fn loopback_with_port_matches_its_address() {
    let allowed = vec!["127.0.0.1".to_string()];
    assert!(is_valid_components("http", "127.0.0.1:8781", &allowed));
    assert!(!is_valid_components("http", "127.0.0.2:8781", &allowed));
}
