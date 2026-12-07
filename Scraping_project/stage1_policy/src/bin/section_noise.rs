//! `section_noise` reads one URL per line on stdin and prints one compact JSON object per line:
//! `{"section":...,"trap":...}`, the values `section_of` and `looks_like_trap` give in Python.
use std::io::{BufRead, Write};

fn main() {
    let stdin = std::io::stdin();
    let mut out = std::io::stdout().lock();
    for line in stdin.lock().lines() {
        let Ok(url) = line else {
            std::process::exit(2)
        };
        let value = serde_json::json!({
            "section": stage1_policy::section_noise::section_of(&url),
            "trap": stage1_policy::section_noise::looks_like_trap(&url),
        });
        let _ = writeln!(out, "{value}");
    }
}
