//! Regression: deeply nested HTML used to overflow the stack in the recursive element
//! and text walks of the people extractor (review finding M1).

const DEPTH: usize = 20_000;

fn nested(depth: usize) -> String {
    let mut html = String::with_capacity(depth * 11 + 256);
    html.push_str("<html><body>");
    for _ in 0..depth {
        html.push_str("<div>");
    }
    html.push_str(
        "<div class=\"vcard\"><span class=\"fn\">Jane Doe</span>\
         <span class=\"title\">Professor of Biology</span>\
         <a href=\"mailto:jane.doe@uconn.edu\">jane.doe@uconn.edu</a></div>",
    );
    for _ in 0..depth {
        html.push_str("</div>");
    }
    html.push_str("</body></html>");
    html
}

#[test]
fn deeply_nested_divs_do_not_overflow_the_stack() {
    // Run on a 1 MiB stack, the size of the binary's main thread on Windows.
    let deep = std::thread::Builder::new()
        .stack_size(1 << 20)
        .spawn(|| stage2_events::people::people_json(&nested(DEPTH), "https://uconn.edu/p"))
        .unwrap()
        .join()
        .expect("people_json must not overflow the stack");
    // Same card, shallow: the depth must not change the result.
    let shallow = stage2_events::people::people_json(&nested(1), "https://uconn.edu/p");
    assert_eq!(deep, shallow);
    assert!(deep.contains("Jane Doe"), "{deep}");
}
