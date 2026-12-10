//! Port of the pure decisions in `src/stage1/processors/url_processor.py`: the follow-path check
//! (extension and exclusion patterns), the document-extension check and the priority arithmetic.
//! urlparse, `parse_qs`, `canonicalize_url`, `url_hash` and the value assessment stay in Python.
pub mod wire;

const IGNORED_EXTENSIONS: &[&str] = &[
    ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".ico", ".tiff", ".css", ".map", ".mp3",
    ".mp4", ".avi", ".mov", ".wmv", ".flv", ".webm", ".m4a", ".wav", ".woff", ".woff2", ".ttf",
    ".eot", ".otf", ".exe", ".dmg", ".pkg", ".deb", ".rpm",
];
const DOCUMENT_EXTENSIONS: &[&str] = &[".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx"];

/// `should_follow_url` on a parsed path: false for an ignored extension, or when the lowercased path
/// ends with `/wp-login.php` or `/checkout` (Python `$` also matches before one trailing newline).
#[must_use]
pub fn should_follow_path(path: &str) -> bool {
    let lower = path.to_lowercase();
    if IGNORED_EXTENSIONS.iter().any(|ext| lower.ends_with(ext)) {
        return false;
    }
    for pattern in ["/wp-login.php", "/checkout"] {
        if lower.ends_with(pattern) || lower.ends_with(&format!("{pattern}\n")) {
            return false;
        }
    }
    true
}

#[must_use]
pub fn is_document_url(url: &str) -> bool {
    let lower = url.to_lowercase();
    DOCUMENT_EXTENSIONS.iter().any(|ext| lower.ends_with(ext))
}

/// `calculate_priority` after the assessment: value minus min(depth*5, 30), +10 when js > 0.7,
/// clamped to [0, 100].
#[must_use]
pub fn priority(value_score: i64, depth: i64, js_confidence: f64) -> i64 {
    let mut p = value_score - std::cmp::min(depth * 5, 30);
    if js_confidence > 0.7 {
        p += 10;
    }
    p.clamp(0, 100)
}

/// Which spider's `_guess_content_type`: the scout spider also checks
/// PowerPoint and media extensions; the experimental depth spider does not.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum HintVariant {
    Scout,
    Depth,
}

/// `_guess_content_type` of the Stage 1 spiders: a substring check (not a
/// suffix check) on the lowercased URL. ASCII only; the caller declines other
/// text, because Python's Unicode `lower()` can produce ASCII (`İ` gives `i̇`).
#[must_use]
pub fn content_hint(url: &str, variant: HintVariant) -> &'static str {
    let lower = url.to_ascii_lowercase();
    let has = |exts: &[&str]| exts.iter().any(|e| lower.contains(e));
    if lower.contains(".pdf") {
        return "pdf";
    }
    match variant {
        HintVariant::Scout => {
            if has(&[".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx"]) {
                "doc"
            } else if has(&[".mp4", ".avi", ".mov", ".mp3", ".wav"]) {
                "media"
            } else {
                "html"
            }
        }
        HintVariant::Depth => {
            if has(&[".doc", ".docx", ".xls", ".xlsx"]) {
                "doc"
            } else {
                "html"
            }
        }
    }
}
