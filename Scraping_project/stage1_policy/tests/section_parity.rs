//! Parity: `section_of` / `looks_like_trap` must match the Python golden lines for every URL in
//! `tests/fixtures/section_urls.txt` (goldens from `scripts/stage1_section_golden.py`).
use stage1_policy::section_noise::{looks_like_trap, section_of};

#[test]
fn matches_python_goldens() {
    let dir = concat!(env!("CARGO_MANIFEST_DIR"), "/tests/fixtures");
    let urls = std::fs::read_to_string(format!("{dir}/section_urls.txt")).unwrap();
    let golden = std::fs::read_to_string(format!("{dir}/section_urls.golden.txt")).unwrap();
    let want: Vec<&str> = golden.lines().collect();
    let got: Vec<String> = urls
        .split('\n')
        .filter(|u| !u.is_empty())
        .map(|u| {
            serde_json::json!({"section": section_of(u), "trap": looks_like_trap(u)}).to_string()
        })
        .collect();
    assert_eq!(got.len(), want.len());
    for (i, (g, w)) in got.iter().zip(&want).enumerate() {
        assert_eq!(g, w, "row {i}");
    }
}
