//! `stage2_events [file.html]` (stdin when no file) prints the events JSON the analysis `events` field holds,
//! the same string `events_json_field` gives with the flag on.
use std::process::ExitCode;

fn main() -> ExitCode {
    // HTML from the file named on the command line, or from stdin (what the Python wrapper sends).
    let html = match std::env::args().nth(1) {
        Some(path) => {
            std::fs::read_to_string(&path).map_err(|e| format!("cannot read {path}: {e}"))
        }
        None => {
            let mut buf = Vec::new();
            std::io::Read::read_to_end(&mut std::io::stdin(), &mut buf)
                .map_err(|e| format!("cannot read stdin: {e}"))
                .and_then(|_| {
                    String::from_utf8(buf).map_err(|e| format!("stdin is not UTF-8: {e}"))
                })
        }
    };
    match html {
        Ok(html) => {
            print!("{}", stage2_events::events_json_field(&html));
            ExitCode::SUCCESS
        }
        Err(message) => {
            eprintln!("{message}");
            ExitCode::from(1)
        }
    }
}
