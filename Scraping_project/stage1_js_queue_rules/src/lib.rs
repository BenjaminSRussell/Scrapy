//! Port of the pure rules in `src/stage1/processors/js_priority_queue.py`: the overflow count for max-size
//! eviction, the priority buckets used by `get_stats`, and the fallback JS priority (framework and SPA
//! boosts, URL hints, cap at 100). Redis ops, the enqueue-time metadata and the URL assessor stay in Python.
pub mod wire;

/// `_evict_overflow` count: how many members to pop from the top (lowest priority). 0 when unbounded
/// (`max_size` <= 0) or not over the cap.
#[must_use]
pub fn overflow_count(size: i64, max_size: i64) -> i64 {
    if max_size <= 0 {
        return 0;
    }
    std::cmp::max(0, size - max_size)
}

/// Priority buckets for `get_stats`: critical >= 100, high >= 50, medium >= 25, else low.
#[must_use]
pub fn distribution(priorities: &[i64]) -> [(&'static str, i64); 4] {
    let (mut critical, mut high, mut medium, mut low) = (0, 0, 0, 0);
    for &p in priorities {
        if p >= 100 {
            critical += 1;
        } else if p >= 50 {
            high += 1;
        } else if p >= 25 {
            medium += 1;
        } else {
            low += 1;
        }
    }
    [
        ("critical", critical),
        ("high", high),
        ("medium", medium),
        ("low", low),
    ]
}

/// Fallback JS priority from the integer base (`int(js_confidence * 50)`, computed by the caller):
/// a framework boost (50 for react/vue/angular/next/nuxt, 40 for svelte/ember, 30 otherwise), +50 for an
/// SPA, +10 when the lowercased URL has an app/dashboard/portal/console hint, capped at 100.
#[must_use]
pub fn fallback_priority(base: i64, framework: Option<&str>, is_spa: bool, url: &str) -> i64 {
    let mut p = base;
    if let Some(name) = framework {
        p += match name.to_lowercase().as_str() {
            "react" | "vue" | "angular" | "next" | "nuxt" => 50,
            "svelte" | "ember" => 40,
            _ => 30,
        };
    }
    if is_spa {
        p += 50;
    }
    let lower = url.to_lowercase();
    if ["app", "dashboard", "portal", "console"]
        .iter()
        .any(|h| lower.contains(h))
    {
        p += 10;
    }
    std::cmp::min(p, 100)
}
