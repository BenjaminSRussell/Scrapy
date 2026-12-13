//! Pure matchers of `src/stage1/js_detection.py`: SPA framework, bundled app scripts, state objects and
//! async-loading indicators. HTML parsing and selector extraction stay in Python; the caller passes the
//! markup haystack (or the script src list) in.
pub mod wire;

use regex::Regex;
use std::sync::OnceLock;

pub const FRAMEWORKS: &[(&str, &[&str])] = &[
    (
        "react",
        &[
            "react.js",
            "react-dom",
            "__REACT",
            "_reactRoot",
            "data-reactroot",
            "data-react-helmet",
            "react-app",
        ],
    ),
    (
        "vue",
        &[
            "vue.js", "vuejs", "__VUE__", "v-app", "v-cloak", "data-v-", "[data-v-",
        ],
    ),
    (
        "angular",
        &[
            "angular.js",
            "ng-app",
            "ng-controller",
            "ng-view",
            "__ANGULAR",
            "[ng-",
            "data-ng-",
        ],
    ),
    (
        "svelte",
        &["svelte", "__SVELTE__", "svelte-", r#"class="svelte-"#],
    ),
    (
        "next.js",
        &[
            "__next",
            "__NEXT_DATA__",
            "_next/static",
            "next.js",
            r#"<div id="__next">"#,
            "data-nextjs",
        ],
    ),
    (
        "nuxt",
        &["__nuxt", "__NUXT__", "nuxt.js", r#"<div id="__nuxt">"#],
    ),
    ("ember", &["ember.js", "ember-application", "data-ember-"]),
];

pub const ASYNC_INDICATORS: &[&str] = &[
    "fetch(",
    "axios",
    "$.ajax",
    "$.get",
    "$.post",
    "XMLHttpRequest",
    "new Request(",
    ".then(",
    "async function",
    "await ",
    "Promise.all",
    "Observable",
];

pub const BUNDLED_PATTERNS: &[&str] = &[
    r"app\.[a-f0-9]{8,}\.js",
    r"bundle\.[a-f0-9]{8,}\.js",
    r"chunk\.[a-f0-9]{8,}\.js",
    r"vendor\.[a-f0-9]{8,}\.js",
    r"main\.[a-f0-9]{8,}\.js",
    r"runtime\.[a-f0-9]{8,}\.js",
    r"/_next/static/.*\.js",
    r"/_nuxt/.*\.js",
    r"/static/js/.*\.js",
];

pub const STATE_PATTERNS: &[&str] = &[
    "window.__INITIAL_STATE__",
    "window.__PRELOADED_STATE__",
    "window.__DATA__",
    "window.__APOLLO_STATE__",
    "window.__REDUX_STATE__",
    "window.__STORE__",
];

/// First framework (in table order) with at least two indicators present in the lowercased markup.
#[must_use]
pub fn detect_framework(markup: &str) -> Option<&'static str> {
    let lower = markup.to_lowercase();
    for (name, indicators) in FRAMEWORKS {
        let matches = indicators
            .iter()
            .filter(|ind| lower.contains(&ind.to_lowercase()))
            .count();
        if matches >= 2 {
            return Some(name);
        }
    }
    None
}

fn bundled_regexes() -> &'static Vec<Regex> {
    static RE: OnceLock<Vec<Regex>> = OnceLock::new();
    RE.get_or_init(|| {
        BUNDLED_PATTERNS
            .iter()
            .map(|p| Regex::new(p).expect("static pattern"))
            .collect()
    })
}

/// Every src that matches a bundled-app pattern, in input order (the caller truncates).
#[must_use]
pub fn bundled_files(srcs: &[String]) -> Vec<String> {
    let res = bundled_regexes();
    srcs.iter()
        .filter(|s| res.iter().any(|r| r.is_match(s)))
        .cloned()
        .collect()
}

/// State-object patterns present in the markup (case-sensitive, as in Python).
#[must_use]
pub fn state_objects(markup: &str) -> Vec<&'static str> {
    STATE_PATTERNS
        .iter()
        .copied()
        .filter(|p| markup.contains(p))
        .collect()
}

/// Sum over indicators of non-overlapping occurrences in the lowercased markup.
#[must_use]
pub fn async_count(markup: &str) -> usize {
    let lower = markup.to_lowercase();
    ASYNC_INDICATORS
        .iter()
        .map(|i| lower.matches(&i.to_lowercase()).count())
        .sum()
}
