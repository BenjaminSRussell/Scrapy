// Golden value produced by Python discovery_handoff.checksum_urls on the same input.
#[test]
fn checksum_urls_matches_python_golden() {
    let urls = [
        "https://b.edu/",
        "https://a.edu/é",
        "https://a.edu/",
        "https://b.edu/",
    ];
    assert_eq!(
        stage1_discovery::checksum_urls(&urls),
        "a5fcfe5a46fda643a5b0bcad3a386966545ba7b5e49ad994efde855d19668207"
    );
}
