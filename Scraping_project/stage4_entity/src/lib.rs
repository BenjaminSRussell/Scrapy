//! Deterministic core of Stage 4 entity summarization, ported from
//! `src/stage4/entity_summarization.py`.
//!
//! * `merge_keep`: `merge_facts` keeps the first copy of each (`fact_text`, `source_url`) pair.
//!   Returns the kept indices into `prior + new`.
//! * `cluster_signature`: `cluster_signature` JSON, byte-identical to Python
//!   `json.dumps(groups, ensure_ascii=False, separators=(",", ":"))`.
//! * `citation_map`: `_create_citations` numbering (only facts with source refs get a number).
//! * `embed_citations`: `_embed_citations` marker append.
//!
//! The abstractive model is not here. `SummaryModel` is the seam; Python keeps the
//! transformers pipeline and passes its output in.

use std::collections::HashSet;

/// (`fact_text`, `source_url`) with Python's `str(x or "")` already applied by the caller.
pub type FactKey = (String, String);

/// Indices (into `prior + new`) of facts kept by `merge_facts`, in order.
#[must_use]
pub fn merge_keep(prior: &[FactKey], new: &[FactKey]) -> Vec<usize> {
    let mut seen: HashSet<&FactKey> = HashSet::new();
    let mut kept = Vec::new();
    for (i, key) in prior.iter().chain(new.iter()).enumerate() {
        if seen.insert(key) {
            kept.push(i);
        }
    }
    kept
}

#[derive(Debug, PartialEq, Eq)]
pub enum SignatureError {
    IndexOutOfRange(usize),
}

/// Membership of each cluster, sorted, as Python's `cluster_signature`.
pub fn cluster_signature(
    facts: &[FactKey],
    clusters: &[Vec<usize>],
) -> Result<String, SignatureError> {
    let mut groups: Vec<Vec<[&str; 2]>> = Vec::with_capacity(clusters.len());
    for indices in clusters {
        let mut members: Vec<[&str; 2]> = Vec::with_capacity(indices.len());
        for &i in indices {
            let f = facts.get(i).ok_or(SignatureError::IndexOutOfRange(i))?;
            members.push([f.0.as_str(), f.1.as_str()]);
        }
        members.sort_unstable();
        groups.push(members);
    }
    groups.sort();
    Ok(serde_json::to_string(&groups).expect("string arrays always serialize"))
}

/// `_create_citations`: for each fact (by index) with source refs, a 1-based citation number.
/// Returns (`citation_number`, `fact_index`) pairs.
#[must_use]
pub fn citation_map(has_refs: &[bool]) -> Vec<(usize, usize)> {
    let mut out = Vec::new();
    let mut num = 1;
    for (i, &has) in has_refs.iter().enumerate() {
        if has {
            out.push((num, i));
            num += 1;
        }
    }
    out
}

/// `_embed_citations`: append " [n] [m]..." when there are citations, else return the summary.
#[must_use]
pub fn embed_citations(summary: &str, numbers: &[usize]) -> String {
    if numbers.is_empty() {
        return summary.to_string();
    }
    let markers: Vec<String> = numbers.iter().map(|n| format!("[{n}]")).collect();
    format!("{summary} {}", markers.join(" "))
}

/// Model seam. Production: Python transformers pipeline (not in this crate).
/// Tests use `FixedModel`. The caller falls back to the first sentences on `Err`,
/// as the Python code does on summarizer exceptions.
pub trait SummaryModel {
    fn summarize(&self, input_text: &str) -> Result<String, String>;
}

/// Test double: returns a fixed summary, or fails when `fail` is set.
pub struct FixedModel {
    pub text: String,
    pub fail: bool,
}

impl SummaryModel for FixedModel {
    fn summarize(&self, _input_text: &str) -> Result<String, String> {
        if self.fail {
            Err("model unavailable".into())
        } else {
            Ok(self.text.clone())
        }
    }
}

/// Python: `". ".join(input_text.split(".")[:3]) + "."`
#[must_use]
pub fn fallback_summary(input_text: &str) -> String {
    let parts: Vec<&str> = input_text.split('.').take(3).collect();
    format!("{}.", parts.join(". "))
}

/// Summary text: model output, or the Python fallback when the model fails.
pub fn summarize_with_fallback(model: &dyn SummaryModel, input_text: &str) -> String {
    match model.summarize(input_text) {
        Ok(text) => text,
        Err(_) => fallback_summary(input_text),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn k(t: &str, u: &str) -> FactKey {
        (t.to_string(), u.to_string())
    }

    #[test]
    fn merge_keeps_first_copy_across_prior_and_new() {
        let prior = vec![k("a", "u1"), k("b", "u1")];
        let new = vec![k("a", "u1"), k("a", "u2"), k("b", "u1")];
        // indices into prior+new: 0,1 kept; 2 dup; 3 kept (a,u2); 4 dup
        assert_eq!(merge_keep(&prior, &new), vec![0, 1, 3]);
    }

    #[test]
    fn signature_sorts_and_is_stable_under_cluster_order() {
        let facts = vec![k("z", "u"), k("a", "v"), k("a", "u")];
        let s1 = cluster_signature(&facts, &[vec![0, 1], vec![2]]).unwrap();
        let s2 = cluster_signature(&facts, &[vec![2], vec![1, 0]]).unwrap();
        assert_eq!(s1, s2);
        assert_eq!(s1, r#"[[["a","u"]],[["a","v"],["z","u"]]]"#);
    }

    #[test]
    fn signature_escapes_like_python() {
        let facts = vec![k("say \"hi\"\n\t\u{1}é", "http://x/y")];
        let s = cluster_signature(&facts, &[vec![0]]).unwrap();
        assert_eq!(s, "[[[\"say \\\"hi\\\"\\n\\t\\u0001é\",\"http://x/y\"]]]");
    }

    #[test]
    fn signature_rejects_bad_index() {
        assert_eq!(
            cluster_signature(&[], &[vec![0]]),
            Err(SignatureError::IndexOutOfRange(0))
        );
    }

    #[test]
    fn citations_number_only_referenced_facts() {
        assert_eq!(
            citation_map(&[false, true, true, false, true]),
            vec![(1, 1), (2, 2), (3, 4)]
        );
        assert_eq!(citation_map(&[false]), [] as [(usize, usize); 0]);
    }

    #[test]
    fn embed_appends_markers_only_when_present() {
        assert_eq!(embed_citations("Summary.", &[]), "Summary.");
        assert_eq!(embed_citations("Summary.", &[1, 2]), "Summary. [1] [2]");
    }

    #[test]
    fn model_failure_uses_python_fallback() {
        let text = "One. Two. Three. Four.";
        let ok = FixedModel {
            text: "Model text.".into(),
            fail: false,
        };
        let bad = FixedModel {
            text: String::new(),
            fail: true,
        };
        assert_eq!(summarize_with_fallback(&ok, text), "Model text.");
        assert_eq!(summarize_with_fallback(&bad, text), "One.  Two.  Three.");
    }
}

/// One cell of the similarity matrix: numpy's dtype decides the precision of
/// the threshold comparison. Under NumPy 2 (NEP 50) `float32_cell >= py_float`
/// converts the Python float to float32, so a float32 matrix compares in f32.
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Precision {
    F32,
    F64,
}

/// `FactAggregator._cluster_facts`: greedy threshold clustering. Row `i` (not
/// yet clustered) collects every `j` with `sim[i][j] >= threshold`, including
/// `j`s already placed in an earlier cluster, exactly as the Python loop does.
/// NaN never clusters. Rows must be `n` long; the caller checks the shape.
#[must_use]
pub fn cluster_greedy(sim: &[Vec<f64>], threshold: f64, precision: Precision) -> Vec<Vec<usize>> {
    let n = sim.len();
    let ge = |x: f64| match precision {
        // Both sides as f32: the cell already is one; Python's float rounds
        // to nearest-even, as `as f32` does.
        #[allow(clippy::cast_possible_truncation)]
        Precision::F32 => (x as f32) >= (threshold as f32),
        Precision::F64 => x >= threshold,
    };
    let mut clustered = vec![false; n];
    let mut clusters = Vec::new();
    for i in 0..n {
        if clustered[i] {
            continue;
        }
        let mut members = Vec::new();
        for (j, &cell) in sim[i].iter().enumerate().take(n) {
            if ge(cell) {
                members.push(j);
                clustered[j] = true;
            }
        }
        if !members.is_empty() {
            clusters.push(members);
        }
    }
    clusters
}

/// Python's `str.strip()` on ASCII text: `string.whitespace` plus the four
/// ASCII separator controls (`\x1c`..`\x1f`), which `str.isspace` accepts.
fn py_ascii_space(c: char) -> bool {
    matches!(
        c,
        ' ' | '\t' | '\n' | '\r' | '\x0b' | '\x0c' | '\x1c' | '\x1d' | '\x1e' | '\x1f'
    )
}

/// `FactAggregator._extract_sentences` then `_filter_entity_sentences`, for
/// ASCII `content` and `entity_name` only (the caller declines anything else:
/// Python's Unicode `strip`, `lower` and `len` are not reproduced here).
///
/// Sentences are `re.findall(r"[^.!?]+[.!?]+", content)`, stripped, kept when
/// `min_len <= len <= max_len`, then kept when any whitespace-split term of
/// the lowercased entity name occurs in the lowercased sentence.
#[must_use]
pub fn entity_sentences(
    content: &str,
    entity_name: &str,
    min_len: i64,
    max_len: i64,
) -> Vec<String> {
    let lower = entity_name.to_ascii_lowercase();
    let terms: Vec<&str> = lower
        .split(py_ascii_space)
        .filter(|t| !t.is_empty())
        .collect();
    let is_end = |c: char| matches!(c, '.' | '!' | '?');
    let chars: Vec<char> = content.chars().collect();
    let mut out = Vec::new();
    let mut i = 0;
    while i < chars.len() {
        // One or more non-terminators, then one or more terminators.
        if is_end(chars[i]) {
            i += 1;
            continue;
        }
        let start = i;
        while i < chars.len() && !is_end(chars[i]) {
            i += 1;
        }
        if i == chars.len() {
            break; // no terminator: no match from here on
        }
        while i < chars.len() && is_end(chars[i]) {
            i += 1;
        }
        let raw: String = chars[start..i].iter().collect();
        let sent = raw.trim_matches(py_ascii_space);
        let len = i64::try_from(sent.chars().count()).unwrap_or(i64::MAX);
        if min_len <= len && len <= max_len {
            let sent_lower = sent.to_ascii_lowercase();
            if terms.iter().any(|t| sent_lower.contains(t)) {
                out.push(sent.to_string());
            }
        }
    }
    out
}
