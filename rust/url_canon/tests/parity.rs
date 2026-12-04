//! Parity with the Python reference: every row of `fixtures/parity.tsv` was
//! produced by running `src/utils/url_canon.py` (see `fixtures/generate_parity.py`).
//! Columns: input, canonical URL or `NONE`, url_hash.

use url_canon::{canonicalize_url, url_hash};

const FIXTURE: &str = include_str!("fixtures/parity.tsv");

#[test]
fn canonical_form_and_hash_match_python_for_every_fixture_row() {
    let mut checked = 0;
    let mut failures = Vec::new();
    for (line_no, line) in FIXTURE.lines().enumerate() {
        if line.is_empty() {
            continue;
        }
        let cols: Vec<&str> = line.splitn(3, '\t').collect();
        assert_eq!(cols.len(), 3, "malformed fixture line {}", line_no + 1);
        let (input, expected, expected_hash) = (cols[0], cols[1], cols[2]);

        let want = if expected == "NONE" {
            None
        } else {
            Some(expected.to_string())
        };
        let got = canonicalize_url(input);
        if got != want {
            failures.push(format!(
                "canonicalize({input:?}) = {got:?}, python gave {want:?}"
            ));
        }
        let hash = url_hash(input);
        if hash != expected_hash {
            failures.push(format!(
                "url_hash({input:?}) = {hash}, python gave {expected_hash}"
            ));
        }
        checked += 1;
    }
    assert!(
        checked >= 40,
        "fixture should have at least 40 rows, found {checked}"
    );
    assert!(
        failures.is_empty(),
        "{} mismatches:\n{}",
        failures.len(),
        failures.join("\n")
    );
}
