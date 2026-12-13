//! Parity for the people extractor: each fixture's Rust output must equal the Python golden
//! (scripts/stage2_people_golden.py). Fixtures are the Python directory's own files.
use std::path::Path;

const URL: &str = "https://uconn.edu/biology/people";

fn check(stem: &str) {
    let root = Path::new(env!("CARGO_MANIFEST_DIR"));
    let html = std::fs::read_to_string(root.join(format!(
        "../Scraping_project/tests/fixtures/people_directory/{stem}.html"
    )))
    .unwrap();
    let want =
        std::fs::read_to_string(root.join(format!("tests/people_goldens/{stem}.people.json")))
            .unwrap();
    assert_eq!(
        stage2_events::people::people_json(&html, URL),
        want,
        "parity mismatch for {stem}"
    );
}

macro_rules! case {
    ($name:ident, $stem:expr) => {
        #[test]
        fn $name() {
            check($stem);
        }
    };
}

case!(accented_name, "accented_name");
case!(ambiguous_names, "ambiguous_names");
case!(bad_title, "bad_title");
case!(course_row, "course_row");
case!(department_vcard, "department_vcard");
case!(faculty_card, "faculty_card");
case!(generic_mailbox, "generic_mailbox");
case!(long_profile, "long_profile");
case!(loose_person, "loose_person");
case!(mismatched_email, "mismatched_email");
case!(missing_title, "missing_title");
case!(nested_card, "nested_card");
case!(news_prose, "news_prose");
case!(schema_heading_name, "schema_heading_name");
case!(schema_person, "schema_person");
case!(sentence_title, "sentence_title");
case!(split_fields, "split_fields");
case!(two_emails, "two_emails");
case!(two_people, "two_people");
case!(vcard, "vcard");
