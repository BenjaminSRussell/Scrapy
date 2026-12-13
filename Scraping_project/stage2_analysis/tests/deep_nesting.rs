//! Regression: deeply nested HTML used to overflow the stack in the recursive walk
//! (review finding M1). The walk must be iterative and give the same output.

const DEPTH: usize = 20_000;

fn nested(depth: usize) -> String {
    let mut html = String::with_capacity(depth * 11 + 64);
    html.push_str("<html><body>");
    for _ in 0..depth {
        html.push_str("<div>");
    }
    html.push_str("deep <a href=\"/x/paper.pdf\">pdf</a>");
    for _ in 0..depth {
        html.push_str("</div>");
    }
    html.push_str("</body></html>");
    html
}

#[test]
fn deeply_nested_divs_do_not_overflow_the_stack() {
    // Run on a 1 MiB stack, the size of the binary's main thread on Windows.
    let m = std::thread::Builder::new()
        .stack_size(1 << 20)
        .spawn(|| stage2_analysis::analyze_html(&nested(DEPTH)))
        .unwrap()
        .join()
        .expect("analyze_html must not overflow the stack");
    assert_eq!(m.text, "deep pdf");
    assert_eq!(m.word_count, 2);
    assert_eq!(m.pdf_links, vec!["/x/paper.pdf".to_string()]);
}

#[test]
fn walk_order_and_skipped_subtrees_unchanged() {
    let html = "<html><head><title>T</title><style>x</style></head><body>\
        <p>a <b>b</b> c</p><nav>skip <a href='n.pdf'>n</a></nav>\
        <div><a href='1.pdf'>one</a><script>s</script><span> d\te </span></div>\
        <footer>f</footer><a href='2.PDF?x=1'>two</a></body></html>";
    let m = stage2_analysis::analyze_html(html);
    assert_eq!(m.text, "T a b c one d e two");
    assert_eq!(m.word_count, 8);
    assert_eq!(
        m.pdf_links,
        vec!["1.pdf".to_string(), "2.PDF?x=1".to_string()]
    );
}
