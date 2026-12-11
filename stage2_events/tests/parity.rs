//! Parity: the Rust extractor must print the exact string Python's `events_json_field` gave.
use stage2_events::events_json_field;

fn check(name: &str) {
    let dir = concat!(env!("CARGO_MANIFEST_DIR"), "/tests/fixtures");
    let html = std::fs::read_to_string(format!("{dir}/{name}.html")).unwrap();
    let want = std::fs::read_to_string(format!("{dir}/{name}.events.json")).unwrap();
    assert_eq!(events_json_field(&html), want, "parity mismatch for {name}");
}

#[test]
fn jsonld_single() {
    check("01-jsonld-single");
}
#[test]
fn jsonld_graph_and_subtypes() {
    check("02-jsonld-graph-and-subtypes");
}
#[test]
fn jsonld_comment_wrapped_and_invalid() {
    check("03-jsonld-comment-wrapped-and-invalid");
}
#[test]
fn microdata() {
    check("04-microdata");
}
#[test]
fn hevent() {
    check("05-hevent");
}
#[test]
fn empty_and_nameless() {
    check("06-empty-and-nameless");
}
#[test]
fn unicode_and_escapes() {
    check("07-unicode-and-escapes");
}
#[test]
fn many_events_cap() {
    check("08-many-events-cap");
}
