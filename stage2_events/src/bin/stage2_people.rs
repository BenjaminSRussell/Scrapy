//! `stage2_people [--url URL]` reads HTML on stdin and prints the people JSON list the
//! Python `extract_people(...)` records give (`ensure_ascii=False`, compact separators).
use std::process::ExitCode;

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let url = match args.as_slice() {
        [] => String::new(),
        [flag, value] if flag == "--url" => value.clone(),
        _ => {
            eprintln!("usage: stage2_people [--url URL] < page.html");
            return ExitCode::from(2);
        }
    };
    let mut buf = Vec::new();
    if let Err(e) = std::io::Read::read_to_end(&mut std::io::stdin(), &mut buf) {
        eprintln!("cannot read stdin: {e}");
        return ExitCode::from(1);
    }
    let html = match String::from_utf8(buf) {
        Ok(html) => html,
        Err(e) => {
            eprintln!("stdin is not UTF-8: {e}");
            return ExitCode::from(1);
        }
    };
    print!("{}", stage2_events::people::people_json(&html, &url));
    ExitCode::SUCCESS
}
